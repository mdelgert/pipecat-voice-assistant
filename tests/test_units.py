"""Checks that need no T3 or browser: server/.venv/bin/python tests/test_units.py"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))

from selection import parent_of_subagent, reconcile  # noqa: E402
from speakable import Speakable  # noqa: E402
from t3_client import T3Client, T3Unsent  # noqa: E402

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
print("unit checks passed")
