"""The settings panel: closing it safely, microphone startup, which models are
offered, MCP sign-in states including OAuth, and editable instructions.

Usage: tests/run.sh settings
"""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

wav, url = Path(sys.argv[1]).resolve(), sys.argv[2]
HERE = Path(__file__).resolve().parent
PYTHON = str(HERE.parent / "server/.venv/bin/python")
CONFIG = Path(os.environ["VOICE_CONFIG_DIR"])
failures = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}", flush=True)
    if not ok:
        failures.append(name)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_port(port):
    for _ in range(100):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise RuntimeError("a test server did not start")


plain, oauth, token = free_port(), free_port(), free_port()
helpers = [
    subprocess.Popen([PYTHON, str(HERE / "mcp_test_server.py"), "--port", str(plain)],
                     env={**os.environ, "MCP_TEST_TOKEN": ""}),
    subprocess.Popen([PYTHON, str(HERE / "mcp_test_server.py"), "--port", str(token)],
                     env={**os.environ, "MCP_TEST_TOKEN": "tool-token"}),
    subprocess.Popen([PYTHON, str(HERE / "oauth_mcp_server.py"), str(oauth)]),
]  # fmt: skip
try:
    for port in (plain, token, oauth):
        wait_port(port)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", args=[
            "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={wav}%noloop",
            "--autoplay-policy=no-user-gesture-required"])  # fmt: skip
        context = browser.new_context(permissions=["microphone"],
                                      viewport={"width": 1280, "height": 860})
        page = context.new_page()
        errors, asked, answers = [], [], [True]
        page.on("pageerror", lambda e: errors.append(str(e)))

        def dialog(d):
            asked.append(d.message)
            d.accept() if answers[0] else d.dismiss()

        page.on("dialog", dialog)

        def ready():
            page.wait_for_selector("#connection[data-phase=ready]", timeout=60000)
            page.wait_for_selector("#mute:not([disabled])", timeout=30000)

        def settings(tab):
            page.click("#settings-open")
            page.click(f"[role=tab][data-tab={tab}]")
            page.wait_for_selector("#p-list option", state="attached")
            page.wait_for_selector("#i-list option", state="attached")

        def done_and_reconnect():
            """Close Settings after a change and wait for the new session."""
            page.evaluate("""() => { window.__again = false;
                const c = document.querySelector('#connection');
                new MutationObserver((_, o) => { if (c.dataset.phase !== 'ready') {
                    window.__again = true; o.disconnect(); } }).observe(c, {attributes: true}); }""")
            page.click("#settings-done")
            page.wait_for_function("() => window.__again")
            ready()

        def is_open():
            return page.evaluate("document.querySelector('#settings').open")

        def outside():
            page.mouse.click(10, 10)
            time.sleep(0.3)

        page.goto(url)
        ready()
        page.fill("#input", "a half written message")

        print("--- closing")
        settings("voice")
        outside()
        check("a click outside closes Settings", not is_open() and not asked)
        check("back in the same chat, with the typed text",
              page.input_value("#input") == "a half written message")
        settings("models")
        page.fill("#p-name", "Renamed but not saved")
        answers[0] = False
        outside()
        check("an unsaved edit is asked about", asked and "unsaved" in asked[-1])
        check("saying no keeps the panel and the edit",
              is_open() and page.input_value("#p-name") == "Renamed but not saved")
        page.keyboard.press("Escape")
        check("Escape asks too", is_open() and len(asked) == 2)
        page.keyboard.press("Escape")
        check("and again", is_open() and len(asked) == 3)
        answers[0] = True
        page.click("#settings-done")
        check("saying yes discards", not is_open())

        print("--- which models are offered")
        ready()
        options = page.locator("#provider option").all_inner_texts()
        check("only set-up models are in the header", len(options) == 1
              and options[0].startswith("Ollama"), options)
        settings("models")
        groups = page.eval_on_selector_all("#p-list optgroup", "g => g.map(x => x.label)")
        check("the others are listed as available to set up", "Available to set up" in groups)
        page.click("#p-copy")
        page.fill("#p-new-id", "second")
        page.fill("#p-model", "other-model")
        page.click("#p-save")
        page.wait_for_function("() => document.querySelector('#p-result').textContent === 'Saved.'")
        done_and_reconnect()
        page.wait_for_function("() => document.querySelectorAll('#provider option').length === 2")
        check("a second model of a provider appears", True)
        settings("models")
        page.select_option("#p-list", "second")
        page.uncheck("#p-enabled")
        page.click("#p-save")
        page.wait_for_function("() => document.querySelector('#p-result').textContent === 'Saved.'")
        done_and_reconnect()
        page.wait_for_function("() => document.querySelectorAll('#provider option').length === 1")
        check("a model turned off leaves the header", True)

        print("--- MCP servers")
        settings("tool-servers")
        check("no server is assumed", page.locator("#t-list details").count() == 0)

        def add(name, port):
            page.click("#t-add")
            page.fill("#t-name", name)
            page.fill("#t-url", f"http://127.0.0.1:{port}/mcp")
            page.click("#t-connect")
            page.wait_for_selector(f"details[data-name={name}] .badge[data-kind]", timeout=20000)
            page.wait_for_function(
                "n => !document.querySelector(`details[data-name=${n}] .badge`)"
                ".textContent.startsWith('Checking')", arg=name)
            return page.locator(f"details[data-name={name}]")

        page.click("#t-add")
        page.fill("#t-name", "half")
        page.click("#t-cancel")
        check("cancelling an added server leaves nothing", page.locator("#t-form").is_hidden()
              and page.locator("#t-list details").count() == 0)

        def press(card, name):
            card.get_by_role("button", name=name, exact=True).click()

        open_one = add("open", plain)
        check("a local server needing no sign-in says so",
              "no sign-in needed" in open_one.locator(".badge").inner_text())
        open_one.locator(".tools li").first.wait_for(timeout=20000)
        check("and its tools are shown", open_one.locator(".tools li").count() >= 5)
        open_one.locator("select[aria-label='Permission for list_notes']").select_option("confirm")
        asked.clear()
        answers[0] = False
        outside()
        check("an unsaved tool choice is asked about", is_open() and asked)
        answers[0] = True
        press(open_one, "Save")
        page.wait_for_function("() => document.querySelector('[data-name=open] [role=status]')"
                               ".textContent === 'Saved.'")

        keyed = add("keyed", token)
        check("a server wanting a token says so",
              "Needs a token" in keyed.locator(".badge").inner_text())
        keyed.locator("input[type=password]").fill("tool-token")
        press(keyed, "Test")
        keyed.locator(".tools li").first.wait_for(timeout=20000)
        check("the token signs in", "signed in" in keyed.locator(".badge").inner_text())

        signed = add("cloud", oauth)
        check("a server with its own sign-in is recognised",
              "Sign in needed" in signed.locator(".badge").inner_text())
        check("and no token is asked for", signed.locator("input[type=password]").is_hidden())
        signed.locator("summary .action").click()
        page.wait_for_selector("#settings[open] details[data-name=cloud] .badge[data-kind=ok]",
                               timeout=30000)
        signed = page.locator("details[data-name=cloud]")
        check("signing in comes back to the MCP tab, signed in",
              "signed in" in signed.locator(".badge").inner_text())
        entry = json.loads((CONFIG / "mcp.json").read_text())["mcpServers"]["cloud"]
        check("no token is written to mcp.json", entry.get("auth") == "oauth"
              and set(entry) <= {"url", "auth", "allow", "confirm"}, entry)
        store = CONFIG / "oauth"
        check("tokens are kept privately", all(
            f.stat().st_mode & 0o077 == 0 for f in store.iterdir()))
        signed.evaluate("n => n.open = true")
        signed.locator(".tools li").first.wait_for(timeout=20000)
        signed.locator("select[aria-label='Permission for who_am_i']").select_option("allow")
        press(signed, "Save")
        page.wait_for_function("() => document.querySelector('[data-name=cloud] [role=status]')"
                               ".textContent === 'Saved.'")
        done_and_reconnect()
        time.sleep(3)
        check("a voice session connects with the OAuth sign-in",
              "cloud" not in (page.inner_text("#tools") if page.locator("#tools").is_visible() else ""))
        settings("tool-servers")
        signed = page.locator("details[data-name=cloud]")
        signed.evaluate("n => n.open = true")
        press(signed, "Sign out of cloud")
        page.wait_for_selector("details[data-name=cloud] .badge[data-kind=warn]", timeout=20000)
        check("signing out asks for sign-in again", True)
        done_and_reconnect()
        page.wait_for_function("() => /cloud|servers/.test(document.querySelector('#tools').textContent)",
                               timeout=30000)
        check("the header offers the fix", "need attention" in page.inner_text("#tools"),
              page.inner_text("#tools"))
        page.click("#tools")
        page.wait_for_selector("#settings[open] details[data-name=cloud]")
        check("and it opens the MCP tab", page.locator("#tab-tool-servers").is_visible())

        print("--- instructions")
        page.click("[role=tab][data-tab=instructions]")
        original = page.input_value("#i-text")
        check("the current instructions are shown", "voice assistant" in original)
        check("four profiles come ready", page.locator("#i-list option").count() == 4)
        page.fill("#i-text", "End every reply with the word banana.")
        page.click("#i-save")
        page.wait_for_function("() => document.querySelector('#i-result').textContent === 'Saved.'")
        done_and_reconnect()
        page.fill("#input", "Say hello.")
        page.wait_for_selector("#send:not([disabled])")
        page.press("#input", "Enter")
        page.wait_for_function(
            """() => [...document.querySelectorAll('.message.assistant p')]
                     .some(p => p.textContent.toLowerCase().includes('banana'))""", timeout=60000)
        check("an edited instruction changes the reply", True)
        settings("instructions")
        page.click("#i-reset")
        page.wait_for_function(
            "t => document.querySelector('#i-text').value === t", arg=original)
        check("reset restores it", True)

        print("--- microphone at connect")
        page.click("[role=tab][data-tab=voice]")
        check("startup is muted by default", not page.is_checked("#mic-start")
              and page.get_attribute("body", "data-mic") == "off")
        page.check("#mic-start")
        page.click("#settings-done")
        page.reload()
        ready()
        page.wait_for_selector("body[data-mic=on]", timeout=20000)
        check("once ticked, a new connection starts with the microphone on", True)
        settings("voice")
        page.uncheck("#mic-start")
        page.click("#settings-done")
        page.reload()
        ready()
        time.sleep(2)
        check("unticked, it is muted again", page.get_attribute("body", "data-mic") == "off")

        page.set_viewport_size({"width": 390, "height": 760})
        settings("tool-servers")
        time.sleep(1)
        page.screenshot(path=HERE.parent / "logs/e2e/settings-phone.png")
        check("nothing scrolls sideways on a phone", page.evaluate(
            "(() => { const d = document.querySelector('#settings');"
            " return d.scrollWidth <= d.clientWidth; })()"))
        check("no page errors", not errors, errors)
        browser.close()
finally:
    for helper in helpers:
        helper.terminate()

sys.exit(f"{len(failures)} failed: {failures}" if failures else 0)
