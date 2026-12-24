"""Guess which T3 thread the user is looking at, for "Follow T3".

T3 has no "selected thread" to read. Two signals come close: each thread's
`opens.openedAt` (stamped when a focused window opens it) and, on Hyprland, the
T3 window's title, "Project / Thread". tests/selection_probe.py logs both.
"""

import json
import os
import subprocess
from pathlib import Path

T3_CLASS = "com.t3tools.T3Code"


def live(threads: list[dict]) -> list[dict]:
    return [t for t in threads if not t.get("archivedAt") and not t.get("deletedAt")]


def label(thread: dict, projects: list[dict]) -> str:
    project = next((p.get("title") for p in projects if p["id"] == thread.get("projectId")), None)
    return " / ".join(part for part in (project, thread.get("title")) if part)


def opened_at(thread: dict):
    return (thread.get("opens") or {}).get("openedAt")


def t3_windows() -> list[dict]:
    """T3 desktop windows, most recently focused first."""
    env = dict(os.environ)
    runtime = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "hypr"
    if "HYPRLAND_INSTANCE_SIGNATURE" not in env and runtime.is_dir():
        instances = sorted(runtime.iterdir(), key=lambda p: p.stat().st_mtime)
        if instances:
            env["HYPRLAND_INSTANCE_SIGNATURE"] = instances[-1].name
    try:
        out = subprocess.run(
            ["hyprctl", "clients", "-j"], capture_output=True, text=True, env=env, timeout=5
        ).stdout
        windows = [w for w in json.loads(out) if w.get("class") == T3_CLASS]
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    return sorted(windows, key=lambda w: w.get("focusHistoryID", 1 << 30))


def reconcile(threads: list[dict], projects: list[dict], windows: list[dict]) -> dict:
    """{"threadId": id or None, "confirmed": bool, "why": str}"""

    def result(thread, why):
        return {"threadId": thread and thread["id"], "confirmed": thread is not None, "why": why}

    candidates = live(threads)
    newest = max((t for t in candidates if opened_at(t)), key=opened_at, default=None)
    if not windows:
        return result(None, "no T3 window")
    matches = [t for t in candidates if label(t, projects) == windows[0].get("title")]
    if newest in matches and (len(matches) == 1 or len(windows) == 1):
        return result(newest, "last opened thread matches the window title")
    if len(matches) == 1:
        return result(matches[0], "window title matches one thread, not the last opened")
    if matches:
        return result(None, "several threads have the window's title")
    return result(None, "the window title matches no thread")


def parent_of_subagent(thread_id: str, threads: list[dict]) -> str:
    """A subagent's own thread is never followed; its parent is."""
    by_id = {t["id"]: t for t in threads}
    for _ in range(10):
        lineage = (by_id.get(thread_id) or {}).get("lineage") or {}
        if lineage.get("relationshipToParent") != "subagent" or not lineage.get("parentThreadId"):
            break
        thread_id = lineage["parentThreadId"]
    return thread_id
