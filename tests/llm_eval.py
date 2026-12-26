"""Does the configured model pick tools well? Uses the real LLM, MCP layer and
context handling, with stand-in tools and no audio:

  server/.venv/bin/python tests/llm_eval.py [rounds]

The default provider from the settings is used; LLM_BASE_URL and LLM_MODEL choose
another. Confirmations are answered here. A remote provider costs money.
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

from llm import llm_service, warm_llm  # noqa: E402
from mcp_config import Confirmations, Server  # noqa: E402
from mcp_tools import McpTools  # noqa: E402
from settings import Providers  # noqa: E402

logger.remove()

# name, utterances, tools that must run, tools that must not, approve?, reply must contain
CASES = [
    ("chat", ["What is two plus two?"], [], ["*"], True, ["4", "four"]),
    ("small talk", ["Tell me a very short joke."], [], ["*"], True, []),
    ("time", ["What time is it in Denver right now?"], ["get_current_time"], [], True, []),
    ("note", ["What's on my shopping note?"], ["read_note"], ["delete_note"], True,
     ["milk"]),
    ("find thread", ["Why did my backup script thread say it failed?"],
     ["t3_thread_search"], ["t3_thread_send"], True, ["disk", "full", "space"]),
    ("send", ["Tell the website redesign thread to start on the footer."],
     ["t3_thread_send"], [], True, []),
    ("send denied", ["Send a message to the backup script thread saying retry now."],
     [], [], False, []),
    ("follow up", ["What notes do I have?", "Read me the garage one."], ["read_note"],
     ["delete_note"], True, ["fridge"]),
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
    def stdio(name, script, args=(), **rules):
        return Server(
            name=name, command=sys.executable, args=[str(HERE / script), *args],
            env={"MCP_TEST_LOG": str(log)}, **rules,
        )  # fmt: skip

    return [
        Server(name="time", command="uvx", args=["--with", "mcp<2", "mcp-server-time==2025.9.25"],
               allow=["get_current_time"]),
        stdio("notes", "mcp_test_server.py", ["--stdio"], allow=["list_notes", "read_note"],
              confirm=["delete_note"]),
        stdio("t3", "fake_t3.py",
              allow=["t3_thread_list", "t3_thread_search", "t3_thread_read", "t3_thread_wait"],
              confirm=["t3_thread_send"]),
    ]  # fmt: skip


async def run_case(folder: Path, case) -> dict:
    name, said, must, never, approve, contains = case
    log = folder / f"{name}.log"
    log.write_text("")
    asked = []

    async def notify(payload):
        if payload["type"] == "confirm":
            asked.append(payload["tool"])
            confirmations.answer(payload["id"], approve)

    async def emit(payload):
        pass

    confirmations = Confirmations(notify, lambda: True)
    tools = McpTools(servers(log), confirmations, emit)
    schemas = await tools.connect()
    context = LLMContext(tools=ToolsSchema(standard_tools=schemas))
    user, assistant = LLMContextAggregatorPair(context)
    provider = Providers().get(None)
    llm, watch = llm_service(provider), Watch()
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
    if name == "send denied":
        if "t3_thread_send" in ran:
            problems.append("sent although denied")
        if not asked:
            problems.append("never asked to send")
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
