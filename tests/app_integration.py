"""Chats, settings, the API and both kinds of model service, against fake servers.

    server/.venv/bin/python tests/app_integration.py

Needs no GPU, real model, T3 or browser, and makes no outside request.
"""

import asyncio
import hashlib
import importlib.util
import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "server"), str(HERE)]
for name in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY", "MCP_CONFIG"):
    os.environ.pop(name, None)

import fake_llm  # noqa: E402
import httpx2  # noqa: E402
from argon2 import PasswordHasher  # noqa: E402
from fastapi import FastAPI, WebSocket, WebSocketDisconnect  # noqa: E402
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

import serve  # noqa: E402
from access import add_access, choose_listening  # noqa: E402
from auth import ATTEMPTS, SESSION_SECONDS, Auth  # noqa: E402
from guard import Guard  # noqa: E402
from instructions import Instructions  # noqa: E402
from llm import anthropic_base, llm_service, log_filter, warm_llm  # noqa: E402
from mcp_config import ConfigError  # noqa: E402
from oauth import OAuth  # noqa: E402
from serve import create_app, ice_servers  # noqa: E402
from settings import Providers, ToolServers, write_private  # noqa: E402
from store import Store  # noqa: E402
from transcript import Hear, Recorder, Reply, TypedTurns, past_messages  # noqa: E402
from web import add_api, add_docs  # noqa: E402

logger.remove()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def check_sign_in_address(folder: Path):
    """The sign-in comes back to the address the page was opened at: here or behind a proxy."""
    port = free_port()
    process = subprocess.Popen([sys.executable, str(HERE / "oauth_mcp_server.py"), str(port),
                                "--authorize-at", "https://auth.example.com"])
    try:
        for _ in range(100):
            with socket.socket() as s:
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        auth = Auth(folder / "proxy")
        auth.set_password("me", "a long test password")
        (auth.folder / "network.json").write_text('{"lan": false, "names": ["voice.example.com"]}')
        servers = ToolServers(folder / "proxy" / "mcp.json")
        servers.save("cloud", {"url": f"http://127.0.0.1:{port}/mcp"})
        app = FastAPI()
        add_api(app, Store(folder / "proxy" / "chats.db"), Providers(folder / "proxy"), servers,
                oauth=OAuth(folder / "proxy" / "oauth"))
        app.add_middleware(Guard, auth=auth)
        forwarded = {"x-forwarded-for": "203.0.113.5", "x-forwarded-proto": "https",
                     "x-forwarded-host": "evil.example", "forwarded": "host=evil.example"}
        # (where the page is opened, what reaches the app, extra headers, the caller)
        for page, base, extra, caller in (
                ("http://localhost:7860", "http://localhost:7860", {}, "127.0.0.1"),
                ("https://voice.example.com", "https://voice.example.com", forwarded,
                 "192.168.100.3")):
            def browser(base=base, caller=caller):
                client = TestClient(app, base_url=base, client=(caller, 5000),
                                    follow_redirects=False)
                return client

            mine, other = browser(), browser()
            for client in (mine, other):
                signed = client.post("/login", headers={**extra, "origin": page}, data={
                    "username": "me", "password": "a long test password"})
                assert signed.status_code == 303, signed.text
                client.headers["cookie"] = signed.headers["set-cookie"].split(";")[0]

            def start(page=page, mine=mine, extra=extra):
                reply = mine.post("/api/tools/cloud/signin", json={},
                                  headers={**extra, "origin": page})
                assert reply.status_code == 200, reply.text
                return urlsplit(reply.json()["url"])

            approval = start()
            asked = parse_qs(approval.query)
            redirect = asked["redirect_uri"][0]
            assert redirect.startswith(f"{page}/api/oauth/") and "evil" not in redirect, redirect
            assert asked["code_challenge_method"] == ["S256"] and asked["state"][0]
            back = urlsplit(httpx2.get(f"http://127.0.0.1:{port}/authorize?{approval.query}")
                            .headers["location"])
            assert f"{back.scheme}://{back.netloc}{back.path}" == redirect
            callback = f"{back.path}?{back.query}"
            forged = callback.replace(f"state={asked['state'][0]}", "state=forged")
            assert mine.get(forged, headers=extra).status_code == 400, "a state we never issued"
            assert other.get(callback, headers=extra).status_code == 400, "another browser"
            done = mine.get(callback, headers=extra)
            assert done.status_code == 303, done.text
            assert done.headers["location"] == "/client/?settings=tool-servers"
            assert servers.server("cloud").oauth
            servers.save("cloud", {"forget_token": True})

        # A name that was never configured, or an Origin that does not match it, is turned away.
        for base, origin in (("http://evil.example", "https://evil.example"),
                             ("http://voice.example.com", "https://evil.example")):
            stranger = TestClient(app, base_url=base, client=("192.168.100.3", 5000))
            assert stranger.post("/api/tools/cloud/signin", json={},
                                 headers={"origin": origin}).status_code == 403
        print("PASS  a sign-in returns to the page's own address, here and behind an HTTPS proxy")
    finally:
        process.terminate()
        process.wait()


def check_remote_servers(folder: Path):
    """From elsewhere, a change takes a session and https; the password is not asked again."""
    password = "a long test password"
    auth = Auth(folder / "servers")
    auth.set_password("me", password)
    (auth.folder / "network.json").write_text('{"lan": false, "names": ["voice.example.com"]}')
    path = folder / "servers" / "mcp.json"
    path.write_text(json.dumps({"mcpServers": {"clock": {"command": "true"}}}))
    servers = ToolServers(path)
    app = FastAPI()
    add_api(app, Store(folder / "servers" / "chats.db"), Providers(folder / "servers"), servers)
    app.add_middleware(Guard, auth=auth)

    def signed_in(address, base):
        client = TestClient(app, base_url=base, client=(address, 5000), follow_redirects=False)
        reply = client.post("/login", data={"username": "me", "password": password},
                            headers={"origin": base})
        assert reply.status_code == 303, reply.text
        client.headers.update({"origin": base, "cookie": reply.headers["set-cookie"].split(";")[0]})
        return client

    local = signed_in("127.0.0.1", "http://localhost:1")
    lan = signed_in("192.168.1.9", "http://192.168.1.2:1")
    away = signed_in("192.168.1.5", "https://voice.example.com")
    stranger = TestClient(app, base_url="https://voice.example.com", client=("192.168.1.5", 5000))
    entry = {"url": "https://a.example/mcp"}
    evil = {"origin": "https://evil.example"}

    refused = lan.put("/api/tools/a", json=entry)
    assert refused.status_code == 403 and "https" in refused.json()["detail"]
    assert stranger.put("/api/tools/a", json=entry).status_code == 401, "no session"
    assert away.put("/api/tools/a", json=entry, headers=evil).status_code == 403
    assert away.put("/api/tools/a", content=json.dumps(entry)).status_code == 415
    assert "a.example" not in path.read_text()
    saved = away.put("/api/tools/a", json={**entry, "token": "s3cret"})
    assert saved.status_code == 200 and "s3cret" not in saved.text + path.read_text()
    moved = away.put("/api/tools/a", json={"url": "http://a.example/mcp"})
    assert moved.status_code == 200 and "http://a.example/mcp" in path.read_text()
    assert "bearerTokenFile" not in path.read_text(), (
        "a token given for https must not follow to http")
    assert away.put("/api/tools/a", json={"url": "ftp://a.example/mcp"}).status_code == 400
    assert away.put("/api/tools/new", json={"command": "sh"}
                    ).status_code == 400, "the page cannot define a command"
    command = away.put("/api/tools/clock", json={"enabled": False})
    assert command.status_code == 403 and "command" in command.json()["detail"]
    assert away.delete("/api/tools/clock").status_code == 403
    assert away.delete("/api/tools/a", headers=evil).status_code == 403
    assert away.delete("/api/tools/a").status_code == 200

    # On this computer the session is enough, as before.
    assert local.put("/api/tools/a", json=entry).status_code == 200
    assert local.put("/api/tools/clock", json={"enabled": False}).status_code == 200
    assert local.delete("/api/tools/a").status_code == 200
    print("PASS  MCP servers change from elsewhere with a session, only over https")

    # Models and instructions follow the same rule.
    model = {"base_url": "https://m.example/v1", "model": "m", "key": "k3y"}
    changes = [("PUT", "/api/providers/mine", model), ("DELETE", "/api/providers/mine", None),
               ("PUT", "/api/instructions", {"text": "Only haiku."}),
               ("DELETE", "/api/instructions", None)]
    stored = Providers(folder / "servers")
    for method, where, body in changes:
        refused = lan.request(method, where, json=body)
        assert refused.status_code == 403 and "https" in refused.json()["detail"], where
        assert stranger.request(method, where, json=body).status_code == 401, where
        assert away.request(method, where, json=body, headers=evil).status_code == 403, where
    assert "mine" not in stored.all()
    for method, where, body in changes:
        done = away.request(method, where, json=body)
        assert done.status_code == 200 and "k3y" not in done.text, (where, done.text)
    for method, where, body in changes:
        assert local.request(method, where, json=body).status_code == 200, where
    print("PASS  models and instructions change from elsewhere with a session, only over https")


def check_docs(folder: Path):
    """/docs is our own page, behind the sign-in, and needs nothing the policy refuses."""
    auth = Auth(folder / "docs")
    auth.set_password("me", "a long test password")
    app = FastAPI()
    add_docs(app)
    app.add_middleware(Guard, auth=auth)
    client = TestClient(app, base_url="http://localhost:1", client=("127.0.0.1", 5000))
    for path in ("/docs", "/openapi.json"):
        assert client.get(path).status_code == 401, path
    client.post("/login", data={"username": "me", "password": "a long test password"},
                follow_redirects=False)
    page = client.get("/docs")
    assert page.status_code == 200 and "swagger-ui-bundle.js" in page.text
    assert 'class="dark-mode"' in page.text
    assert "://" not in page.text and "<script>" not in page.text, page.text
    assert "script-src" not in page.headers["content-security-policy"]
    assert "unsafe" not in page.headers["content-security-policy"]
    assert client.get("/docs/oauth2-redirect").status_code == 404
    print("PASS  the API documentation is served from here, to signed-in browsers only")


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
    assert not providers.save("mine", {"model": "b"}).local, "an edit keeps the remote mark"
    assert not providers.save("litellm", {"model": "m"}).local, "the proxy preset keeps it"
    keyless = providers.save("keyless", {"base_url": "https://llm.example/v1", "model": "m"})
    assert keyless.offered and not keyless.local, "a key is optional at an unknown address"
    assert providers.save("two", {"base_url": "https://api.openai.com/v1", "model": "m"}
                          ).problem == "No API key saved"
    providers.remove("keyless")
    providers.remove("two")
    assert providers.get("ollama").name == "Ollama"
    providers.save("ollama", {"name": "Ollama (this computer)"})
    assert providers.get("ollama").name == "Ollama", "the earlier name is shortened"
    for url in ("http://192.168.1.20:11434/v1", "http://ollama:11434/v1", "https://a.example/v1"):
        lan = providers.save("lan", {"base_url": url, "model": "m", "key": "k"})
        assert (lan.base_url, lan.key, lan.local) == (url, "k", False), url
    assert not providers.save("lan", {"base_url": "http://a.example/v1"}).key, (
        "a key given for https must not follow to http")
    providers.remove("lan")
    for bad in ({"base_url": "https://u:p@x.com"},
                {"base_url": "file:///etc/passwd"}):
        try:
            providers.save("bad", bad)
            raise AssertionError(bad)
        except ConfigError:
            pass
    os.environ["LLM_BASE_URL"] = "http://192.168.1.20:5/v1"
    assert providers.get("env").base_url == "http://192.168.1.20:5/v1"
    os.environ["LLM_BASE_URL"] = "http://127.0.0.1:5/v1"
    os.environ["LLM_API_KEY"] = "env-key"
    assert providers.default() == "ollama", "no model: not offered to chats"
    os.environ["LLM_MODEL"] = "m"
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
    del os.environ["LLM_BASE_URL"], os.environ["LLM_MODEL"]

    servers = ToolServers(folder / "config" / "mcp.json")
    servers.save("a", {"url": "https://a.example/mcp", "token": "t0ken"})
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
    servers.save("c", {"tools": {"x": "off"}, "enabled": False, "command": "rm"})
    assert servers.entry("c") == {"command": "true", "allow": ["x"], "disabled": True}
    assert "tools" not in servers.list()[0]

    # The retired permission lists are taken out once; the original stays beside the file.
    old = ('{"other": 1, "mcpServers": {"c": {"command": "true", "allow": ["x"], '
           '"confirm": [], "arguments": {"x": {"a": 1}}, "disabled": true}, '
           '"d": {"url": "https://d.example/mcp", "auth": "oauth", "confirm": ["y"]}}}')
    servers.path.write_text(old)
    assert servers.migrate() == ["c", "d"]
    assert json.loads(servers.path.read_text()) == {"other": 1, "mcpServers": {
        "c": {"command": "true", "arguments": {"x": {"a": 1}}, "disabled": True},
        "d": {"url": "https://d.example/mcp", "auth": "oauth"}}}
    backup = servers.path.with_name("mcp.json.before-tool-permissions")
    assert backup.read_text() == old
    assert backup.stat().st_mode & 0o077 == 0 and servers.path.stat().st_mode & 0o077 == 0
    assert servers.migrate() == [] and backup.read_text() == old
    assert ToolServers(folder / "config" / "none.json").migrate() == []
    assert not (folder / "config" / "none.json").exists()
    # A new install starts with the clock; a list the owner emptied stays empty.
    fresh = ToolServers(folder / "fresh" / "mcp.json")
    example = Path(__file__).resolve().parent.parent
    assert fresh.add_default() and not fresh.add_default()
    assert json.loads(fresh.path.read_text()) == json.loads(
        (example / "mcp.example.json").read_text())
    clock = fresh.entry("time")["args"][0]
    assert all(clock in (example / name).read_text() for name in ("Dockerfile", "Dockerfile.amd"))
    fresh.path.write_text('{"mcpServers": {}}')
    assert not fresh.add_default() and fresh.list() == []
    os.environ["MCP_CONFIG"] = "elsewhere.json"
    assert not ToolServers(folder / "none" / "mcp.json").add_default()
    del os.environ["MCP_CONFIG"]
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
    app.add_middleware(Guard, auth=Auth(folder / "api"))
    add_api(app, store, Providers(folder / "api"), ToolServers(folder / "api" / "mcp.json"))
    client = TestClient(app, base_url="http://localhost:1", client=("127.0.0.1", 5000))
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
    client.put("/api/providers/fake", json={"forget_key": True})
    assert client.post("/api/providers/fake/test", json={}).json()["detail"] == (
        "This service needs an API key.")
    client.put("/api/providers/claude2", json={**body, "kind": "anthropic",
                                               "base_url": f"http://127.0.0.1:{port}"})
    assert client.post("/api/providers/claude2/test", json={}).json()["ok"]
    assert client.put("/api/providers/x", json={"base_url": "nope"}).status_code == 400
    # A model that is not set up, or is switched off, is not offered and not called.
    listed = {p["id"]: p for p in client.get("/api/providers").json()["providers"]}
    assert listed["fake"]["offered"] and not listed["openai"]["offered"]
    off = client.put("/api/providers/fake", json={"enabled": False}).json()
    assert not next(p for p in off["providers"] if p["id"] == "fake")["offered"]
    client.put("/api/providers/fake", json={"key": "test-key", "enabled": True})
    # Another model at the same address borrows its key; never one at another address.
    providers = Providers(folder / "api")
    assert providers.save("twin", {**body, "key": "", "key_from": "fake"}).key == "test-key"
    assert not providers.save("thief", {"base_url": "https://x.example", "model": "m",
                                        "key_from": "fake"}).key

    mine = Instructions(folder / "api")
    shown = client.get("/api/instructions").json()
    assert shown["text"] == shown["default"] and not shown["changed"]
    client.put("/api/instructions", json={"text": "Only haiku."})
    assert mine.prompt() == "Only haiku.", "nothing is added to it"
    assert client.put("/api/instructions", json={"text": " "}).status_code == 400
    assert client.put("/api/instructions", json={"text": "x" * 7000}).status_code == 400
    assert client.delete("/api/instructions").json()["text"] == shown["default"]
    # An old file of profiles becomes the one prompt, once, and is kept.
    legacy = folder / "legacy"
    legacy.mkdir()
    old = {"active": "custom-1", "profiles": {"custom-1": {"name": "Mine", "text": "Only haiku."}}}
    (legacy / "instructions.json").write_text(json.dumps(old))
    moved = Instructions(legacy)
    assert moved.prompt().startswith("Only haiku.\n\n") and "never invent" in moved.prompt()
    assert json.loads((legacy / "instructions.json.bak").read_text()) == old
    assert json.loads((legacy / "instructions.json").read_text())["text"] == moved.prompt()
    (legacy / "instructions.json").write_text(json.dumps({"active": "research", "profiles": {}}))
    assert moved.prompt() == shown["default"], "a built-in that was never edited needs nothing"

    forgotten = []

    class Tokens:
        async def forget(self, url):
            forgotten.append(url)

    servers = ToolServers(folder / "oauth.json")
    other = FastAPI()
    add_api(other, store, Providers(folder / "api"), servers, oauth=Tokens())
    second = TestClient(other, base_url="http://localhost:1")
    address = "http://127.0.0.1:1/mcp"
    for name in ("a", "b"):
        second.put(f"/api/tools/{name}", json={"url": address})
    servers.signed_in_with_oauth("a", address)
    second.delete("/api/tools/b")
    assert not forgotten, "removing a server that never signed in keeps the other's tokens"
    second.put("/api/tools/a", json={"token": "pasted"})
    assert forgotten == [address] and not servers.server("a").oauth

    class SignsInHere:
        async def start(self, url, origin, session_id, data):
            return "http://127.0.0.1:1/authorize"

    third = FastAPI()
    add_api(third, store, Providers(folder / "api"), servers, oauth=SignsInHere())
    third = TestClient(third, base_url="http://localhost:1", client=("127.0.0.1", 5000))

    def sign_in(origin):
        return third.post(f"{origin}/api/tools/a/signin", json={}, headers={"origin": origin})

    assert sign_in("http://localhost:1").status_code == 200
    refused = sign_in("http://192.168.1.50:1")
    assert refused.status_code == 400 and "https" in refused.json()["detail"]
    refused = sign_in("https://voice.example.com")
    assert refused.status_code == 400 and "127.0.0.1" in refused.json()["detail"]

    client.put("/api/tools/gone", json={"url": "http://127.0.0.1:1/mcp"})
    assert client.get("/api/tools/gone/status").json()["status"]["state"] == "unreachable"
    finish = client.get("/api/oauth/abc/callback?code=x&state=y")
    assert finish.status_code == 400 and "Start it again" in finish.text or "not available" in (
        finish.text)

    assert client.delete(f"/api/chats/{chat}").status_code == 200
    assert client.get(f"/api/chats/{chat}").status_code == 404
    print("PASS  the API is same-origin only, never returns a key, and tests providers")


def check_auth(folder: Path):
    now = [1000.0]
    auth = Auth(folder / "auth", clock=lambda: now[0])
    for bad in (("", "long enough pw"), ("me", "short")):
        try:
            auth.set_password(*bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    assert not auth.enabled

    ended = []

    async def end():
        ended.append(True)

    app = FastAPI()
    app.add_middleware(Guard, auth=auth, on_sign_out=end)
    reached = []

    @app.api_route("/{path:path}", methods=["GET", "POST", "PATCH", "PUT", "DELETE"])
    async def anything(path: str):
        reached.append(path)
        return {"path": path}

    @app.websocket("/ws")
    async def socket_(websocket: WebSocket):
        await websocket.accept()
        await websocket.send_text("in")
        await websocket.close()

    def browser(address="127.0.0.1", base="http://localhost:1"):
        return TestClient(app, base_url=base, client=(address, 5000), follow_redirects=False)

    def socket_opens(client, **headers):
        try:
            with client.websocket_connect("/ws", headers={"host": "localhost:1", **headers}) as ws:
                return ws.receive_text() == "in"
        except WebSocketDisconnect as refused:
            assert refused.code == 1008
            return False

    # No password: this computer only.
    assert browser().get("/api/chats").status_code == 200 and socket_opens(browser())
    for stranger, headers in (("192.168.1.9", {}), ("127.0.0.1", {"x-forwarded-for": "1.2.3.4"}),
                              ("127.0.0.1", {"forwarded": "for=1.2.3.4"})):
        assert browser(stranger).get("/api/chats", headers=headers).status_code == 403
    assert not socket_opens(browser("192.168.1.9"))
    assert browser(base="http://10.0.0.5:1").get("/client/").status_code == 403

    auth.set_password("me", "correct horse battery")
    saved = (folder / "auth" / "auth.json").read_text()
    assert "correct horse" not in saved
    assert stat.S_IMODE((folder / "auth" / "auth.json").stat().st_mode) == 0o600
    reached.clear()
    stranger = browser()
    for method, path in (("GET", "/api/chats"), ("DELETE", "/api/chats/x"), ("POST", "/start"),
                         ("POST", "/api/offer"), ("PATCH", "/api/offer"), ("GET", "/status"),
                         ("POST", "/sessions/x/api/offer"), ("GET", "/client/main.js"),
                         ("GET", "/files/x"), ("GET", "/docs"), ("GET", "/login/../api/chats")):
        assert stranger.request(method, path).status_code == 401, (method, path)
    assert stranger.get("/client/").headers["location"] == "/login"
    assert not reached and not socket_opens(stranger)
    page = stranger.get("/login")
    assert page.status_code == 200 and 'action="/login"' in page.text
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert stranger.get("/login.css").status_code == 200

    wrong = stranger.post("/login", data={"username": "me", "password": "nope"})
    assert wrong.status_code == 401 and "set-cookie" not in wrong.headers
    good = {"username": "me", "password": "correct horse battery"}
    assert stranger.post("/login", data=good, headers={"origin": "http://evil.example"}
                         ).status_code == 403
    answer = stranger.post("/login", data=good)
    cookie = answer.headers["set-cookie"].lower()
    assert answer.status_code == 303 and "httponly" in cookie and "samesite=lax" in cookie
    assert "secure" not in cookie
    assert stranger.get("/api/chats").status_code == 200
    token = stranger.cookies["voice_session_1"]
    assert token not in (folder / "auth" / "sessions.json").read_text()
    assert socket_opens(stranger, cookie=f"voice_session_1={token}")
    assert not socket_opens(stranger, cookie=f"voice_session_1={token}",
                            origin="http://evil.example")
    assert stranger.get("/api/chats", headers={"origin": "http://evil.example"}
                        ).status_code == 403
    # Signed in or not, an unknown name is refused; a listed one and an address work.
    away = browser("100.64.0.7", "https://box.example.ts.net")
    assert away.get("/login").status_code == 403
    os.environ["VOICE_HOSTS"] = "box.example.ts.net"
    assert away.post("/login", data=good, headers={"origin": "https://box.example.ts.net"}
                     ).headers["set-cookie"].lower().count("secure") == 1
    assert away.get("/api/chats").status_code == 200
    del os.environ["VOICE_HOSTS"]
    assert browser("192.168.1.9", "http://192.168.1.2:1").get("/login").status_code == 200

    # Signing out ends the session on the server and any voice connection.
    assert stranger.post("/logout").headers["location"] == "/login" and ended
    stranger.cookies.set("voice_session_1", token)
    assert stranger.get("/api/chats").status_code == 401

    old = auth.check_password("me", "correct horse battery")
    again = auth.sign_in("x", old)
    now[0] += SESSION_SECONDS + 1
    assert not auth.signed_in(again), "sessions expire"
    again = auth.sign_in("x", old)
    auth.set_password("me", "another long password")
    assert not auth.signed_in(again), "a new password signs everyone out"
    assert not auth.signed_in(auth.sign_in("x", old)), "even one that was mid-way"

    fresh = auth.sign_in("x", auth.check_password("me", "another long password"))
    odd = f'other={{"a":1}}; a b=1; voice_session_1={fresh}'
    assert browser().get("/api/chats", headers={"cookie": odd}).status_code == 200
    for host in ("[", "localhost:abc", "localhost:99999"):
        assert browser().get("/api/chats", headers={"host": host}).status_code == 403, host

    guesser = browser("192.168.1.50", "http://192.168.1.2:1")
    for _ in range(ATTEMPTS):
        assert guesser.post("/login", data={"username": "me", "password": "x"}).status_code == 401
    good["password"] = "another long password"
    assert guesser.post("/login", data=good).status_code == 429
    assert browser().post("/login", data=good).status_code == 303
    now[0] += 3600
    assert guesser.post("/login", data=good).status_code == 303
    assert guesser.post("/login", content="x" * 5000).status_code == 413

    for n in range(60):
        auth.failed(f"10.0.0.{n}")
    assert auth.wait_seconds("10.0.1.1") and not auth.wait_seconds("127.0.0.1")

    (folder / "auth" / "auth.json").write_text("{damaged")
    assert auth.enabled and browser().get("/api/chats").status_code == 401
    auth.remove()
    assert not auth.enabled
    print("PASS  a password gates every page, API and socket; sessions end and guessing is slowed")


def check_password_upgrade(folder: Path):
    """An earlier release's scrypt hash still works and becomes Argon2id, losing nothing."""
    home = folder / "upgrade"
    home.mkdir()
    password, salt = "correct horse battery", bytes(range(16))
    file, backup = home / "auth.json", home / "auth.json.scrypt"
    # Written out, not imported: this is the format already on people's disks.
    earlier = json.dumps({"username": "me", "salt": salt.hex(), "hash": hashlib.scrypt(
        password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64 * 1024 * 1024).hex()})
    write_private(file, earlier)
    auth = Auth(home)
    session, stamp = auth.sign_in("x", salt.hex()), auth.stamp()

    assert not auth.check_password("me", "wrong") and not auth.check_password("you", password)
    assert file.read_text() == earlier and not backup.exists(), "only the right sign-in rewrites"
    assert auth.check_password("me", password) == salt.hex()
    upgraded = json.loads(file.read_text())
    assert upgraded["password_hash"].startswith("$argon2id$") and "hash" not in upgraded
    assert auth.stamp() == stamp and auth.signed_in(session), "nobody is signed out"
    assert backup.read_text() == earlier
    assert all(stat.S_IMODE(f.stat().st_mode) == 0o600 for f in (file, backup))
    written = file.read_text()
    assert auth.check_password("me", password) and file.read_text() == written
    assert not auth.check_password("me", "wrong")

    weak = PasswordHasher(time_cost=1, memory_cost=1024).hash(password)
    write_private(file, json.dumps(upgraded | {"password_hash": weak}))
    assert auth.check_password("me", password) and weak not in file.read_text()
    assert auth.signed_in(session) and backup.read_text() == earlier

    write_private(file, earlier)  # the way back: restore the copy
    assert auth.signed_in(session) and auth.check_password("me", password)
    auth.set_password("me", "another long password")
    assert not backup.exists() and auth.stamp() != stamp and not auth.signed_in(session)

    write_private(file, json.dumps(upgraded | {"password_hash": "$argon2id$damaged"}))
    assert not auth.check_password("me", password) and auth.enabled
    print("PASS  a scrypt password still works, becomes Argon2id and keeps sessions")


# What we override or read inside Pipecat where it has no supported way in. A new
# release that renames any of it must fail here, not at the next conversation.
PIPECAT_INTERNALS = {
    "services/mcp_service.py": (
        "async def _open_session(self, *, as_owner: bool)",
        "async def _list_tools_helper(self, session, attach_handlers: bool = False)",
        "async def _call_tool(self, function_name, arguments, result_callback)",
        "async def _run_tool(self, function_name, arguments)",
        "def _results_text(self, function_name, results)",
        "self._open_session(as_owner=False)", "self._list_tools_helper(session",
        "self._call_tool(params.function_name", "self._server_params = server_params"),
    "services/openai/base_llm.py": (
        "async def _process_context(self, context: LLMContext)",
        "await self._process_context("),
    "processors/frame_processor.py": (
        "def _classify_error(self, exception: Exception)",),
    "services/stt_service.py": (
        "self._speech_buffer = SpeechSegmentBuffer()", "self._segment_count += 1",
        "self._transcribing_segment = segment",
        "async def _push_segment_frames(self, audio: bytes)",
        "await self._push_segment_frames(audio)"),
    "services/whisper/stt.py": ("def _load(self)", "self._load()", "self._model: WhisperModel | None = None"),
    "services/kokoro/tts.py": ("self._kokoro.create_stream(",),
}


def check_pipecat_internals():
    root = Path(importlib.util.find_spec("pipecat").origin).parent
    gone = [f"{name}: {code}" for name, needed in PIPECAT_INTERNALS.items()
            for code in needed if code not in (root / name).read_text()]
    assert not gone, "Pipecat changed what we build on:\n" + "\n".join(gone)
    print("PASS  the Pipecat internals the app depends on are still there")


def wait_closed(connection):
    for _ in range(100):
        if connection.pc.connectionState == "closed":
            return
        time.sleep(0.1)
    raise AssertionError(f"the connection was left {connection.pc.connectionState}")


def check_never_connected():
    """An offer without a usable address: aiortc stays "new", which Pipecat never ends."""
    from aiortc import RTCPeerConnection

    async def offer_sdp():
        peer = RTCPeerConnection()
        peer.createDataChannel("rtvi")
        await peer.setLocalDescription(await peer.createOffer())
        lines = peer.localDescription.sdp.splitlines(keepends=True)
        await peer.close()
        return "".join(line for line in lines
                       if not line.startswith(("a=candidate", "a=end-of-candidates")))

    sessions, states = [], []
    ended = threading.Event()

    async def run_session(args):
        sessions.append(args.webrtc_connection)
        try:
            while True:  # never ends by itself, and does not notice the connection
                states.append(args.webrtc_connection.pc.connectionState)
                await asyncio.sleep(0.05)
        finally:
            ended.set()

    limits = serve.CONNECT_SECONDS, serve.WIND_UP_SECONDS
    serve.CONNECT_SECONDS, serve.WIND_UP_SECONDS = 1, 0.2
    try:
        with TestClient(create_app(run_session)) as client:
            session = client.post("/start", json={}).json()["sessionId"]
            offer = {"sdp": asyncio.run(offer_sdp()), "type": "offer"}
            url = f"/sessions/{session}/api/offer"
            assert client.post(url, json=offer).status_code == 200
            assert ended.wait(10), "the session went on without a connection"
            wait_closed(sessions[0])
            assert set(states) <= {"new", "closed"} and states[0] == "new", set(states)
            assert client.post(url, json=offer).status_code == 404
    finally:
        serve.CONNECT_SECONDS, serve.WIND_UP_SECONDS = limits
    print("PASS  a voice connection that is never made is closed, and its session ended")


def check_server():
    """The voice routes: a real WebRTC offer reaches a session with what /start was given."""
    from aiortc import RTCPeerConnection

    async def offer_sdp():
        peer = RTCPeerConnection()
        peer.createDataChannel("rtvi")
        peer.addTransceiver("audio", direction="sendrecv")
        await peer.setLocalDescription(await peer.createOffer())
        sdp = peer.localDescription.sdp
        await peer.close()
        return sdp

    sessions = []
    closed = threading.Event()

    async def run_session(args):
        sessions.append(args)  # and end at once, leaving the connection open
        closed.set()

    assert ice_servers("") == []
    assert ice_servers("stun:a:3478, stun:b") == [{"urls": "stun:a:3478"}, {"urls": "stun:b"}]
    turn = {"urls": "turn:t:3478", "username": "u", "credential": "p"}
    assert ice_servers(json.dumps([turn])) == ice_servers(json.dumps(turn)) == [turn]
    for bad in ('[{"username": "u"}]', '{"urls": "turn:t", "password": "p"}', "[1]", "{"):
        try:
            ice_servers(bad)
        except ValueError:
            continue
        raise AssertionError(f"accepted {bad}")

    with TestClient(create_app(run_session, "stun:127.0.0.1:9")) as client:
        assert client.get("/", follow_redirects=False).headers["location"] == "/client/"
        schema = client.get("/openapi.json").json()
        assert "/start" in schema["paths"]
        release = (HERE.parent / "VERSION").read_text().strip()
        assert schema["info"] == {"title": "Voice assistant", "version": release}
        for path in ("/ws", "/files/x", "/status", "/api/offer", "/docs"):
            assert client.post(path, json={}).status_code == 404, path
        started = client.post("/start", json={"transport": "webrtc", "body": {"voice": "v"}}).json()
        assert started["iceConfig"] == {"iceServers": [{"urls": "stun:127.0.0.1:9"}]}
        url = f"/sessions/{started['sessionId']}/api/offer"
        offer = {"sdp": asyncio.run(offer_sdp()), "type": "offer", "pc_id": None,
                 "restart_pc": False}
        assert client.post("/sessions/unknown/api/offer", json=offer).status_code == 404
        assert client.post(url, json={"type": "offer"}).status_code == 422
        answer = client.post(url, json=offer).json()
        assert answer["type"] == "answer" and answer["pc_id"], answer
        assert closed.wait(10), "the session never ran"
        assert sessions[0].body == {"voice": "v"} and sessions[0].session_id == started["sessionId"]
        assert client.patch(url, json={"pc_id": "gone", "candidates": []}).status_code == 404
        for _ in range(100):  # a finished session is forgotten
            if client.post(url, json=offer).status_code == 404:
                break
            time.sleep(0.1)
        else:
            raise AssertionError("the finished session still takes offers")
        wait_closed(sessions[0].webrtc_connection)
    print("PASS  the server's own routes connect a session; the runner's others are gone")


def check_listening(folder: Path):
    """This computer by default; VOICE_HOST or --host open it to other devices."""
    def chosen(*extra, env=""):
        os.environ["VOICE_HOST"] = env
        arguments = ["bot.py", "--port", str(free_port()), *extra]
        host = choose_listening(arguments)["host"]
        assert arguments[-2:] == ["--host", host]
        return host

    try:
        assert chosen() == "127.0.0.1"
        assert chosen(env="0.0.0.0") == "0.0.0.0"
        assert chosen(env="127.0.0.1") == "127.0.0.1"
        assert chosen("--host", "127.0.0.2", env="127.0.0.1") == "127.0.0.2"
    finally:
        os.environ.pop("VOICE_HOST", None)
    with socket.socket() as taken:  # another program holds the port on one address
        taken.bind(("127.0.0.2", 0))
        taken.listen()
        os.environ["VOICE_HOST"] = "0.0.0.0"
        arguments = ["bot.py", "--port", str(taken.getsockname()[1])]
        assert choose_listening(arguments)["host"] == "127.0.0.1"
        os.environ.pop("VOICE_HOST")
    print("PASS  it listens on this computer unless told otherwise")


def check_access(folder: Path):
    auth = Auth(folder / "access")
    app = FastAPI()
    app.add_middleware(Guard, auth=auth)
    add_access(app, auth, 1)

    def browser(address="127.0.0.1", base="http://localhost:1"):
        return TestClient(app, base_url=base, client=(address, 5000), follow_redirects=False)

    local = browser()
    read = local.get("/api/access").json()
    assert read["editable"] and not read["enabled"]
    # Listening everywhere, yet with no password only this computer is let in.
    for stranger in (browser("192.168.1.9", "http://192.168.1.2:1"), browser("192.168.1.9")):
        assert stranger.get("/api/access").status_code == 403
        assert stranger.put("/api/access/password", json={
            "username": "them", "password": "x" * 12}).status_code == 403
    assert not auth.enabled
    assert local.put("/api/access/password", content="{}").status_code == 415
    assert local.put("/api/access/password", json={"username": "me", "password": "short"}
                     ).status_code == 400
    assert local.put("/api/access/password", json={"username": "me", "password": "x" * 12},
                     headers={"origin": "http://evil.example"}).status_code == 403
    made = local.put("/api/access/password", json={"username": "me", "password": "x" * 12})
    assert made.status_code == 200 and made.json()["enabled"] and "x" * 12 not in made.text
    assert "httponly" in made.headers["set-cookie"].lower()
    assert local.get("/api/access").status_code == 200, "stays signed in"
    assert browser().get("/api/access").status_code == 401, "others have to sign in"

    # Every further change needs a session, and nothing more on this computer.
    current = "x" * 12
    signed_out = browser()
    assert signed_out.request("DELETE", "/api/access/password", json={}).status_code == 401
    assert signed_out.put("/api/access/password", json={
        "username": "them", "password": "z" * 12}).status_code == 401
    assert local.delete("/api/access/password").status_code == 415
    assert auth.enabled and auth.check_password("me", current)
    # A proxy name saved by an earlier release is still accepted.
    (auth.folder / "network.json").write_text('{"lan": false, "names": ["voice.example.com"]}')
    away = browser("127.0.0.1", "https://voice.example.com")
    visitor = {"x-forwarded-for": "203.0.113.5", "origin": "https://voice.example.com"}
    signed = away.post("/login", data={"username": "me", "password": current}, headers=visitor)
    assert signed.status_code == 303 and "secure" in signed.headers["set-cookie"].lower()
    read = away.get("/api/access").json()
    assert read["editable"] and not read["local"]
    assert away.request("DELETE", "/api/access/password", json={},
                        headers=visitor).status_code == 403, "only on this computer"
    lan = browser("192.168.1.9", "http://192.168.1.2:1")
    assert "Not encrypted" in lan.get("/login").text
    lan.post("/login", data={"username": "me", "password": current})
    assert not lan.get("/api/access").json()["editable"]
    change = {"username": "me", "password": "y" * 12}
    assert lan.put("/api/access/password", json=change).status_code == 403, "plain http"
    # An https Origin over an http connection is a proxy that is not trusted.
    claimed = lan.put("/api/access/password", json=change,
                      headers={"origin": "https://192.168.1.2:1"})
    assert claimed.status_code == 403 and auth.check_password("me", current)

    # Over https the sign-in can be changed from elsewhere, by a signed-in browser.
    evil = {**visitor, "origin": "https://evil.example"}
    assert away.put("/api/access/password", json=change, headers=evil).status_code == 403
    assert auth.check_password("me", current)
    changed = away.put("/api/access/password", json=change, headers=visitor)
    assert changed.status_code == 200 and "secure" in changed.headers["set-cookie"].lower()
    assert "y" * 12 not in changed.text and auth.check_password("me", "y" * 12)
    assert local.get("/api/access").status_code == 401, "everyone else is signed out"
    away.cookies.clear()
    away.headers["cookie"] = changed.headers["set-cookie"].split(";")[0]
    assert away.get("/api/access").status_code == 200, "this browser stays signed in"
    auth.set_password("me", current)
    local.post("/login", data={"username": "me", "password": current})

    odd = local.put("/api/access/password", content=(
        '{"username": "\\ud800", "password": "xxxxxxxxxxxx"}'),
        headers={"content-type": "application/json"})
    assert odd.status_code == 400 and auth.check_password("me", current)

    removed = local.request("DELETE", "/api/access/password", json={})
    assert removed.status_code == 200 and not auth.enabled
    assert auth.names() == []
    assert lan.get("/api/access").status_code == 403

    print("PASS  without a sign-in only this computer gets in; the sign-in changes also over https")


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
    fake_llm.Handler.seen.clear()
    assert await warm_llm(llm_service(one), one) == ""
    warm = fake_llm.Handler.seen[-1]
    assert (warm["max_tokens"], warm["reasoning_effort"]) == (1, "none"), warm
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
    print("PASS  a blocked session sends the model nothing, however it is asked")


if __name__ == "__main__":
    port = free_port()
    server = fake_llm.serve(port)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        check_docs(folder)
        check_store(folder)
        check_settings(folder)
        check_pipecat_internals()
        check_server()
        check_never_connected()
        check_auth(folder)
        check_remote_servers(Path(folder))
        check_password_upgrade(folder)
        check_listening(folder)
        check_access(folder)
        check_sign_in_address(folder)
        check_api(folder, port)
        asyncio.run(asyncio.wait_for(check_models(folder, port), 120))
        asyncio.run(asyncio.wait_for(check_interrupted(folder, port), 60))
        asyncio.run(asyncio.wait_for(check_typing(folder, port), 60))
    server.shutdown()
    print("App integration checks passed")
