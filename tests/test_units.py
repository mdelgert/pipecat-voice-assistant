"""Checks that need no T3 or browser: server/.venv/bin/python tests/test_units.py"""

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))

import t3_client  # noqa: E402
from mic import MicSession, idle_seconds, screen_locked  # noqa: E402
from selection import parent_of_subagent, reconcile  # noqa: E402
from speakable import Speakable  # noqa: E402
from t3_client import T3Client, T3Error, T3Unsent  # noqa: E402

PROJECTS = [{"id": "p", "title": "App"}]


def thread(id, title, at=None, **extra):
    return {"id": id, "projectId": "p", "title": title, "opens": at and {"openedAt": at}, **extra}


def window(title):
    return {"title": title}


def pick(threads, *titles):
    guess = reconcile(threads, PROJECTS, [window(t) for t in titles])
    return guess["threadId"] if guess["confirmed"] else None


a, b, twin = thread("a", "One", 1), thread("b", "Two", 2), thread("c", "Two", 1)
assert pick([a, b], "App / Two") == "b"
assert pick([a, b], "App / One") == "a"  # another window, or a visit not sent
assert pick([a, b, twin], "App / Two") == "b"  # one window: the last opened twin
assert pick([a, b, twin], "App / Two", "App / One") is None
assert pick([a, b], "T3 Code") is None  # draft or settings page
assert pick([a, b]) is None
assert pick([a, thread("b", "Two", 2, archivedAt="x")], "App / Two") is None
assert pick([a, thread("b", "Two", 2, deletedAt="x")], "App / One") == "a"

kid = thread("k", "Kid", lineage={"parentThreadId": "a", "relationshipToParent": "subagent"})
fork = thread("f", "Fork", lineage={"parentThreadId": "a", "relationshipToParent": "fork"})
assert parent_of_subagent("k", [a, kid]) == "a"
assert parent_of_subagent("f", [a, fork]) == "f"

speak = Speakable()
assert speak("Here is **the** fix.\n\n") == ["Here is the fix."]
assert speak("```python\nx = 1\n\n") == ["I put some code in the T3 thread."]
assert speak("y = 2\n\n") == []  # still inside the block
assert speak("```\n\nThat is all.\n\n") == ["That is all."]
assert speak("~~~\nz\n~~~\nDone.") == ["I put some code in the T3 thread.", "Done."]

async def stale_speech() -> None:
    """Speech begun before the attachment changed is sent nowhere."""
    client = T3Client()
    before = client.target
    client.release()
    try:
        async for _ in client.reply("hello", before):
            pass
    except T3Unsent:
        return
    raise AssertionError("stale speech was not refused")


asyncio.run(stale_speech())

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
assert not session.idle_expired() and not session.left_off()
now[0] = 29
assert session.left_off() and not session.left_off()  # once
session.touch()  # speech heard while off doesn't count
assert not session.on
now[0] = 100
session.confirmed()  # a confirmation given while off also expires
assert not session.left_off()
now[0] = 110
assert session.left_off()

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

    # ---------- consent and tools ----------
    folder = Path(temporary, "scratch", "voice")
    folder.mkdir(parents=True)
    t3_client.THREAD_FILE = Path(temporary, "t3-thread.json")
    t3_client.THREAD_FILE.write_text(json.dumps({"threadId": "t", "folder": str(folder)}))
    client = T3Client()
    client.consented, client.mode = True, "developer"
    client.revoke_consent()
    client.lock_down()
    assert not client.consented and client.mode == "unknown"
    assert "Bash" in (folder / ".claude" / "settings.json").read_text()

    async def refused() -> None:
        for attempt in (client.attach("other"), client.follow_t3()):
            try:
                await attempt
            except T3Error:
                continue
            raise AssertionError("attached without a confirmation")

    asyncio.run(refused())

print("unit checks passed")
