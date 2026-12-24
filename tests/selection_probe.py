"""Log what T3 and Hyprland report while you click around in T3.

    server/.venv/bin/python tests/selection_probe.py [seconds]

Read-only: it uses a token with orchestration:read alone, sends nothing to any
thread, and revokes the token when it ends (Ctrl-C, or after `seconds`, default
900). The log, logs/selection-probe.log, holds thread titles and stays here.
"""

import asyncio
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "server"))

import selection  # noqa: E402
import t3_client  # noqa: E402

t3_client.SESSIONS_FILE = ROOT / "logs" / "probe-sessions"
LOG = ROOT / "logs" / "selection-probe.log"


def write(text: str) -> None:
    line = f"{time.strftime('%H:%M:%S')}.{int(time.time() * 1000) % 1000:03d} {text}"
    print(line, flush=True)
    with LOG.open("a") as file:
        file.write(line + "\n")


async def main(seconds: float) -> None:
    client = t3_client.T3Client()
    client.scopes = ("orchestration:read",)
    LOG.parent.mkdir(exist_ok=True)
    shell, changed = {"threads": [], "projects": []}, asyncio.Event()

    async def follow():
        await client._open()
        queue = client._requests["probe"] = asyncio.Queue()
        await client._send_request("probe", "orchestration.subscribeShell", {})
        while True:
            kind, value = await queue.get()
            if kind != "value":
                write(f"T3 stream ended ({kind})")
                return
            if value.get("kind") not in (None, "snapshot", "cursor", "synchronized"):
                patch = sorted(value.get("patch") or {})
                write(f"event {value['kind']} {str(value.get('threadId', ''))[-8:]} {patch}")
            changed.set()

    async def watch():
        opened, windows, verdict = {}, None, None
        while True:
            if changed.is_set():
                changed.clear()
                value = await client._call("orchestration.subscribeShell", {}, first_value=True)
                shell.update(value.get("snapshot", value))
                first = not opened
                for thread in selection.live(shell["threads"]):
                    at = selection.opened_at(thread)
                    if not first and at and opened.get(thread["id"]) != at:
                        name = selection.label(thread, shell["projects"])
                        write(f"opened {thread['id'][-8:]} {name!r}")
                    opened[thread["id"]] = at
            now = selection.t3_windows()
            seen = [(w.get("address", "")[-6:], w.get("title")) for w in now]
            if seen != windows:
                windows = seen
                write(f"windows, last focused first: {seen}")
            guess = selection.reconcile(shell["threads"], shell["projects"], now)
            summary = (str(guess["threadId"])[-8:], guess["confirmed"], guess["why"])
            if summary != verdict and shell["threads"]:
                verdict = summary
                state = "CONFIRMED" if guess["confirmed"] else "uncertain"
                write(f"=> {state} {summary[0]}: {guess['why']}")
            await asyncio.sleep(0.5)

    write(f"--- probe started, {seconds:.0f}s")
    try:
        async with asyncio.timeout(seconds):
            await asyncio.gather(follow(), watch())
    except TimeoutError:
        pass
    finally:
        await client._drop()
        client.revoke_old_sessions()
        write("--- probe ended, token revoked")


if __name__ == "__main__":
    try:
        asyncio.run(main(float(sys.argv[1]) if len(sys.argv) > 1 else 900))
    except KeyboardInterrupt:
        pass
