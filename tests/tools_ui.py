"""A spoken request to delete runs only after a click, end to end.

Usage: tests/run.sh tools   (starts and stops its own bot on $PORT)
Uses the real Whisper, language model and page, and the MCP test server.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

wav, url = Path(sys.argv[1]).resolve(), sys.argv[2]
HERE = Path(__file__).resolve().parent
failures = []
# Voice mode with the microphone muted at the start; the factory default is tested apart.
MUTED = """try { if (!localStorage.getItem('voice-assistant.start-muted'))
  localStorage.setItem('voice-assistant.start-muted', 'on'); } catch {}"""


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}", flush=True)
    if not ok:
        failures.append(name)


with tempfile.TemporaryDirectory() as temporary, sync_playwright() as p:
    calls, config = Path(temporary, "calls"), Path(temporary, "mcp.json")
    calls.write_text("")
    config.write_text(json.dumps({"mcpServers": {"notes": {
        "command": str(HERE.parent / "server/.venv/bin/python"),
        "args": [str(HERE / "mcp_test_server.py"), "--stdio"],
        "env": {"MCP_TEST_LOG": str(calls)},
        "allow": ["list_notes", "read_note"], "confirm": ["delete_note"],
    }}}))  # fmt: skip
    env = {**os.environ, "MCP_CONFIG": str(config)}

    def bot(command):
        subprocess.run([f"./{command}.sh"], check=True, capture_output=True, env=env, timeout=600)

    def deleted() -> int:
        return calls.read_text().count("delete_note")

    bot("stop")
    bot("start")
    try:
        check("the old permission lists are taken out at start, and kept aside",
              set(json.loads(config.read_text())["mcpServers"]["notes"]) == {"command", "args", "env"}
              and "delete_note" in config.with_name("mcp.json.before-tool-permissions").read_text())
        for answer in ("deny", "allow"):
            browser = p.chromium.launch(channel="chrome", args=[
                "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                f"--use-file-for-fake-audio-capture={wav}%noloop",
                "--autoplay-policy=no-user-gesture-required"])  # fmt: skip
            page = browser.new_context(permissions=["microphone"]).new_page()
            page.add_init_script(MUTED)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_selector("#mute:not([disabled])", timeout=30000)
            # Send is enabled only once the tool servers have connected.
            page.fill("#input", "x")
            page.wait_for_selector("#send:not([disabled])", timeout=30000)
            page.fill("#input", "")
            check(f"{answer}: no warning while the tool server works", page.is_hidden("#tools"))
            page.click("#mute")
            page.wait_for_selector("#confirm[open]", timeout=60000)
            shown = page.inner_text("#confirm-arguments")
            check(f"{answer}: the question shows the tool and arguments",
                  page.inner_text("#confirm-tool") == "delete_note" and "garage" in shown.lower(), " ".join(shown.split()))
            check(f"{answer}: nothing has run yet", deleted() == 0)
            check(f"{answer}: Allow can't be hit by a stray click",
                  page.is_disabled("#confirm-allow"))
            page.screenshot(path=str(HERE.parent / "logs/e2e/confirm.png"))
            page.click(f"#confirm button[value={answer}]")
            page.wait_for_timeout(5000)
            check(f"{answer}: " + ("nothing ran" if answer == "deny" else "ran once"),
                  deleted() == (answer == "allow"), f"{deleted()}")
            check(f"{answer}: no page errors", not errors, str(errors))
            browser.close()
    finally:
        bot("stop")

print(f"{len(failures)} failed")
sys.exit(bool(failures))
