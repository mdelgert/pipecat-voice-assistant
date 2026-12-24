"""When the microphone may stay on. No Pipecat or CUDA imports, so it is testable."""

import json
import os
import subprocess
import time
from pathlib import Path

DEFAULT_IDLE_SECONDS = 180


def idle_seconds(value: str | None) -> int:
    """The idle timeout from VOICE_IDLE_SECONDS. It can be changed, never turned off."""
    try:
        seconds = int(value)
    except (TypeError, ValueError):
        return DEFAULT_IDLE_SECONDS
    return min(max(seconds, 5), 3600) if seconds > 0 else DEFAULT_IDLE_SECONDS


class MicSession:
    """One browser session's microphone. It starts off; only the client turns it on."""

    def __init__(self, idle: int = DEFAULT_IDLE_SECONDS, clock=time.monotonic):
        self.idle = idle
        self.on = False
        self._clock = clock
        self._last = clock()  # last speech while on, or when it went off
        self._expired_off = False

    def start(self) -> None:
        self.on, self._last, self._expired_off = True, self._clock(), False

    def stop(self) -> None:
        if self.on:
            self.on, self._last = False, self._clock()

    def touch(self) -> None:
        """Someone, or the assistant, is speaking."""
        if self.on:
            self._last = self._clock()

    def idle_expired(self) -> bool:
        """The mic has been on with nothing said for the whole timeout."""
        return self.on and self._clock() - self._last >= self.idle

    def confirmed(self) -> None:
        """A confirmation given with the mic off lasts one timeout, like one just muted."""
        if not self.on:
            self._last, self._expired_off = self._clock(), False

    def left_off(self) -> bool:
        """True once, when the mic has then stayed off for the whole timeout."""
        if self.on or self._expired_off or self._clock() - self._last < self.idle:
            return False
        self._expired_off = True
        return True


def screen_locked() -> bool | None:
    """Whether Hyprland holds a session lock; None if that can't be told.

    The same test as Omarchy's omarchy-hyprland-session-locked.
    """
    env = dict(os.environ)
    runtime = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "hypr"
    if "HYPRLAND_INSTANCE_SIGNATURE" not in env and runtime.is_dir():
        instances = sorted(runtime.iterdir(), key=lambda p: p.stat().st_mtime)
        if instances:
            env["HYPRLAND_INSTANCE_SIGNATURE"] = instances[-1].name
    try:
        result = subprocess.run(
            ["hyprctl", "-j", "monitors"], capture_output=True, text=True, env=env, timeout=5
        )
        blockers = [m.get("solitaryBlockedBy") or [] for m in json.loads(result.stdout)]
    except (OSError, ValueError, TypeError, AttributeError, subprocess.TimeoutExpired):
        return None
    if any("LOCK" in b for b in blockers):
        return True
    # Hyprland stops at a missing workspace before it looks for a lock.
    return False if any("WORKSPACE" not in b for b in blockers) else None
