"""The MCP layer against a real server: server/.venv/bin/python tests/mcp_integration.py

Needs no GPU, model, T3 or browser.
"""

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "server"))

import httpx2  # noqa: E402
from loguru import logger  # noqa: E402
from pipecat.frames.frames import LLMTextFrame  # noqa: E402
from pipecat.services.llm_service import FunctionCallParams  # noqa: E402
from pipecat.services.openai.base_llm import BaseOpenAILLMService as OpenAILLMService  # noqa: E402

import mcp_tools  # noqa: E402
from llm import NO_ANSWER, LLMService  # noqa: E402
from mcp_config import MAX_RESULT, Confirmations, Server, load  # noqa: E402
from mcp_tools import (  # noqa: E402
    DECLINED,
    ERRORED,
    NO_CONTENT,
    SIGNED_OUT,
    TIMED_OUT,
    UNKNOWN,
    McpTools,
    probe,
)
from oauth import OAuth  # noqa: E402

logger.remove()
TOKEN = "test-token-not-secret"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def call(tool, **arguments):
    results = []

    async def done(result, **kwargs):
        results.append(result)

    await tool.handler(
        FunctionCallParams(
            function_name=tool.name, tool_call_id="t", arguments=arguments,
            llm=None, pipeline_worker=None, context=None, result_callback=done,
        )
    )
    return results[-1]


async def empty_answers() -> None:
    """The model service asks once more, then says it has no answer."""

    async def run(*replies):
        llm = LLMService(api_key="x", settings=LLMService.Settings(model="x"))
        said, pending = [], list(replies)

        async def push(service, frame, *args):
            said.append(frame.text)

        async def answer(service, context):
            reply = pending.pop(0)
            if reply:
                await service.push_frame(LLMTextFrame(reply))

        # Stubbed below our class, so its own push_frame still sees each frame.
        had = OpenAILLMService.__dict__.get("push_frame")
        original, OpenAILLMService._process_context = OpenAILLMService._process_context, answer
        OpenAILLMService.push_frame = push
        try:
            await llm._process_context(None)
        finally:
            OpenAILLMService._process_context = original
            if had:
                OpenAILLMService.push_frame = had
            else:
                del OpenAILLMService.push_frame
        return said, len(pending)

    assert await run("Hello", "unused") == (["Hello"], 1)
    assert await run("", "Hello") == (["Hello"], 0)
    assert await run("", " ") == ([" ", NO_ANSWER], 0)
    print("PASS  an empty answer is asked again once, then admitted")


async def slow_and_cached(folder: Path) -> None:
    """A server that does not answer holds up only its own tools; uvx uses its cache first."""
    local = {"command": sys.executable, "args": [str(HERE / "mcp_test_server.py"), "--stdio"],
             "env": {"MCP_TEST_LOG": str(folder / "calls")}}
    settings = folder / "slow.json"
    settings.write_text(json.dumps({"mcpServers": {
        "silent": {"command": "sleep", "args": ["60"]}, "first": local, "second": local}}))
    seen = []

    async def arrived():
        seen.append((time.monotonic() - started, len(session.tools),
                     {s["name"]: s["tools"] for s in session.status}))

    async def emit(payload):
        pass

    session = McpTools(load(settings)[0], Confirmations(emit, lambda: True), emit)
    was, mcp_tools.CONNECT_TIMEOUT = mcp_tools.CONNECT_TIMEOUT, 6
    started = time.monotonic()
    try:
        await session.connect(arrived)
    finally:
        mcp_tools.CONNECT_TIMEOUT = was
        await session.close()
    assert seen[1][0] < 5 and seen[1][1] == 11, seen
    assert seen[1][2] == {"first": 11, "second": 0}, seen  # whichever of them was quicker
    assert [s["name"] for s in session.status] == ["silent", "first", "second"]
    assert session.status[0]["problem"] and seen[-1][0] >= 6, session.status
    print("PASS  tools arrive server by server, and names go in the order of the settings")

    # A stand-in uvx that, like the real one, fails at once when told to stay offline
    # with nothing in its cache.
    tried, uvx = folder / "tried", folder / "uvx"
    for cached, pinned, expected in ((True, True, ["1"]), (False, True, ["1", "-"]), (True, False, ["-"])):
        tried.write_text("")
        uvx.write_text(f"""#!/bin/sh
echo "${{UV_OFFLINE:--}}" >>{tried}
[ "$UV_OFFLINE" != 1 ] || {"true" if cached else "exit 2"}
exec {sys.executable} {HERE / "mcp_test_server.py"} --stdio
""")
        uvx.chmod(0o755)
        server = Server(name="clock", command=str(uvx), args=["x==1.0" if pinned else "x"],
                        env={"MCP_TEST_LOG": str(folder / "calls")})
        found, problem = await mcp_tools.discover(server)
        assert found and not problem, problem
        assert tried.read_text().split() == expected, (cached, pinned, tried.read_text())
    print("PASS  a pinned uvx server starts from the cache, and is downloaded if it is not there")


async def main(folder: Path) -> None:
    log, token_file = folder / "calls", folder / "token"
    token_file.write_text(TOKEN)
    port = free_port()
    env = {**os.environ, "MCP_TEST_TOKEN": TOKEN, "MCP_TEST_LOG": str(log)}
    def start_web():
        process = subprocess.Popen(
            [sys.executable, HERE / "mcp_test_server.py", "--port", str(port)], env=env
        )
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        return process

    web = start_web()
    url = f"http://127.0.0.1:{port}/mcp"
    settings = folder / "mcp.json"
    settings.write_text(json.dumps({"mcpServers": {
        "notes": {"url": url, "bearerTokenFile": str(token_file), "timeout": 2},
        "badtoken": {"url": url, "headers": {"authorization": "Bearer wrong"}},
        "down": {"url": f"http://127.0.0.1:{free_port()}/mcp"},
        "stdio": {"command": sys.executable, "args": [str(HERE / "mcp_test_server.py"), "--stdio"],
                  "env": {"MCP_TEST_LOG": str(log)}},
    }}))  # fmt: skip
    servers, problems = load(settings)
    assert len(servers) == 4 and not problems, problems

    asked, armed, answer, events = [], [True], [None], []

    async def notify(payload):
        if payload["type"] == "confirm":
            asked.append(payload)
            if answer[0] is not None:
                confirmations.answer(payload["id"], answer[0])

    confirmations = Confirmations(notify, lambda: armed[0], timeout=1)

    async def emit(payload):
        assert "arguments" not in payload and "result" not in payload
        events.append((payload["tool"], payload["status"]))

    session = McpTools(servers, confirmations, emit)

    def calls():
        return [json.loads(line)["tool"] for line in log.read_text().split("\n") if line]

    try:
        tools = {t.name: t for t in await session.connect()}
        status = {s["name"]: s for s in session.status}
        assert set(tools) == {"list_notes", "read_note", "slow_report", "long_text",
                              "delete_note", "slow_write", "say_nothing", "refuse",
                              "secret_admin", "not_for_you", "forbidden"}  # fmt: skip
        assert status["notes"]["tools"] == 11 and not status["notes"]["problem"]
        assert status["stdio"]["tools"] == 0  # the same names, already provided
        assert status["badtoken"]["tools"] == 0 and status["badtoken"]["state"] == "refused", status
        assert status["down"]["tools"] == 0 and status["down"]["state"] == "unreachable"
        print("PASS  discovery; bad token and dead server only lose their own tools")

        assert "milk" in await call(tools["read_note"], name="shopping")
        assert not asked
        print("PASS  every tool is offered, and one declared read-only runs without asking")

        answer[0] = False
        for name in ("secret_admin", "say_nothing"):  # they declare nothing
            assert await call(tools[name]) == DECLINED
        assert [a["tool"] for a in asked] == ["secret_admin", "say_nothing"]
        assert not {"secret_admin", "say_nothing"} & set(calls())
        print("PASS  a tool that does not say it only reads waits for a click")

        answer[0] = True
        result = await call(tools["not_for_you"])
        assert result == ERRORED + "Permission denied.", result
        assert events[-1][1].startswith("failed"), events
        # A bare HTTP 403 loses its status inside the MCP library, so a change
        # can only be reported as unknown; it is not retried.
        assert await call(tools["forbidden"]) == UNKNOWN
        assert events[-1][1].startswith("failed"), events
        assert "forbidden" not in calls()
        assert "eggs" in await call(tools["read_note"], name="shopping")
        print("PASS  a call the server does not permit fails cleanly, and the session goes on")
        asked.clear()

        for reply in (False, None):  # Deny, then no answer
            answer[0] = reply
            assert await call(tools["delete_note"], name="garage") == DECLINED
        armed[0] = False  # microphone off: not even asked
        answer[0] = True
        before = len(asked)
        assert await call(tools["delete_note"], name="garage") == DECLINED
        assert len(asked) == before and "delete_note" not in calls()
        armed[0], answer[0] = True, None
        pending = asyncio.create_task(call(tools["delete_note"], name="garage"))
        await asyncio.sleep(0.2)
        confirmations.deny_all()  # mute, lock or disconnect
        assert await pending == DECLINED and "delete_note" not in calls()
        print("PASS  no delete without a click: denied, ignored, mic off, muted while asking")

        answer[0] = True
        assert await call(tools["delete_note"], name="garage") == "Deleted garage."
        assert calls().count("delete_note") == 1
        assert json.loads(asked[-1]["arguments"]) == {"name": "garage"}
        assert tools["delete_note"].handler._pipecat_cancel_on_interruption is False
        assert tools["read_note"].handler._pipecat_cancel_on_interruption is True
        print("PASS  an approved delete runs once and is not cancelled by barge-in")

        events.clear()
        assert await call(tools["say_nothing"]) == NO_CONTENT
        assert events[-1][1].startswith("finished"), events
        refused = await call(tools["refuse"])
        assert refused.startswith(ERRORED), refused
        assert events[-1][1].startswith("failed"), events
        print("PASS  an empty result is success, and a server's refusal is a failure")

        long = await call(tools["long_text"])
        assert len(long) < MAX_RESULT + 20 and long.endswith("[cut off]")
        assert await call(tools["slow_report"], seconds=5) == TIMED_OUT
        task = asyncio.create_task(call(tools["slow_report"], seconds=1.5))
        await asyncio.sleep(0.3)
        task.cancel()  # what barge-in does to a read
        assert (await asyncio.gather(task, return_exceptions=True))[0].__class__.__name__ == (
            "CancelledError"
        )
        assert "eggs" in await call(tools["read_note"], name="shopping")
        print("PASS  long results are cut, slow calls time out, and a cancelled call is harmless")

        async def finished(count):
            for _ in range(40):
                if calls().count("slow_write_finished") == count:
                    return True
                await asyncio.sleep(0.1)
            return False

        answer[0] = True
        assert await call(tools["slow_write"], seconds=2.5) == TIMED_OUT
        assert await finished(1)
        task = asyncio.create_task(call(tools["slow_write"], seconds=1))
        await asyncio.sleep(0.4)
        task.cancel()  # the page closed
        await asyncio.gather(task, return_exceptions=True)
        events.clear()
        assert await finished(2)
        for _ in range(40):  # the result reaches us after the server logs it
            if events:
                break
            await asyncio.sleep(0.05)
        assert events and events[-1][1].startswith("finished"), events
        events.clear()
        task = asyncio.create_task(call(tools["slow_report"], seconds=1))
        await asyncio.sleep(0.3)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert events[-1] == ("slow_report", "cancelled"), events
        print("PASS  an approved change is not cut off by a timeout or a closed page")

        web.terminate()
        web.wait()
        web = start_web()
        assert "eggs" in await call(tools["read_note"], name="shopping")
        print("PASS  a restarted server is reconnected")

        task = asyncio.create_task(call(tools["slow_write"], seconds=1.5))
        await asyncio.sleep(0.6)
        web.kill()
        web.wait()
        assert await task == UNKNOWN
        assert calls().count("slow_write_started") == 3  # never retried
        result = await call(tools["read_note"], name="shopping")
        assert "eggs" not in result and result
        print("PASS  a lost server: a change is 'unknown' and not retried, a read just fails")
    finally:
        await session.close()
        web.kill()


async def sign_in(folder: Path) -> None:
    """A server with its own sign-in: offered, used, revoked, and one we can't join."""
    port, closed = free_port(), free_port()

    def start(port, *flags):
        process = subprocess.Popen([sys.executable, HERE / "oauth_mcp_server.py", str(port), *flags])
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        return process

    web, other = start(port), start(closed, "--no-registration")
    try:
        url = f"http://127.0.0.1:{port}/mcp"
        oauth = OAuth(folder / "oauth")
        settings = folder / "oauth.json"
        entry = {"url": url}
        settings.write_text(json.dumps({"mcpServers": {"cloud": entry}}))
        server = load(settings)[0][0]
        found = await probe(server, oauth)
        assert found["state"] == "signin" and found["signin_at"].endswith("/authorize"), found

        address = await oauth.start(url, "http://127.0.0.1:9", "browser", {"server": "cloud"})
        async with httpx2.AsyncClient() as http:
            back = (await http.get(address)).headers["location"]
        await oauth.finish(back, "browser")
        settings.write_text(json.dumps({"mcpServers": {"cloud": {**entry, "auth": "oauth"}}}))
        server = load(settings)[0][0]
        assert (await probe(server, oauth))["state"] == "connected"
        print("PASS  an OAuth server is recognised from its own answers and signed in to")

        events = []

        async def emit(payload):
            events.append(payload)

        session = McpTools([server], Confirmations(emit, lambda: True), emit, oauth)
        tool = (await session.connect())[0]
        assert "test user" in await call(tool)
        web.terminate()  # its tokens are gone with it
        web.wait()
        web = start(port)
        events.clear()
        assert await call(tool) == SIGNED_OUT
        told = [e for e in events if e["type"] == "servers"]
        assert told and told[-1]["servers"][0]["state"] == "expired", events
        assert (await probe(server, oauth))["state"] == "expired"
        await session.close()
        print("PASS  a sign-in revoked mid-session is reported, and asked for again")

        settings.write_text(json.dumps({"mcpServers": {
            "code": {"url": f"http://127.0.0.1:{closed}/mcp"}}}))
        found = await probe(load(settings)[0][0], oauth)
        assert found["state"] == "token" and "sign up" in found["detail"], found
        print("PASS  a server that lets no app register asks for a token instead")
    finally:
        web.kill()
        other.kill()


with tempfile.TemporaryDirectory() as temporary:
    asyncio.run(empty_answers())
    asyncio.run(asyncio.wait_for(slow_and_cached(Path(temporary)), 60))
    asyncio.run(asyncio.wait_for(main(Path(temporary)), 120))
    asyncio.run(asyncio.wait_for(sign_in(Path(temporary)), 60))
print("MCP integration checks passed")
