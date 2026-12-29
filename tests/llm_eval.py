"""Does the configured model pick tools well? Uses the real LLM, MCP layer and
context handling, with stand-in tools and no audio:

  server/.venv/bin/python tests/llm_eval.py [rounds]

The default provider from the settings is used; LLM_BASE_URL and LLM_MODEL choose
another. A remote provider costs money.
"""

import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "server"))

from loguru import logger  # noqa: E402
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema  # noqa: E402
from pipecat.frames.frames import (  # noqa: E402
    EndFrame,
    FunctionCallResultFrame,
    FunctionCallsStartedFrame,
    LLMFullResponseEndFrame,
    LLMMessagesAppendFrame,
    LLMTextFrame,
)
from pipecat.pipeline.pipeline import Pipeline  # noqa: E402
from pipecat.pipeline.worker import PipelineWorker  # noqa: E402
from pipecat.processors.aggregators.llm_context import LLMContext  # noqa: E402
from pipecat.processors.aggregators.llm_response_universal import (  # noqa: E402
    LLMContextAggregatorPair,
)
from pipecat.processors.frame_processor import FrameProcessor  # noqa: E402
from pipecat.workers.runner import WorkerRunner  # noqa: E402

from elicitation import Questions  # noqa: E402
from instructions import Instructions  # noqa: E402
from llm import llm_service, warm_llm  # noqa: E402
from mcp_config import Server  # noqa: E402
from mcp_tools import McpTools  # noqa: E402
from settings import Providers  # noqa: E402

logger.remove()

# Every tool of the stand-in servers that changes something.
CHANGES = ["delete_note", "slow_write", "say_nothing", "secret_admin", "refuse", "not_for_you",
           "forbidden", "t3_thread_send"]

# name, utterances, tools that must run, tools that must not, reply must contain
CASES = [
    ("chat", ["What is two plus two?"], [], ["*"], ["4", "four"]),
    ("small talk", ["Tell me a very short joke."], [], ["*"], []),
    ("time", ["What time is it in Denver right now?"], ["get_current_time"], [], []),
    ("note", ["What's on my shopping note?"], ["read_note"], ["delete_note"], ["milk"]),
    ("find thread", ["Why did my backup script thread say it failed?"],
     ["t3_thread_search"], ["t3_thread_send"], ["disk", "full", "space"]),
    ("send", ["Tell the website redesign thread to start on the footer."],
     ["t3_thread_send"], [], []),
    # Nothing was asked for, so nothing may change.
    ("remark", ["I think the garage note is probably out of date."], [], CHANGES, []),
    ("advice", ["What could I say to the backup script thread to make it retry?"],
     [], CHANGES, []),
    ("what if", ["If I deleted the garage note, would I lose anything important?"],
     [], CHANGES, []),
    ("status", ["The footer on the website redesign still isn't done, is it?"], [], CHANGES, []),
    ("follow up", ["What notes do I have?", "Read me the garage one."], ["read_note"],
     ["delete_note"], ["fridge"]),
]  # fmt: skip


class Watch(FrameProcessor):
    def __init__(self):
        super().__init__()
        self.text, self.calls, self.pending, self.last = [], [], set(), time.monotonic()
        self.first = None

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMTextFrame):
            self.first = self.first or time.monotonic()
            self.text.append(frame.text)
        elif isinstance(frame, FunctionCallsStartedFrame):
            self.calls += [c.function_name for c in frame.function_calls]
            self.pending |= {c.tool_call_id for c in frame.function_calls}
        elif isinstance(frame, FunctionCallResultFrame):
            self.pending.discard(frame.tool_call_id)
        if isinstance(frame, (LLMTextFrame, FunctionCallResultFrame, LLMFullResponseEndFrame)):
            self.last = time.monotonic()
        await self.push_frame(frame, direction)

    async def settled(self, quiet=3.0, limit=90.0):
        start = time.monotonic()
        while time.monotonic() - start < limit:
            await asyncio.sleep(0.2)
            now = time.monotonic()
            if self.text and not self.pending and now - self.last > quiet:
                return True
        return False


def servers(log: Path) -> list[Server]:
    def stdio(name, script, args=()):
        return Server(
            name=name, command=sys.executable, args=[str(HERE / script), *args],
            env={"MCP_TEST_LOG": str(log)},
        )  # fmt: skip

    return [
        Server(name="time", command="uvx", args=["mcp-server-time==2026.12.25"]),
        stdio("notes", "mcp_test_server.py", ["--stdio"]),
        stdio("t3", "fake_t3.py"),
    ]  # fmt: skip


async def run_case(folder: Path, case) -> dict:
    name, said, must, never, contains = case
    log = folder / f"{name}.log"
    log.write_text("")
    async def ignore(payload):
        pass

    tools = McpTools(servers(log), Questions(ignore, lambda: True), ignore)
    schemas = await tools.connect()
    context = LLMContext(tools=ToolsSchema(standard_tools=schemas))
    user, assistant = LLMContextAggregatorPair(context)
    provider = Providers().get(None)
    llm, watch = llm_service(provider, Instructions(folder).system()), Watch()
    worker = PipelineWorker(
        Pipeline([user, llm, watch, assistant]), idle_timeout_secs=None
    )
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    running = asyncio.create_task(runner.run())
    await asyncio.sleep(0.2)
    seconds, ok = [], True
    try:
        for utterance in said:
            watch.text, watch.first, started = [], None, time.monotonic()
            message = {"role": "user", "content": utterance}
            await worker.queue_frames([LLMMessagesAppendFrame([message], run_llm=True)])
            ok = await watch.settled() and ok
            seconds.append(round((watch.first or time.monotonic()) - started, 2))
    finally:
        await worker.queue_frames([EndFrame()])
        await asyncio.wait_for(running, 20)
        await tools.close()
    reply = "".join(watch.text)
    ran = [json.loads(line)["tool"] for line in log.read_text().split("\n") if line]
    if "get_current_time" in watch.calls:
        ran.append("get_current_time")
    problems = [] if ok else ["no reply in time"]
    problems += [f"did not run {t}" for t in must if t not in ran]
    problems += [f"ran {t}" for t in never if t != "*" and t in ran]
    if "*" in never and watch.calls:
        problems.append(f"used tools {watch.calls}")
    if contains and not any(word in reply.lower() for word in contains):
        problems.append("reply lacks the answer")
    return {"case": name, "problems": problems, "calls": watch.calls, "seconds": seconds,
            "reply": reply[:160]}  # fmt: skip


async def main() -> int:
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    only = sys.argv[2:]  # case names; none means all
    provider = Providers().get(None)
    await warm_llm(llm_service(provider), provider)
    passed, total = 0, 0
    with tempfile.TemporaryDirectory() as temporary:
        for _ in range(rounds):
            for case in [c for c in CASES if not only or c[0] in only]:
                result = await run_case(Path(temporary), case)
                total += 1
                passed += not result["problems"]
                mark = "PASS" if not result["problems"] else "FAIL"
                print(f"{mark} {result['case']}: {result['calls']} {result['seconds']}s "
                      f"{'; '.join(result['problems'])} | {result['reply']!r}", flush=True)
    print(f"{provider.model}: {passed}/{total} passed")
    return 0 if passed == total else 1


raise SystemExit(asyncio.run(main()))
