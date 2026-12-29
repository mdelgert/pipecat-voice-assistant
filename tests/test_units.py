"""Checks that need no model, GPU or browser: python3 tests/test_units.py"""

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))

from elicitation import Questions, Unsupported, content, fields, link_host  # noqa: E402
from mcp_config import clip, load, trim_history, unencrypted  # noqa: E402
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


def forms() -> None:
    def refused(work, *args):
        try:
            work(*args)
        except Unsupported:
            return True
        return False

    drawn = fields({"type": "object", "required": ["a"], "properties": {
        "a": {"type": "string", "format": "email", "default": "a@b.example"},
        "b": {"type": "integer", "minimum": 1, "default": 0},
        "c": {"type": "string", "oneOf": [{"const": "x", "title": "Ex"}]},
        "d": {"type": "array", "items": {"type": "string", "enum": ["y", "z"]}, "minItems": 1}}})
    assert [f["type"] for f in drawn] == ["text", "integer", "choice", "choices"]
    assert drawn[0]["default"] == "a@b.example" and "default" not in drawn[1]  # out of range
    assert content(drawn, {"a": "q", "b": 2.0, "d": ["z"]}) == {"a": "q", "b": 2, "d": ["z"]}
    for wrong in ({}, {"a": 1}, {"a": "q", "b": 1.5}, {"a": "q", "c": "Ex"},
                  {"a": "q", "d": []}, {"a": "q", "d": ["y", "w"]}, {"a": "q", "e": 1}, []):
        assert content(drawn, wrong) is None, wrong
    for schema in ([], {"type": "string"}, {"properties": {"a": {"type": "object"}}},
                   {"properties": {"a": {"type": "array", "items": {"type": "string"}}}},
                   {"properties": {"a": {"enum": [1]}, }}, {"required": ["a"]},
                   {"properties": {str(n): {"type": "string"} for n in range(21)}}):
        assert refused(fields, schema), schema
    assert link_host("https://a.example:8443/x?y=1") == "a.example:8443"
    assert link_host("http://192.168.1.5/x") == "192.168.1.5"
    for url in ("javascript:alert(1)", "data:text/html,x", "file:///x", "https://", "//a.example",
                "https://a.example@b.example/", "https://a.example/ x", "https://a.example\\@b",
                "https://a.example/" + "x" * 3000):
        assert refused(link_host, url), url
    print("PASS  only the protocol's flat forms and plain web links are shown")


async def questions() -> None:
    sent, armed = [], [True]

    async def notify(payload):
        sent.append(payload)

    ask = Questions(notify, lambda: armed[0], timeout=0.2)
    empty = {"type": "object", "properties": {}}
    assert await ask.form("s", "Sure?", empty) == ("cancel", None)
    assert [p["type"] for p in sent] == ["question", "question-closed"]
    armed[0] = False
    assert await ask.link("s", "Go?", "https://a.example") == "cancel" and len(sent) == 2
    armed[0] = True
    first, second = (asyncio.create_task(ask.form("s", "Sure?", empty)) for _ in range(2))
    await asyncio.sleep(0.05)
    assert len(sent) == 3 and ask.waited("s") > 0  # one at a time
    ask.answer("question-999", "accept")  # an old or invented id answers nothing
    ask.answer(sent[-1]["id"], True)  # nor does anything but the three actions
    ask.deny_all()
    assert await first == await second == ("cancel", None) and len(sent) == 4
    pending = asyncio.create_task(ask.form("s", "Sure?", empty))
    await asyncio.sleep(0.05)
    ask.answer(sent[-1]["id"], "accept", {})
    assert await pending == ("accept", {})
    ask.close()
    assert await ask.form("s", "Sure?", empty) == ("cancel", None) and len(sent) == 6
    print("PASS  one question at a time; silence, lock, close and unknown answers cancel")


forms()
asyncio.run(questions())
print("unit checks passed")
