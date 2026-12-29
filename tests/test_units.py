"""Checks that need no model, GPU or browser: python3 tests/test_units.py"""

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))

from mcp_config import Confirmations, clip, load, trim_history, unencrypted  # noqa: E402
from mic import MicSession, idle_seconds, screen_locked  # noqa: E402

# ---------- the microphone ----------
now = [0.0]
session = MicSession(10, clock=lambda: now[0])
assert not session.on and not session.idle_expired()  # off until Start talking
session.start()
now[0] = 9
assert not session.idle_expired()
session.touch()
now[0] = 18.9
assert not session.idle_expired()
now[0] = 19
assert session.idle_expired()
session.stop()
assert not session.idle_expired()
session.touch()  # speech heard while off doesn't count
assert not session.on

assert idle_seconds(None) == idle_seconds("x") == idle_seconds("0") == idle_seconds("-1") == 180
assert idle_seconds("2") == 5 and idle_seconds("999999") == 3600 and idle_seconds("60") == 60

with tempfile.TemporaryDirectory() as temporary:
    fake = Path(temporary, "hyprctl")
    original = os.environ["PATH"]
    os.environ["PATH"] = f"{temporary}:{original}"
    for blockers, locked in [(["LOCK"], True), (["WINDOWED"], False), (["WORKSPACE"], None)]:
        fake.write_text(f"#!/bin/sh\necho '{json.dumps([{'solitaryBlockedBy': blockers}])}'\n")
        fake.chmod(0o755)
        assert screen_locked() is locked, blockers
    fake.write_text("#!/bin/sh\nexit 1\n")
    assert screen_locked() is None
    os.environ["PATH"] = original


# ---------- MCP settings ----------
def settings(folder: Path, servers) -> tuple:
    path = folder / "mcp.json"
    path.write_text(servers if isinstance(servers, str) else json.dumps({"mcpServers": servers}))
    return load(path)


with tempfile.TemporaryDirectory() as temporary:
    folder = Path(temporary)
    assert load(folder / "absent.json") == ([], [])
    assert settings(folder, "{")[1]
    ok = {"url": "http://127.0.0.1:1/mcp"}
    servers, problems = settings(folder, {"ok": ok, "off": {**ok, "disabled": True}})
    assert [s.name for s in servers] == ["ok"] and not problems
    # Any http(s) address: this computer, the network, a Docker name or the internet.
    for url in ("http://192.168.1.20:3001/mcp", "http://everything:3001/mcp",
                "http://[fd00::1]:3001/mcp", "https://example.com/mcp"):
        servers, problems = settings(folder, {"a": {"url": url}})
        assert servers[0].url == url and not problems, url
    assert [unencrypted(u) for u in ("http://nas:1/mcp", "http://localhost:1/mcp",
                                     "http://[::1]:1/mcp", "https://nas/mcp")] == [
        True, False, False, False]
    # What earlier versions wrote neither limits nor breaks a server.
    old = {"a": {**ok, "allow": ["x"], "confirm": []}, "b": {**ok, "allow": "junk"}}
    assert [s.name for s in settings(folder, old)[0]] == ["a", "b"]
    for bad in (
        {"url": "file:///etc/passwd"},
        {},
        {**ok, "command": "x"},
        {**ok, "parameters": ["a"]},
        {**ok, "arguments": {"a": 1}},
        {**ok, "headers": {"authorization": "${NOT_SET_ANYWHERE}"}},
    ):
        servers, problems = settings(folder, {"bad": bad, "ok": ok})
        assert [s.name for s in servers] == ["ok"] and len(problems) == 1, bad
    os.environ["VOICE_TEST_TOKEN"] = "abc"
    servers, _ = settings(folder, {"s": {**ok, "bearerTokenFile": str(folder / "token"),
                                         "headers": {"x": "${VOICE_TEST_TOKEN}"}}})  # fmt: skip
    try:
        servers[0].request_headers()
        raise AssertionError("connected without a token")
    except Exception as error:
        assert "not signed in" in str(error)
    (folder / "token").write_text("t\n")
    assert servers[0].request_headers() == {"x": "abc", "authorization": "Bearer t"}
    assert load(Path(__file__).resolve().parent.parent / "mcp.example.json")[1] == []

assert clip('{"a": null, "b": "", "c": false, "d": [{"e": []}]}') == '{"c":false,"d":[{}]}'
assert clip("plain") == "plain" and clip("x" * 9000).endswith("[cut off]")

turns = [{"role": r} for r in "user assistant tool assistant user assistant user".split()]
assert trim_history(turns, 3) == turns and trim_history(turns, 2) == turns[4:]


async def confirmations() -> None:
    sent, armed = [], [True]

    async def notify(payload):
        sent.append(payload)

    ask = Confirmations(notify, lambda: armed[0], timeout=0.2)

    async def question():
        task = asyncio.create_task(ask.ask("s", "t", {"a": 1}))
        await asyncio.sleep(0.01)
        return task, sent[-1]["id"]

    for value, expected in ((True, True), (False, False), ("true", False), (1, False)):
        task, key = await question()
        ask.answer(key, value)
        assert await task is expected, value
    task, key = await question()
    ask.answer("confirm-999", True)  # an old or invented id approves nothing
    ask.answer(None, True)
    assert await task is False  # timed out
    first, key = await question()
    second = asyncio.create_task(ask.ask("s", "u", {}))  # queued behind the first
    ask.deny_all()
    assert await first is False and await second is False
    task, key = await question()
    armed[0] = False  # the microphone went off before the click arrived
    ask.answer(key, True)
    assert await task is False
    before = len(sent)
    assert await ask.ask("s", "t", {}) is False and len(sent) == before
    armed[0] = True
    assert await ask.ask("s", "t", {"a": "x" * 9000}) is False and len(sent) == before


asyncio.run(confirmations())
print("unit checks passed")
