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
# Voice mode with the microphone muted at the start; the factory default is tested apart.
MUTED = """try { if (!localStorage.getItem('voice-assistant.start-muted'))
  localStorage.setItem('voice-assistant.start-muted', 'on'); } catch {}"""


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
        context.add_init_script(MUTED)
        page = context.new_page()
        errors, asked, answers = [], [], [True]
        page.on("pageerror", lambda e: errors.append(str(e)))

        def dialog(d):
            asked.append(d.message)
            d.accept() if answers[0] else d.dismiss()

        page.on("dialog", dialog)

        def ready():
            page.wait_for_selector("body[data-phase=ready]", timeout=60000)
            page.wait_for_selector("#voice-mode:not([disabled])", state="attached", timeout=30000)

        def settings(tab):
            if not page.is_visible("#settings-open"):  # on a phone, in the sidebar
                page.click("#sidebar-toggle")
            page.click("#settings-open")
            page.click(f"[role=tab][data-tab={tab}]")
            # The server cards are drawn last.
            page.wait_for_selector("#p-list details", state="attached")
            page.wait_for_function("() => document.querySelector('#t-file').textContent")

        def done_and_reconnect():
            """Close Settings after a change and wait for the new session."""
            page.evaluate("""() => { window.__again = false;
                const c = document.body;
                new MutationObserver((_, o) => { if (c.dataset.phase !== 'ready') {
                    window.__again = true; o.disconnect(); } }).observe(c, {attributes: true, attributeFilter: ['data-phase']}); }""")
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
        row = page.locator("#p-list details[data-id=ollama]")
        row.locator("summary").click()
        models = row.get_by_label("Model", exact=True)
        models.wait_for()  # opening the row lists them
        check("a row lists the service's models, with its own chosen",
              models.input_value().startswith("qwen3.5") and row.get_by_label("Model name").is_hidden())
        models.select_option("")
        row.get_by_label("Model name", exact=True).fill("not-saved")
        answers[0] = False
        outside()
        check("an unsaved edit is asked about", asked and "unsaved" in asked[-1])
        check("saying no keeps the panel and the edit",
              is_open() and row.get_by_label("Model name", exact=True).input_value() == "not-saved")
        page.keyboard.press("Escape")
        check("Escape asks too", is_open() and len(asked) == 2)
        page.keyboard.press("Escape")
        check("and again", is_open() and len(asked) == 3)
        answers[0] = True
        page.click("#settings-done")
        page.wait_for_selector("#settings[open]", state="detached")
        check("saying yes discards", not is_open())

        print("--- models")
        ready()
        options = page.locator("#provider option").all_inner_texts()
        check("only set-up models are in the picker", len(options) == 1
              and options[0].startswith("Ollama"), options)
        settings("models")
        check("only set-up models are listed", page.locator("#p-list details").count() == 1)
        check("set up is not called tested",
              "Ready" in page.inner_text("#p-list")
              and "this computer" not in page.inner_text("#p-list"))
        form = page.locator("#p-form")

        def stored():
            path = CONFIG / "providers.json"
            return json.loads(path.read_text()).get("providers", {}) if path.exists() else {}

        def connect(kind):
            page.click("#p-add")
            page.select_option("#p-form select", kind)
            form.get_by_role("button", name="Connect").click()
            page.wait_for_function(
                "() => !['', 'Connecting…'].includes(document.querySelector('#p-result').textContent)",
                timeout=30000)

        connect("ollama")
        check("Connect saves it switched off", stored().get("ollama-2", {}).get("enabled") is False)
        check("Ollama has the same fields as any provider, its endpoint filled in and editable",
              form.get_by_label("Address").input_value() == "http://127.0.0.1:11434/v1"
              and form.get_by_label("Address").is_editable()
              and form.get_by_label("API key").is_visible()
              and form.get_by_role("switch").count() == 0)
        form.get_by_role("button", name="Cancel").click()
        page.wait_for_selector("#p-add:visible")
        page.wait_for_function("() => document.querySelector('#p-form').hidden")
        time.sleep(0.5)
        check("Cancel leaves nothing behind", "ollama-2" not in stored()
              and page.locator("#p-list details").count() == 1, stored())

        # A preset with saved settings but no key stays a row, and is never reused.
        connect("openai")
        form.get_by_role("button", name="Cancel").click()
        page.wait_for_function("() => document.querySelector('#p-form').hidden")
        time.sleep(0.5)
        check("cancelling a hosted model leaves nothing", "openai" not in stored(), stored())
        connect("anthropic")
        form.get_by_role("button", name="Cancel").click()
        time.sleep(0.5)

        connect("ollama")
        form.get_by_role("button", name="Save", exact=True).click()
        page.wait_for_selector("#p-list details[data-id=ollama-2]")
        done_and_reconnect()
        page.wait_for_function("() => document.querySelectorAll('#provider option').length === 2")
        check("a second model of a provider appears", True)
        settings("models")
        page.select_option("#p-default", "ollama-2")
        page.wait_for_function("() => document.querySelector('#p-result').textContent.includes('New chats')")
        check("the default is chosen above the list",
              json.loads((CONFIG / "providers.json").read_text()).get("default") == "ollama-2")
        second = page.locator("#p-list details[data-id=ollama-2]")
        second.locator("summary").click()
        second.get_by_label("Offer in chats").uncheck()
        second.get_by_role("button", name="Save", exact=True).click()
        page.wait_for_function("() => /Off/.test(document.querySelector("
                               "'#p-list details[data-id=ollama-2] .badge').textContent)")
        done_and_reconnect()
        page.wait_for_function("() => document.querySelectorAll('#provider option').length === 1")
        check("a model turned off leaves the picker", True)
        settings("models")
        second.locator("summary").click()
        second.get_by_role("button", name="Remove").click()
        second.wait_for(state="detached")
        check("and can be removed", "ollama-2" not in stored())
        done_and_reconnect()

        print("--- MCP servers")
        settings("tool-servers")
        check("no server is assumed", page.locator("#t-list details").count() == 0)

        def add(name, port, host="127.0.0.1"):
            page.click("#t-add")
            page.fill("#t-name", name)
            page.fill("#t-url", f"http://{host}:{port}/mcp")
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

        named = add("named", 3001, "everything.invalid")
        check("an http address on another computer is accepted, and tried",
              "Could not reach" in named.locator("summary .badge").inner_text()
              and json.loads((CONFIG / "mcp.json").read_text())["mcpServers"]["named"]["url"]
              == "http://everything.invalid:3001/mcp")
        press(named, "Remove")
        named.wait_for(state="detached")

        open_one = add("open", plain)
        check("a local server needing no sign-in says so",
              "no sign-in needed" in open_one.locator("summary .badge").inner_text())
        open_one.locator(".tools li").first.wait_for(timeout=20000)
        check("and its tools are shown", open_one.locator(".tools li").count() >= 5)
        def row(name):
            return open_one.locator(".tools li", has=page.get_by_text(name, exact=True))

        check("there are no permissions to set", open_one.locator(".tools select").count() == 0
              and open_one.get_by_label("Apply to all tools").count() == 0)
        check("a tool that only reads says nothing", "Asks first" not in row("list_notes").inner_text())
        check("any other says it asks first", "Asks first" in row("delete_note").inner_text()
              and "Asks first" in row("secret_admin").inner_text())
        open_one.get_by_label("Enabled").uncheck()
        asked.clear()
        answers[0] = False
        outside()
        check("an unsaved change is asked about", is_open() and asked)
        answers[0] = True
        open_one.get_by_label("Enabled").check()
        press(open_one, "Save")
        page.wait_for_function("() => document.querySelector('[data-name=open] [role=status]')"
                               ".textContent === 'Saved.'")
        saved = json.loads((CONFIG / "mcp.json").read_text())["mcpServers"]["open"]
        check("no tool list is written", set(saved) == {"url"}, saved)

        keyed = add("keyed", token)
        check("a server wanting a token says so",
              "Needs a token" in keyed.locator("summary .badge").inner_text())
        keyed.locator("input[type=password]").fill("tool-token")
        press(keyed, "Test")
        keyed.locator(".tools li").first.wait_for(timeout=20000)
        check("the token signs in", "signed in" in keyed.locator("summary .badge").inner_text())

        signed = add("cloud", oauth)
        check("a server with its own sign-in is recognised",
              "Sign in needed" in signed.locator("summary .badge").inner_text())
        check("and no token is asked for", signed.locator("input[type=password]").is_hidden())
        signed.locator("summary .action").click()
        page.wait_for_selector("#settings[open] details[data-name=cloud] .badge[data-kind=ok]",
                               timeout=30000)
        signed = page.locator("details[data-name=cloud]")
        check("signing in comes back to the MCP tab, signed in",
              "signed in" in signed.locator("summary .badge").inner_text())
        entry = json.loads((CONFIG / "mcp.json").read_text())["mcpServers"]["cloud"]
        check("no token is written to mcp.json", entry.get("auth") == "oauth"
              and set(entry) <= {"url", "auth"}, entry)
        store = CONFIG / "oauth"
        check("tokens are kept privately", all(
            f.stat().st_mode & 0o077 == 0 for f in store.iterdir()))
        signed.evaluate("n => n.open = true")
        signed.locator(".tools li").first.wait_for(timeout=20000)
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
        check("the header offers the fix, for the one server that needs it", "cloud: sign in" in page.inner_text("#tools"),
              page.inner_text("#tools"))
        page.click("#tools")
        page.wait_for_selector("#settings[open] details[data-name=cloud]")
        check("and it opens the MCP tab", page.locator("#tab-tool-servers").is_visible())

        print("--- instructions")
        page.click("[role=tab][data-tab=instructions]")
        original = page.input_value("#i-text")
        check("the current instructions are shown", "voice assistant" in original
              and "never invent" in original)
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

        print("--- starting modes")
        page.click("[role=tab][data-tab=voice]")
        voice, muted = page.locator("#start-voice"), page.locator("#start-muted")
        check("both are switches", page.get_by_role("switch", name="Start in voice mode").count() == 1
              and page.get_by_role("switch", name="Start with microphone muted").count() == 1)
        check("every checkbox in Settings is a switch",
              page.locator("#settings input[type=checkbox]:not([role=switch])").count() == 0)
        check("voice mode by default", voice.is_checked())
        muted.focus()
        page.keyboard.press("Space")
        check("a switch works from the keyboard", not muted.is_checked())
        page.click("#settings-done")
        page.reload()
        ready()
        page.wait_for_selector("body[data-mic=on]", timeout=20000)
        check("unmuted at start: a new page listens", page.get_attribute("#mute", "data-mic-state")
              in ("listening", "speaking"))
        settings("voice")
        muted.check()
        voice.uncheck()
        page.click("#settings-done")
        page.reload()
        ready()
        time.sleep(2)
        check("text mode at start: no microphone", page.get_attribute("body", "data-mode") == "text"
              and page.is_hidden("#mute") and page.get_attribute("body", "data-mic") == "off")
        page.click("#voice-mode")
        check("entering voice mode keeps it muted", page.get_attribute("#mute", "data-mic-state") == "muted")
        settings("voice")
        voice.check()
        page.click("#settings-done")

        page.set_viewport_size({"width": 390, "height": 760})
        time.sleep(0.5)
        page.click("#sidebar-toggle")
        page.mouse.click(370, 400)
        check("on a phone, a tap beside the chat list closes it", page.is_hidden("#sidebar"))
        page.click("#sidebar-toggle")
        page.click("#sidebar-close")
        check("and so does its close button", page.is_hidden("#sidebar"))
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
