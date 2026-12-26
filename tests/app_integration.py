"""Chats, settings, the API and both kinds of model service, against fake servers.

    server/.venv/bin/python tests/app_integration.py

Needs no GPU, real model, T3 or browser, and makes no outside request.
"""

import asyncio
import os
import socket
import stat
import sys
import tempfile
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "server"), str(HERE)]
for name in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY", "MCP_CONFIG"):
    os.environ.pop(name, None)

import fake_llm  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from loguru import logger  # noqa: E402
from pipecat.adapters.llm.schemas.function_schema import FunctionSchema  # noqa: E402
from pipecat.adapters.llm.schemas.tools_schema import ToolsSchema  # noqa: E402
from pipecat.frames.frames import EndFrame, LLMMessagesAppendFrame  # noqa: E402
from pipecat.pipeline.pipeline import Pipeline  # noqa: E402
from pipecat.pipeline.worker import PipelineWorker  # noqa: E402
from pipecat.processors.aggregators.llm_context import LLMContext  # noqa: E402
from pipecat.processors.aggregators.llm_response_universal import (  # noqa: E402
    LLMContextAggregatorPair,
)
from pipecat.workers.runner import WorkerRunner  # noqa: E402

from llm import anthropic_base, llm_service, log_filter  # noqa: E402
from mcp_config import ConfigError  # noqa: E402
from settings import Providers, ToolServers  # noqa: E402
from store import Store  # noqa: E402
from transcript import Hear, Recorder, Reply, TypedTurns, past_messages  # noqa: E402
from web import LocalOnly, add_api  # noqa: E402

logger.remove()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def check_store(folder: Path):
    store = Store(folder / "data" / "chats.db")
    assert stat.S_IMODE((folder / "data" / "chats.db").stat().st_mode) == 0o600
    chat = store.create("  a   long first message that goes on and on past the title limit", "x")
    assert chat["title"].endswith("…") and len(chat["title"]) <= 49
    assert store.add(chat["id"], "user", "hello")
    store.rename(chat["id"], "Renamed")
    store.use(chat["id"], "y", "https://a:443")
    store.use(chat["id"], "y", "https://a:443")
    assert store.chat(chat["id"])["shared"] == ["https://a:443"]
    assert store.delete(chat["id"]) and store.add(chat["id"], "user", "late") is None
    assert store.messages(chat["id"]) == [] and store.chats() == []
    said = [{"text": "x", "role": "assistant"}, {"text": "q", "role": "user"},
            {"text": "", "role": "assistant"}]
    assert past_messages(said) == [{"role": "user", "content": "q"}]
    print("PASS  chats are private, titled, renamed and really deleted")


def check_settings(folder: Path):
    providers = Providers(folder / "config")
    assert providers.default() == "ollama" and providers.get("ollama").local
    assert providers.all()["anthropic"].problem == "No API key saved"
    saved = providers.save("openai", {"model": "m", "key": "sk-secret"})
    assert saved.key == "sk-secret" and "sk-secret" not in str(saved.public())
    for name in ("providers.json", "secrets.json"):
        assert stat.S_IMODE((folder / "config" / name).stat().st_mode) == 0o600
    moved = providers.save("openai", {"base_url": "https://elsewhere.example/v1"})
    assert not moved.key, "a key must not follow to another address"
    assert not providers.save("mine", {"base_url": "http://localhost:1/v1", "model": "a",
                                       "off_machine": True}).local
    assert not providers.save("ollama", {"model": "big:cloud"}).local
    for bad in ({"base_url": "http://example.com/v1"}, {"base_url": "https://u:p@x.com"},
                {"base_url": "file:///etc/passwd"}):
        try:
            providers.save("bad", bad)
            raise AssertionError(bad)
        except ConfigError:
            pass
    os.environ["LLM_BASE_URL"] = "http://127.0.0.1:5/v1"
    os.environ["LLM_API_KEY"] = "env-key"
    assert providers.default() == "env" and providers.get("env").key == "env-key"
    assert not providers.save("env", {"base_url": "https://other.example/v1"}).key
    del os.environ["LLM_API_KEY"]
    assert anthropic_base("https://x/v1") == "https://x"
    try:
        ToolServers(folder / "config" / "other.json").save(
            "x", {"url": "https://a.example/${HOME}"})
        raise AssertionError("an environment variable was accepted from the page")
    except ConfigError:
        pass
    del os.environ["LLM_BASE_URL"]

    servers = ToolServers(folder / "config" / "mcp.json")
    servers.save("a", {"url": "https://a.example/mcp", "token": "t0ken", "tools": {"r": "allow"}})
    token = folder / "config" / "tokens" / "a"
    assert token.read_text() == "t0ken\n" and "t0ken" not in str(servers.list())
    servers.save("a", {"url": "https://b.example/mcp"})
    assert not token.exists() and not servers.list()[0]["has_token"]
    servers.path.write_text('{"mcpServers": {"c": {"command": "true", "allow": ["x"]}}}')
    for bad in ({"url": "https://a.example"},):
        try:
            servers.save("c", bad)
            raise AssertionError("a command server was changed")
        except ConfigError:
            pass
    servers.save("c", {"tools": {"x": "confirm", "y": "off"}, "enabled": False,
                       "command": "rm"})
    assert servers.entry("c") == {"command": "true", "allow": [], "confirm": ["x"],
                                  "disabled": True}
    servers.path.write_text("{typo")
    try:
        servers.save("d", {"url": "https://a.example"})
        raise AssertionError("overwrote a broken file")
    except ConfigError:
        assert servers.path.read_text() == "{typo"
    print("PASS  keys and tokens stay private; commands can only be set in the file")


def check_api(folder: Path, port: int):
    store = Store(folder / "api.db")
    app = FastAPI()
    app.add_middleware(LocalOnly)
    add_api(app, store, Providers(folder / "api"), ToolServers(folder / "api" / "mcp.json"))
    client = TestClient(app, base_url="http://localhost:1")
    chat = store.create("hi", "ollama")["id"]
    assert client.get("/api/chats").json()["chats"][0]["id"] == chat
    assert client.patch(f"/api/chats/{chat}", json={"title": "New"}).json()["title"] == "New"
    assert client.get(f"/api/chats/{chat}", headers={"origin": "http://evil.example"}
                      ).status_code == 403
    assert client.get("/api/chats", headers={"host": "evil.example"}).status_code == 403
    assert client.put("/api/providers/openai", content="{}").status_code == 415
    body = {"base_url": f"http://127.0.0.1:{port}/v1", "model": "fake-small", "key": "test-key"}
    response = client.put("/api/providers/fake", json=body)
    assert response.status_code == 200 and "test-key" not in response.text
    assert client.post("/api/providers/fake/test", json={}).json()["ok"]
    client.put("/api/providers/fake", json={"key": "wrong"})
    assert client.post("/api/providers/fake/test", json={}).json()["detail"] == (
        "The key was refused.")
    client.put("/api/providers/claude2", json={**body, "kind": "anthropic",
                                               "base_url": f"http://127.0.0.1:{port}"})
    assert client.post("/api/providers/claude2/test", json={}).json()["ok"]
    assert client.put("/api/providers/x", json={"base_url": "nope"}).status_code == 400
    assert client.delete(f"/api/chats/{chat}").status_code == 200
    assert client.get(f"/api/chats/{chat}").status_code == 404
    print("PASS  the API is same-origin only, never returns a key, and tests providers")


async def converse(provider, store, turns: list[str], chat=None):
    """Typed turns through a real pipeline and model service."""
    sent, ran = [], []

    async def notify(payload):
        sent.append(payload)

    async def look_up(params):
        ran.append(dict(params.arguments))
        await recorder.tool(params.tool_call_id, "test", "look_up", "running", ["name"])
        await recorder.tool(params.tool_call_id, "test", "look_up", "finished", ["name"])
        await params.result_callback("forty two")

    recorder = Recorder(store, notify, chat, provider, None)
    context = LLMContext(past_messages(store.messages(chat)) if chat else [])
    context.set_tools(ToolsSchema(standard_tools=[FunctionSchema(
        name="look_up", description="Look up", properties={"name": {"type": "string"}},
        required=[], handler=look_up)]))
    hear = Hear(recorder)
    hear.already(context.get_messages())
    user, assistant = LLMContextAggregatorPair(context)
    llm = llm_service(provider)
    errors = []

    @llm.event_handler("on_error")
    async def on_error(llm, error):
        errors.append(error.error)
        await recorder.problem(error.error)

    worker = PipelineWorker(Pipeline([user, hear, llm, Reply(recorder), assistant]),
                            idle_timeout_secs=None)
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    running = asyncio.create_task(runner.run())
    await asyncio.sleep(0.2)
    for turn in turns:
        before = len(fake_llm.Handler.seen)
        await worker.queue_frames(
            [LLMMessagesAppendFrame([{"role": "user", "content": turn}], run_llm=True)])
        for _ in range(100):
            await asyncio.sleep(0.05)
            if len(fake_llm.Handler.seen) > before and not recorder._streaming:
                break
        await asyncio.sleep(0.3)
    await worker.queue_frames([EndFrame()])
    await asyncio.wait_for(running, 20)
    return recorder.chat, sent, ran, errors


async def check_interrupted(folder: Path, port: int):
    """Stopping a reply keeps what was said and marks it."""
    providers = Providers(folder / "stop")
    provider = providers.save("s", {"base_url": f"http://127.0.0.1:{port}/v1",
                                    "model": "fake-small", "key": "test-key"})
    store = Store(folder / "stop.db")

    async def notify(payload):
        pass

    recorder = Recorder(store, notify, None, provider, None)
    user, assistant = LLMContextAggregatorPair(LLMContext())
    worker = PipelineWorker(
        Pipeline([user, Hear(recorder), llm_service(provider), Reply(recorder), assistant]),
        idle_timeout_secs=None)
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    running = asyncio.create_task(runner.run())
    await asyncio.sleep(0.2)
    await worker.queue_frames(
        [LLMMessagesAppendFrame([{"role": "user", "content": "slow one"}], run_llm=True)])
    for _ in range(100):
        await asyncio.sleep(0.1)
        if recorder.chat and store.messages(recorder.chat)[1:] and recorder._reply["text"]:
            break
    await user.broadcast_interruption()
    await asyncio.sleep(1)
    reply = store.messages(recorder.chat)[-1]
    assert reply["note"] == "stopped" and reply["text"].startswith("You"), reply
    await worker.queue_frames([EndFrame()])
    await asyncio.wait_for(running, 20)
    print("PASS  a stopped reply is kept and marked")


async def check_typing(folder: Path, port: int):
    """Messages typed quickly, or over a reply, keep their order."""
    provider = Providers(folder / "typing").save(
        "s", {"base_url": f"http://127.0.0.1:{port}/v1", "model": "fake-small", "key": "test-key"})
    store = Store(folder / "typing.db")

    async def notify(payload):
        pass

    recorder = Recorder(store, notify, None, provider, None)
    context = LLMContext()
    user, assistant = LLMContextAggregatorPair(context)
    worker = PipelineWorker(
        Pipeline([user, Hear(recorder), llm_service(provider), Reply(recorder), assistant]),
        idle_timeout_secs=None)
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    running = asyncio.create_task(runner.run())
    await asyncio.sleep(0.2)
    turns = TypedTurns(recorder, user, worker)
    await asyncio.gather(turns.say("one"), turns.say("two slow"))
    await asyncio.sleep(1.5)
    await turns.say("three")
    await asyncio.sleep(1.5)
    said = store.messages(recorder.chat)
    users = [m["text"] for m in said if m["role"] == "user"]
    assert users == ["one", "two slow", "three"], said
    partial = said[[m["text"] for m in said].index("two slow") + 1]
    assert partial["role"] == "assistant" and partial["note"] == "stopped", said
    assert said[-1]["text"] == "You said: three. That is user turn 3.", said
    order = [m["role"] for m in context.get_messages()]
    assert order[-3:] == ["assistant", "user", "assistant"], context.get_messages()
    await worker.queue_frames([EndFrame()])
    await asyncio.wait_for(running, 20)
    print("PASS  quick and interrupting typed messages keep their order")


async def check_models(folder: Path, port: int):
    providers = Providers(folder / "models")
    one = providers.save("one", {"base_url": f"http://127.0.0.1:{port}/v1", "model": "fake-small",
                                 "key": "test-key", "name": "Fake OpenAI"})
    two = providers.save("two", {"base_url": f"http://127.0.0.1:{port}", "model": "fake-large",
                                 "key": "test-key", "kind": "anthropic", "name": "Fake Claude"})
    store = Store(folder / "models.db")
    chat, sent, ran, errors = await converse(
        one, store, ["hello there", 'use tool look_up {"name": "secret-value"}'])
    said = store.messages(chat)
    assert [m["role"] for m in said] == ["user", "assistant", "user", "assistant"], said
    assert said[1]["text"] == "You said: hello there. That is user turn 1."
    assert said[1]["provider"] == "Fake OpenAI" and said[1]["model"] == "fake-small"
    assert "forty two" in said[3]["text"] and ran == [{"name": "secret-value"}], (
        said, ran, fake_llm.Handler.seen[-2:])
    assert said[3]["activity"][0]["status"] == "finished"
    assert "secret-value" not in str(said[3]) and "forty two" not in str(said[3]["activity"])
    assert sent[0]["type"] == "chat" and not errors, errors

    chat2, _, ran, errors = await converse(
        two, store, ["and again", 'use tool look_up {"name": "n"}'], chat)
    said = store.messages(chat)
    assert chat2 == chat and len(said) == 8 and not errors, (said, errors)
    assert said[5]["text"].endswith("That is user turn 3."), "history must follow the switch"
    assert said[5]["model"] == "fake-large" and said[1]["model"] == "fake-small"
    assert "forty two" in said[7]["text"] and ran == [{"name": "n"}]
    print("PASS  OpenAI and Claude services answer, call tools and share a chat's history")

    _, _, _, errors = await converse(one, store, ["please break"], chat)
    assert errors and "failed (400)" in errors[0]
    assert store.messages(chat)[-1]["note"] == errors[0]
    assert "PROVIDER-TEXT" not in str(store.messages(chat)) + str(errors)
    print("PASS  a failing model says so, without the service's own text")

    logged = []
    sink = logger.add(logged.append, level="DEBUG",
                      filter=lambda r: r["level"].no >= 30 and log_filter(r))
    for provider in (one, two):
        _, _, _, errors = await converse(provider, store, ["please break"], chat)
        assert errors == ["The model service failed (400)."], errors
    logger.warning("x: Failed to parse function call arguments: PRIVATE-ARGUMENT")
    logger.remove(sink)
    text = "".join(logged)
    assert "PROVIDER-TEXT" not in text and "PRIVATE-ARGUMENT" not in text, text
    print("PASS  provider error text and tool arguments stay out of the log")

    blocked = []

    class Never(Recorder):
        async def user(self, text):
            blocked.append(text)

    before = len(fake_llm.Handler.seen)
    recorder = Never(store, None, None, one, None)
    user, assistant = LLMContextAggregatorPair(LLMContext())
    worker = PipelineWorker(Pipeline([user, Hear(recorder, True), llm_service(one), assistant]),
                            idle_timeout_secs=None)
    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(worker)
    running = asyncio.create_task(runner.run())
    await asyncio.sleep(0.2)
    await worker.queue_frames(
        [LLMMessagesAppendFrame([{"role": "user", "content": "secret"}], run_llm=True)])
    await asyncio.sleep(1)
    await worker.queue_frames([EndFrame()])
    await asyncio.wait_for(running, 20)
    assert len(fake_llm.Handler.seen) == before and not blocked
    print("PASS  a session without consent sends the model nothing, however it is asked")


if __name__ == "__main__":
    port = free_port()
    server = fake_llm.serve(port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        check_store(folder)
        check_settings(folder)
        check_api(folder, port)
        asyncio.run(asyncio.wait_for(check_models(folder, port), 120))
        asyncio.run(asyncio.wait_for(check_interrupted(folder, port), 60))
        asyncio.run(asyncio.wait_for(check_typing(folder, port), 60))
    server.shutdown()
    print("App integration checks passed")
