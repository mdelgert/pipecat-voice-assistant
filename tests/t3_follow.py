"""Check "Follow T3" with a stand-in for the T3 window's title.

Usage: tests/run.sh follow   (starts and stops its own T3 mode bot on $PORT)
Use a throwaway T3_STATE_DIR. Threads are switched by rewriting the title that a
stand-in hyprctl reports, so your own T3 windows are not involved.
"""

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

from playwright.sync_api import sync_playwright
from t3_thread import Thread
from t3_client import T3Error  # found through t3_thread's path

url = sys.argv[1]
title_file = Path(os.environ["FAKE_T3_TITLE"])
state_dir = Path(os.environ["T3_STATE_DIR"])
failures = []
HOOK = """
(() => {
  const make = RTCPeerConnection.prototype.createDataChannel;
  RTCPeerConnection.prototype.createDataChannel = function (...args) {
    return (window.__dc = make.apply(this, args));
  };
})();
"""
SEND = """([t, d]) => window.__dc.send(JSON.stringify(
  {label: 'rtvi-ai', type: t, id: 'test', data: d}))"""


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}", flush=True)
    if not ok:
        failures.append(name)


def wait(page, script, timeout=30000, arg=None):
    try:
        page.wait_for_function(script, arg=arg, timeout=timeout)
        return True
    except Exception:
        return False


def shows(page, target, title=None):
    return wait(page, """([t, title]) => document.body.dataset.target === t &&
      (!title || document.querySelector('#title').textContent === title)""", arg=[target, title])


def type_text(page, text):
    page.evaluate(SEND, ["send-text", {"content": text, "options": {"run_immediately": True}}])


def quiet(page):
    # The page is muted here, so a finished reply shows as "muted".
    wait(page, "() => document.body.dataset.state !== 'muted'", 15000)
    wait(page, "() => document.body.dataset.state === 'muted'", 90000)
    page.wait_for_timeout(3000)


def open_page(context):
    page = context.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))
    page.add_init_script(HOOK)
    page.goto(url)
    wait(page, "() => document.body.dataset.target", 60000)
    # The mic is off, as on every load: everything here is typed.
    return page


def restart():
    subprocess.run(["./stop.sh"], check=True, capture_output=True)
    subprocess.run(["./start.sh"], check=True, capture_output=True, timeout=600)


errors = []
# Unique titles: a leftover thread of the same name would (rightly) cause doubt.
run = uuid.uuid4().hex[:6]
one, two = Thread(f"Follow one {run}"), Thread(f"Follow two {run}")
try:
    title_file.write_text("T3 Code (Beta)")
    (state_dir / "t3-attachment.json").unlink(missing_ok=True)
    restart()
    with sync_playwright() as p:
        browser = p.chromium.launch(
            channel="chrome",
            args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"],
        )
        context = browser.new_context(permissions=["microphone"])
        page = open_page(context)
        check("starts on the dedicated thread", shows(page, "dedicated"))
        page.evaluate(SEND, ["client-message", {"t": "set-target", "d": {"follow": True}}])
        page.wait_for_timeout(2000)
        check("server needs the confirmation to follow", shows(page, "dedicated"))
        page.click("#settings-under")
        page.select_option("#attachment", "follow")
        page.click("#target-confirm button[value=ok]")
        page.click("#settings .done")
        check("not on a thread: unsure", shows(page, "uncertain"), page.inner_text("#target"))
        type_text(page, "This must not arrive.")
        quiet(page)
        check("unsure: nothing sent", not one.said() and not two.said())

        title_file.write_text(one.title)
        check("follows to the first thread", shows(page, "pinned", one.title)
              and page.inner_text("#target") == "Following T3 \u00b7 May have full access",
              page.inner_text("#target"))
        type_text(page, "Reply with just the word one.")
        quiet(page)
        check("speech goes there", one.said() == ["Reply with just the word one."], str(one.said()))

        type_text(page, "Tell me a story of about sixty sentences about a lighthouse.")
        wait(page, "() => document.body.dataset.state === 'bot'", 30000)
        running = one.runs()[-1]
        title_file.write_text(two.title)
        check("follows mid-reply", shows(page, "pinned", two.title) and running == "running", running)
        page.wait_for_timeout(1500)
        check("old audio stops", page.evaluate("document.body.dataset.state") != "bot")
        deadline = time.time() + 120
        while one.runs()[-1] == "running" and time.time() < deadline:
            time.sleep(1)
        check("old turn finishes by itself", one.runs()[-1] == "completed", one.runs()[-1])
        type_text(page, "Reply with just the word two.")
        quiet(page)
        check("speech goes to the new thread", two.said() == ["Reply with just the word two."],
              str(two.said()))

        # The title changes and speech follows at once, before the move has settled.
        title_file.write_text(one.title)
        sent = (len(one.said()), len(two.said()))
        type_text(page, "This must not arrive either.")
        quiet(page)
        check("just switched: sent nowhere", (len(one.said()), len(two.said())) == sent)

        title_file.write_text("T3 Code (Beta)")
        check("draft or settings page: unsure", shows(page, "uncertain"))
        title_file.write_text(one.title)
        check("sure again", shows(page, "pinned", one.title))
        check("nothing written to followed threads",
              not (one.folder / ".claude").exists() and not (two.folder / ".claude").exists())

        dedicated = state_dir / "t3-thread.json"
        own = json.loads(dedicated.read_text())
        title_file.write_text("No project / Voice assistant")
        check("an ambiguous title is not followed", shows(page, "uncertain"),
              page.inner_text("#target"))

        title_file.write_text(one.title)
        shows(page, "pinned", one.title)
        page.close()
        restart()
        page = open_page(context)
        check("after a restart: still following, not confirmed", shows(page, "pinned", one.title)
              and page.is_visible("#unconfirmed"))
        sent = len(one.said())
        type_text(page, "Not before confirming.")
        quiet(page)
        check("nothing sent before confirming", len(one.said()) == sent)
        page.click("#confirm-target")
        page.click("#target-confirm button[value=ok]")
        check("confirmed", wait(page, "() => document.querySelector('#unconfirmed').hidden"))

        one.archive()
        check("archived: not sent elsewhere", shows(page, "uncertain"), page.inner_text("#target"))
        page.click("#settings-under")
        page.select_option("#attachment", "")
        page.click("#settings .done")
        check("back to the dedicated thread in Chat", shows(page, "dedicated")
              and wait(page, "() => document.body.dataset.tools === 'chat'")
              and json.loads(dedicated.read_text()) == own)
        check("no page errors", not errors, str(errors))
        browser.close()
finally:
    subprocess.run(["./stop.sh"], capture_output=True)
    for thread in (one, two):
        try:
            thread.archive()
        except T3Error:
            pass  # already archived by the check above
    two._run(two._client._drop())
    one.close()  # revokes the sessions of both

print(f"{len(failures)} failed")
sys.exit(bool(failures))
