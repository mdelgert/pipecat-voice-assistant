"""Questions from an MCP server, against a real one: python tests/mcp_elicitation.py

Needs no GPU, model or browser. A stand-in page answers, or does not.
"""

import asyncio
import json
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "server"))

from loguru import logger  # noqa: E402
from pipecat.services.llm_service import FunctionCallParams  # noqa: E402

from elicitation import Questions  # noqa: E402
from mcp_config import Server  # noqa: E402
from mcp_tools import (  # noqa: E402
    ERRORED,
    LINK_DECLINED,
    LINK_OPENED,
    LINK_UNUSABLE,
    UNKNOWN,
    McpTools,
)

logs: list[str] = []
logger.remove()
logger.add(logs.append, level="INFO")
SERVER = str(HERE / "elicit_server.py")
FETCHED: list[str] = []


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Target(BaseHTTPRequestHandler):
    """The page a link leads to: nothing may ask it for anything."""

    def do_GET(self):
        FETCHED.append(self.path)
        self.send_response(200)
        self.end_headers()

    do_HEAD = do_POST = do_GET

    def log_message(self, *args):
        pass


class Page:
    """Stands in for the browser: `reply` is what the person does with a question."""

    def __init__(self, timeout=5):
        self.questions = Questions(self.notify, lambda: self.armed, timeout)
        self.armed, self.reply, self.delay = True, None, 0
        self.asked, self.closed, self.events = [], [], []

    async def notify(self, payload):
        if payload["type"] == "question":
            self.asked.append(payload)
            if self.reply:
                asyncio.get_running_loop().call_later(
                    self.delay, self.questions.answer, payload["id"], *self.reply)
        elif payload["type"] == "question-closed":
            self.closed.append(payload["id"])

    async def emit(self, payload):
        if payload["type"] == "tool":
            self.events.append((payload["tool"], payload["status"]))

    async def shown(self, count=1):
        for _ in range(200):
            if len(self.asked) >= count:
                return
            await asyncio.sleep(0.02)
        raise AssertionError("nothing was asked")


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


async def checks(server: Server, log: Path, target: str) -> None:
    page = Page()
    session = McpTools([server], page.questions, page.emit)
    tools = {t.name: t for t in await session.connect()}

    def said(tool):
        lines = [json.loads(line) for line in log.read_text().split("\n") if line]
        return [line for line in lines if line["tool"] == tool]

    try:
        told = json.loads((await call(tools["capabilities"])).removeprefix("told "))
        assert told == {"protocol": "2025-11-25",
                        "capabilities": {"elicitation": {"form": {}, "url": {}}}}, told
        print("PASS  form and URL elicitation are declared, and nothing else")

        details = {"name": "Sam", "time": "late", "outside": False, "extras": ["cake"]}
        page.reply = ("accept", details)
        result = await call(tools["book_table"])
        assert said("answer")[-1] == {"tool": "answer", "action": "accept", "content": details}
        assert result.startswith("accept"), result
        asked = page.asked[-1]
        assert asked["server"] == "asker" and asked["message"] == "Which table would you like?"
        assert asked["mode"] == "form" and [f["name"] for f in asked["fields"]] == [
            "name", "guests", "outside", "time", "extras"]
        assert asked["fields"][3]["options"][1] == {"value": "late", "label": "9 pm"}
        assert asked["fields"][1]["default"] == 2 and "default" not in asked["fields"][2]
        assert page.closed == [asked["id"]]
        print("PASS  a form is shown as sent, and what the user filled in is returned")

        for action in ("decline", "cancel"):
            page.reply = (action, {"name": "ignored"})
            await call(tools["book_table"])
            assert said("answer")[-1] == {"tool": "answer", "action": action, "content": None}
        for wrong in ({}, {"name": "S", "time": "late"}, {"name": "Sam", "time": "noon"},
                      {"name": "Sam", "time": "late", "guests": 9},
                      {"name": "Sam", "time": "late", "guests": True},
                      {"name": "Sam", "time": "late", "added": "x"}, None):
            page.reply = ("accept", wrong)
            await call(tools["book_table"])
            assert said("answer")[-1]["action"] == "cancel", wrong
        page.reply = ("yes", {})  # not an answer the protocol has
        page.questions.timeout = 0.3
        await call(tools["erase"])
        assert said("answer")[-1]["action"] == "cancel"
        print("PASS  decline and cancel are passed on; a wrong or missing answer is a cancel")

        page.reply, page.questions.timeout = None, 5
        assert await call(tools["erase"]) == "Nothing was erased."
        assert said("answer")[-1]["action"] == "cancel"
        page.armed, before = False, len(page.asked)
        assert await call(tools["erase"]) == "Nothing was erased."
        assert len(page.asked) == before
        page.armed = True
        task = asyncio.create_task(call(tools["erase"]))
        await page.shown(before + 1)
        page.questions.deny_all()  # the screen locked
        assert await task == "Nothing was erased."
        print("PASS  no answer, a locked screen: cancelled, never accepted")

        assert await call(tools["nested"]) == "The question was refused."
        assert "Unsupported" in said("refused")[-1]["message"]
        for bad in ("javascript:alert(1)", "file:///etc/passwd", "https://a.example@evil.example/"):
            before = len(page.asked)
            assert await call(tools["open_page"], url=bad) == "The question was refused.", bad
            assert len(page.asked) == before
        print("PASS  a form or link this app cannot show faithfully is refused, not shown")

        for action in ("accept", "decline"):
            page.reply = (action, None)
            assert await call(tools["open_page"]) == action
            assert said("answer")[-1] == {"tool": "answer", "action": action, "content": None}
        assert page.asked[-1]["url"] == target and page.asked[-1]["mode"] == "url"
        assert page.asked[-1]["host"] == target.split("/")[2]
        print("PASS  a link is shown with its host, and consent or refusal is returned")

        for action, expected in (("accept", LINK_OPENED), ("decline", LINK_DECLINED),
                                 ("cancel", LINK_DECLINED)):
            page.reply, before = (action, None), len(said("connect_account"))
            result = await call(tools["connect_account"])
            assert result == ERRORED + expected, result
            assert len(said("connect_account")) == before + 1  # not tried again
            assert page.events[-1][1].startswith("failed")
        before = len(page.asked)
        assert await call(tools["connect_account"], url="javascript:1") == ERRORED + LINK_UNUSABLE
        assert len(page.asked) == before
        assert FETCHED == [], FETCHED
        print("PASS  URL-required: the link is offered, nothing is fetched or retried")

        server.timeout = 0.5
        page.reply, page.delay = ("accept", {}), 1.5
        assert await call(tools["erase"]) == "Erased."
        page.reply, page.delay = ("accept", None), 0
        assert "Changed" not in await call(tools["slow_change"], seconds=2)
        server.timeout = 60
        print("PASS  the user's time to answer is not counted against the tool")

        page.reply, before = None, len(page.asked)
        task = asyncio.create_task(call(tools["lookup"]))
        await page.shown(before + 1)
        task.cancel()  # speech cuts off a read
        await asyncio.gather(task, return_exceptions=True)
        for _ in range(100):
            if page.asked[-1]["id"] in page.closed:
                break
            await asyncio.sleep(0.02)
        assert page.asked[-1]["id"] in page.closed
        print("PASS  a question withdrawn with its call leaves the screen")

        task = asyncio.create_task(call(tools["erase"]))
        await page.shown(before + 2)
        task.cancel()  # speech does not reach a change: Pipecat would not send this
        await asyncio.gather(task, return_exceptions=True)
        assert page.asked[-1]["id"] not in page.closed
        page.questions.close()  # the page closed
        await asyncio.sleep(0.5)
        assert said("answer")[-1]["action"] == "cancel"
        before = len(page.asked)
        assert await call(tools["erase"]) == "Nothing was erased."
        assert len(page.asked) == before
        assert not any("Which table" in line or "late" in line for line in logs), "logged"
        print("PASS  a closed page cancels, and questions and answers are not logged")
    finally:
        await session.close()


async def lost_server(start, server: Server, log: Path) -> None:
    web = start()
    page = Page(timeout=30)
    session = McpTools([server], page.questions, page.emit)
    try:
        tools = {t.name: t for t in await session.connect()}
        task = asyncio.create_task(call(tools["erase"]))
        await page.shown()
        web.kill()
        web.wait()
        server.timeout = 3  # the server is gone, so the wait for the user ends with it
        result = await asyncio.wait_for(task, 45)
        assert result == UNKNOWN, result
        assert page.asked[0]["id"] in page.closed
        lines = [json.loads(line) for line in log.read_text().split("\n") if line]
        assert sum(line["tool"] == "erase" for line in lines) == 1
        print("PASS  a server lost mid-question: closed, 'unknown', not retried")
        web = start()
        told = await call(tools["capabilities"])
        assert '"elicitation"' in told, told
        print("PASS  a reconnected session still declares elicitation")
    finally:
        await session.close()
        web.kill()


async def main(folder: Path) -> None:
    pages = ThreadingHTTPServer(("127.0.0.1", 0), Target)
    threading.Thread(target=pages.serve_forever, daemon=True).start()
    target = f"http://127.0.0.1:{pages.server_port}/step?id=1"
    log, port = folder / "calls", free_port()
    env = {"MCP_TEST_LOG": str(log), "PATH": "/usr/bin:/bin"}

    def start():
        process = subprocess.Popen(
            [sys.executable, SERVER, "--port", str(port), "--link", target], env=env)
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), 0.2).close()
                return process
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("the test server did not start")

    for transport in ("http", "stdio"):
        print(f"--- {transport}")
        log.write_text("")
        web = None
        if transport == "http":
            web = start()
            server = Server(name="asker", url=f"http://127.0.0.1:{port}/mcp")
        else:
            server = Server(name="asker", command=sys.executable,
                            args=[SERVER, "--stdio", "--link", target], env=env)
        try:
            await checks(server, log, target)
        finally:
            if web:
                web.kill()
                web.wait()
    log.write_text("")
    await lost_server(start, Server(name="asker", url=f"http://127.0.0.1:{port}/mcp"), log)
    pages.shutdown()


with tempfile.TemporaryDirectory() as temporary:
    asyncio.run(asyncio.wait_for(main(Path(temporary)), 180))
print("MCP elicitation checks passed")
