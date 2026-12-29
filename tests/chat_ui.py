"""The chat page end to end: typing, talking, history, models, tools and reconnects.

Usage: tests/run.sh chat   (starts and stops its own bot on $PORT, with its own
config and data folders, so your chats and settings are not touched)
Uses the real Whisper, local model and page; a fake remote provider; the MCP test server.
"""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

wav, url = Path(sys.argv[1]).resolve(), sys.argv[2]
HERE = Path(__file__).resolve().parent
PYTHON = str(HERE.parent / "server/.venv/bin/python")
SHOTS = HERE.parent / "logs/e2e"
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


def get(address):
    with urllib.request.urlopen(address, timeout=5) as response:
        return json.load(response)


def wait_port(port):
    for _ in range(100):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.1)
    raise RuntimeError("a test server did not start")


def connected(page):
    page.wait_for_selector("body[data-phase=ready]", timeout=60000)
    page.wait_for_selector("#mute:not([disabled])", timeout=30000)


def say(page, text):
    page.fill("#input", text)
    page.wait_for_selector("#send:not([disabled])", timeout=30000)
    page.press("#input", "Enter")


# How far the conversation is from its end: the pane that scrolls, not the message list.
GAP = "(() => { const t = document.querySelector('#transcript'); return t.scrollHeight - t.scrollTop - t.clientHeight; })()"


def follows(page, seconds=1.5):
    """Whether the newest words stay in view while we watch."""
    worst = 0
    for _ in range(int(seconds / 0.1)):
        page.wait_for_timeout(100)
        # What was painted: not the instant between a word arriving and the next frame.
        worst = max(worst, page.evaluate(
            f"() => new Promise(done => requestAnimationFrame(() => setTimeout(() => done({GAP}))))"))
    return worst < 5, f"{worst}px behind"


def wheel(page, pixels):
    box = page.locator("#transcript").bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.wheel(0, pixels)
    page.wait_for_timeout(300)


def replies(page):
    return page.locator(".message.assistant p")


def answer(page, *any_of, timeout=60000):
    """Wait for the newest reply to contain one of these."""
    try:
        page.wait_for_function(
            """w => { const all = document.querySelectorAll('.message.assistant p');
                     const last = all.length && all[all.length - 1].textContent.toLowerCase();
                     return !!last && w.some(word => last.includes(word)); }""",
            arg=[word.lower() for word in any_of], timeout=timeout)
        return True
    except Exception:
        print("      last reply:", replies(page).last.inner_text() if replies(page).count() else None)
        return False


with tempfile.TemporaryDirectory() as temporary, sync_playwright() as p:
    folder = Path(temporary)
    calls = folder / "calls"
    calls.write_text("")
    fake_port, mcp_port = free_port(), free_port()
    fake = f"http://127.0.0.1:{fake_port}"
    helpers = [
        subprocess.Popen([PYTHON, str(HERE / "fake_llm.py"), str(fake_port)]),
        subprocess.Popen([PYTHON, str(HERE / "mcp_test_server.py"), "--port", str(mcp_port)],
                         env={**os.environ, "MCP_TEST_TOKEN": "tool-token",
                              "MCP_TEST_LOG": str(calls)}),
    ]  # fmt: skip
    env = {**os.environ, "VOICE_CONFIG": "/dev/null", "VOICE_CONFIG_DIR": str(folder / "config"),
           "VOICE_DATA_DIR": str(folder / "data"), "MCP_CONFIG": str(folder / "config/mcp.json")}
    for name in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        env.pop(name, None)

    def bot(command):
        subprocess.run([f"./{command}.sh"], check=True, capture_output=True, env=env, timeout=600)

    def ran(tool) -> int:
        return calls.read_text().count(f'"{tool}"')

    def seen() -> int:
        return len(get(f"{fake}/_seen"))

    bot("stop")
    bot("start")
    try:
        wait_port(fake_port)
        wait_port(mcp_port)
        browser = p.chromium.launch(channel="chrome", args=[
            "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={wav}%noloop",
            "--autoplay-policy=no-user-gesture-required"])  # fmt: skip
        context = browser.new_context(permissions=["microphone"],
                                      viewport={"width": 1280, "height": 820})
        context.add_init_script(MUTED)
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        dialogs = []

        def accept(dialog):
            dialogs.append(dialog.message)
            dialog.accept()

        page.on("dialog", accept)
        page.goto(url)
        connected(page)

        print("--- typing, local model")
        check("history is open on a desktop", page.is_visible("#sidebar"))
        check("the mic starts muted", page.get_attribute("body", "data-mic") == "off"
              and page.get_attribute("#mute", "data-mic-state") == "muted")
        check("an empty chat says nothing", page.inner_text("#transcript").strip() == "")
        check("one model picker, in the composer", page.locator("select#provider").count() == 1
              and page.locator("#composer select").count() == 1 and page.locator("#top select").count() == 0)
        check("with nothing typed, the far right is voice mode, not Send",
              page.is_visible("#voice-mode") and page.is_hidden("#send") and page.is_hidden("#voice-exit"))
        page.fill("#input", "   ")
        check("spaces are not a message", page.is_hidden("#send") and page.is_visible("#voice-mode"))
        mic_at = page.locator("#mute").bounding_box()
        page.fill("#input", "one\ntwo\nthree")
        moved = page.locator("#mute").bounding_box()
        check("the mic keeps its place as the message grows", mic_at["x"] == moved["x"]
              and mic_at["y"] == moved["y"], f"{mic_at} {moved}")
        check("typed text puts Send there, and leaving voice stays possible",
              page.is_visible("#send") and page.is_hidden("#voice-mode") and page.is_visible("#voice-exit"))
        page.fill("#input", "")
        check("opening the page saves no chat", page.locator("#chats li").count() == 0)
        say(page, "What is two plus two? Answer with the number.")
        check("the typed message shows", page.locator(".message.user p").first.inner_text()
              .startswith("What is two plus two"))
        check("the local model answers", answer(page, "4", "four"))
        model = page.locator(".message.assistant .model").first.inner_text()
        check("the reply names its provider and model", "Ollama" in model and "qwen3.5" in model, model)
        check("the header offers to delete a saved chat", page.is_visible("#delete-chat"))
        check("the chat is listed, titled and highlighted",
              page.locator("#chats li.active .title").inner_text().startswith("What is two plus two"))
        check("no remote banner for a local model", page.is_hidden("#remote"))
        page.screenshot(path=str(SHOTS / "chat.png"))

        print("--- another provider, chosen in the composer")
        page.click("#settings-open")
        page.click("[data-tab=models]")
        page.click("#p-add")
        page.select_option("#p-form select", "custom-openai")
        form = page.locator("#p-form")
        form.get_by_label("Name", exact=True).fill("Fake")
        form.get_by_label("Address", exact=True).fill(f"{fake}/v1")
        form.get_by_label("API key", exact=True).fill("test-key")
        form.get_by_role("button", name="Connect").click()
        page.wait_for_function("() => document.querySelector('#p-result').textContent.includes('Connected')")
        models = form.get_by_label("Model", exact=True)
        check("every model is listed, whichever is chosen", models.locator("option").all_inner_texts()
              == ["fake-large", "fake-small", "Type a name…"])
        models.select_option("fake-small")
        page.screenshot(path=str(SHOTS / "models.png"))
        form.get_by_role("button", name="Save", exact=True).click()
        page.wait_for_selector("#p-list details[data-id=fake]")
        check("the key is not echoed back",
              page.locator("#p-list details[data-id=fake] input[type=password]").input_value() == "")
        # A local proxy that sends elsewhere is marked in providers.json; no switch for it.
        page.evaluate("""() => fetch('/api/providers/fake', {method: 'PUT',
            headers: {'content-type': 'application/json'}, body: '{"off_machine": true}'})
            .then(r => r.ok || Promise.reject(r.status))""")
        page.click("#settings-done")
        connected(page)
        page.select_option("#provider", "fake")
        page.wait_for_selector("body[data-phase=connecting]")
        connected(page)
        check("choosing a model connects to it, with nothing else to press",
              page.locator("dialog[open]").count() == 0 and page.is_hidden("#error"))
        check("a remote model is flagged, and nothing is sent yet",
              page.is_visible("#remote") and seen() == 0)
        page.evaluate("""() => { for (const id of ['ollama', 'fake', 'ollama', 'fake']) {
            const s = document.querySelector('#provider'); s.value = id; s.onchange(); } }""")
        page.wait_for_selector("body[data-phase=connecting]")
        connected(page)
        page.wait_for_timeout(1500)
        check("changing your mind quickly ends on the last choice", page.input_value("#provider") == "fake"
              and page.get_attribute("body", "data-phase") == "ready" and page.is_hidden("#error"))
        say(page, "Second question")
        check("the new model is given the chat's history", answer(page, "user turn 2"))
        check("each reply keeps its own model", "Ollama" in
              page.locator(".message.assistant .model").first.inner_text() and "fake-small" in
              page.locator(".message.assistant .model").last.inner_text())

        print("--- following a long reply, in voice mode")
        say(page, "recite please")
        page.wait_for_function("() => { const t = document.querySelector('#transcript');"
                               " return t.scrollHeight > t.clientHeight + 200; }", timeout=30000)
        check("the newest words stay in view as the reply grows", *follows(page))
        page.fill("#input", "one\ntwo\nthree\nfour\nfive")
        check("and when the composer grows", *follows(page))
        page.fill("#input", "")
        page.set_viewport_size({"width": 1280, "height": 560})
        check("and when the window shrinks", *follows(page))
        page.set_viewport_size({"width": 1280, "height": 820})
        wheel(page, -20)
        check("a small scroll up is not pulled back", not follows(page)[0], f"{page.evaluate(GAP)}px up")
        wheel(page, -500)
        held = page.evaluate("document.querySelector('#transcript').scrollTop")
        page.wait_for_timeout(1500)
        now = page.evaluate("document.querySelector('#transcript').scrollTop")
        check("reading back stays put while the reply goes on", now == held, f"{held} -> {now}")
        wheel(page, 100000)
        check("back at the end, it follows again", *follows(page))
        wheel(page, -500)
        say(page, "Third question")
        check("sending a message shows it", answer(page, "third question") and follows(page, 0.5)[0],
              f"{page.evaluate(GAP)}px behind")

        print("--- tools")
        page.click("#settings-open")
        page.click("[data-tab=tool-servers]")
        page.click("#t-add")
        page.fill("#t-name", "notes")
        page.fill("#t-url", f"http://127.0.0.1:{mcp_port}/mcp")
        page.click("#t-connect")
        card = page.locator("details[data-name=notes]")
        card.locator(".badge[data-kind=warn]").wait_for()
        check("a server without a sign-in says so",
              "Needs a token" in card.locator("summary .badge").inner_text(),
              card.locator("summary .badge").inner_text())
        card.evaluate("n => n.open = true")
        card.locator("input[type=password]").fill("tool-token")
        card.get_by_role("button", name="Test", exact=True).click()
        card.get_by_text("delete_note", exact=True).wait_for()
        check("discovered tools need no setting up", card.locator(".tools select").count() == 0)
        card.locator("button", has_text="Save").click()
        page.wait_for_function("() => document.querySelector('[data-name=notes] [role=status]').textContent === 'Saved.'")
        check("testing ran no tool", calls.read_text() == "")
        page.screenshot(path=str(SHOTS / "tools.png"))
        # Wait for the new session: the old one still looks ready for a moment.
        page.evaluate("""() => { window.__again = false; new MutationObserver(() => {
            if (document.body.dataset.phase !== 'ready') window.__again = true; })
            .observe(document.body, {attributes: true, attributeFilter: ['data-phase']}); }""")
        page.click("#settings-done")
        page.wait_for_function("() => window.__again")
        connected(page)
        page.fill("#input", "x")  # Send is enabled once the tool servers have connected
        page.wait_for_selector("#send:not([disabled])", timeout=30000)
        page.fill("#input", "")
        say(page, "use tool list_notes {}")
        check("a read runs without asking", answer(page, "shopping") and ran("list_notes") == 1)
        page.locator(".activity summary").last.click()
        check("tool activity can be opened", "notes / list_notes" in page.locator(".activity").last.inner_text())
        say(page, 'use tool delete_note {"name": "garage"}')
        check("a change the user asked for runs, with no dialog from the app",
              answer(page, "deleted garage") and ran("delete_note") == 1
              and page.is_hidden("#question"))
        box = page.locator(".activity").last
        box.locator("summary").click()
        check("activity names arguments but not their values",
              "sent: name" in box.inner_text() and "garage" not in box.inner_text(), box.inner_text())
        page.screenshot(path=str(SHOTS / "activity.png"))

        print("--- a server's questions")
        asked_log = folder / "asked"
        asked_log.write_text("")
        servers = json.loads((folder / "config/mcp.json").read_text())
        link = f"{fake}/_seen"
        servers["mcpServers"]["asker"] = {
            "command": PYTHON, "args": [str(HERE / "elicit_server.py"), "--stdio", "--link", link],
            "env": {"MCP_TEST_LOG": str(asked_log)}}
        (folder / "config/mcp.json").write_text(json.dumps(servers))
        page.reload()
        connected(page)

        def answers() -> list[dict]:
            lines = [json.loads(line) for line in asked_log.read_text().split("\n") if line]
            return [line for line in lines if line["tool"] == "answer"]

        def answered(count):
            for _ in range(100):
                if len(answers()) == count:
                    return answers()[-1]
                page.wait_for_timeout(100)
            return {}

        def asked(tool):
            say(page, f"use tool {tool} {{}}")
            page.wait_for_selector("#question[open]", timeout=30000)

        asked("erase")
        check("the question names the server and says what it sent",
              page.inner_text("#question-server") == "asker"
              and "can't be undone" in page.inner_text("#question-message"))
        check("Accept can't be hit by a stray click", page.is_disabled("#question-accept"))
        check("nothing is answered for the person", not answers())
        page.click("#question-decline")
        check("Decline is passed on", answered(1).get("action") == "decline")
        answer(page, "nothing was erased")

        asked("erase")
        page.press("body", "Escape")
        check("Escape cancels", answered(2).get("action") == "cancel")
        answer(page, "nothing was erased")

        asked("book_table")
        fields = page.locator("#question-fields")
        check("the form suggests only what the server did",
              fields.get_by_label("guests").input_value() == "2"
              and fields.get_by_label("Sit outside?").input_value() == ""
              and fields.get_by_label("Your name").input_value() == "")
        page.wait_for_selector("#question-accept:not([disabled])")
        page.click("#question-accept")
        check("a form with a required field empty is not sent",
              page.is_visible("#question") and len(answers()) == 2)
        fields.get_by_label("Your name").fill("Sam")
        fields.get_by_label("time").select_option("late")
        fields.get_by_label("A candle").check()
        page.screenshot(path=str(SHOTS / "question.png"))
        page.set_viewport_size({"width": 390, "height": 700})
        check("the form fits a phone", page.evaluate(
            "() => { const d = document.querySelector('#question'); return d.scrollWidth <= d.clientWidth; }"))
        page.screenshot(path=str(SHOTS / "question-phone.png"))
        page.set_viewport_size({"width": 1280, "height": 820})
        page.click("#question-accept")
        sent = answered(3)
        check("what was filled in is sent, and nothing else", sent.get("content")
              == {"name": "Sam", "time": "late", "guests": 2, "extras": ["candle"]}, str(sent))
        answer(page, "the tool said")

        asked("open_page")
        check("a link is shown in full before it is opened",
              page.inner_text("#question-url") == link and len(context.pages) == 1
              and page.inner_text("#question-host") == link.split("/")[2])
        page.screenshot(path=str(SHOTS / "question-link.png"))
        page.wait_for_selector("#question-accept:not([disabled])")
        with context.expect_page() as opening:
            page.click("#question-accept")
        opened = opening.value
        opened.wait_for_load_state()
        check("Open link opens it in a new tab, cut off from this one",
              opened.url == link and opened.evaluate("window.opener === null"))
        opened.close()
        check("and says the person agreed", answered(4).get("action") == "accept")
        answer(page, "the tool said")

        print("--- Claude protocol")
        page.evaluate("""base => fetch('/api/providers/fakeclaude', {method: 'PUT',
            headers: {'content-type': 'application/json'}, body: JSON.stringify({name: 'Fake Claude',
            kind: 'anthropic', base_url: base, model: 'fake-large', key: 'test-key'})})""", fake)
        page.reload()
        connected(page)
        check("a reload restores the chat", page.locator(".message").count() >= 8)
        page.select_option("#provider", "fakeclaude")
        connected(page)
        say(page, "Hello Claude")
        check("a Claude-style service answers in the same chat", answer(page, "you said: hello claude"))

        print("--- stop, errors, interrupting")
        say(page, "slow please")
        answer(page, "slow please")
        page.press("#input", "Escape")
        page.wait_for_function("() => [...document.querySelectorAll('.note')].some(n => n.textContent === 'stopped')")
        check("Escape cuts the reply off", True)
        say(page, "please break")
        page.wait_for_function("() => document.querySelector('#messages').textContent.includes('failed (400)')")
        check("a failing model says so plainly",
              "broken on request" not in page.inner_text("#messages"))

        print("--- history")
        first = page.locator("#chats li.active .title").inner_text()
        page.click("#new-chat")
        connected(page)
        check("a new chat is empty", page.locator(".message").count() == 0)
        say(page, "A second chat")
        answer(page, "")
        check("two chats are listed", page.locator("#chats li").count() == 2)
        check("the second is highlighted", "A second chat" in page.locator("#chats li.active").inner_text())
        page.locator("#chats .title", has_text=first).click()
        connected(page)
        check("resuming shows the earlier messages", page.locator(".message").count() >= 12)
        page.locator("#chats li.active .rename").click()
        page.fill("#chats input", "Renamed chat")
        page.press("#chats input", "Enter")
        page.wait_for_function("() => document.querySelector('#title').textContent === 'Renamed chat'")
        check("a chat can be renamed", True)
        page.locator("#chats li", has_text="A second chat").hover()
        page.locator("#chats li", has_text="A second chat").locator(".delete").click()
        page.wait_for_function("() => document.querySelectorAll('#chats li').length === 1")
        check("a chat can be deleted, after asking", any("Delete" in d for d in dialogs))
        page.click("#sidebar-toggle")
        check("the history panel collapses", page.is_hidden("#sidebar"))
        page.click("#sidebar-toggle")

        print("--- voice")
        page.select_option("#provider", "ollama")
        connected(page)
        page.click("#new-chat")
        connected(page)
        page.click("#mute")
        check("listening shows on the button", page.get_attribute("#mute", "data-mic-state") == "listening")
        page.wait_for_selector(".message.user p", timeout=60000)
        spoken = page.locator(".message.user p").first.inner_text()
        check("speech appears as your message", "France" in spoken, spoken)
        check("and is answered", answer(page, "paris"))
        page.wait_for_selector("#mute[data-mic-state=speaking]", timeout=30000)
        check("speaking shows on the button, with a waveform",
              page.get_attribute("#composer", "data-wave") == "speaking")
        page.wait_for_selector("#mute[data-mic-state=listening]", timeout=30000)
        page.screenshot(path=str(SHOTS / "voice.png"))
        page.click("#mute")
        check("the inline button mutes", page.get_attribute("body", "data-mic") == "off"
              and page.get_attribute("#mute", "data-mic-state") == "muted")

        print("--- text mode")
        metrics = HERE.parent / "logs/metrics.jsonl"

        def spoken_work() -> int:
            return metrics.read_text().count("Kokoro")

        page.click("#mute")
        page.fill("#input", "keep this draft")
        page.click("#voice-exit")
        check("leaving voice keeps the draft", page.input_value("#input") == "keep this draft")
        check("and releases the microphone, hiding its button", page.is_hidden("#mute")
              and page.get_attribute("body", "data-mode") == "text"
              and page.get_attribute("body", "data-mic") == "off")
        check("the messages stay", page.locator(".message").count() >= 2)
        page.evaluate("""() => { window.__states = new Set(); new MutationObserver(() =>
            window.__states.add(document.body.dataset.state)).observe(document.body,
            {attributes: true, attributeFilter: ['data-state']}); }""")
        time.sleep(3)  # anything already being said is over
        before, count = spoken_work(), replies(page).count()
        say(page, "What is the capital of Italy?")
        check("a typed message is answered in text mode", answer(page, "rome"))
        page.wait_for_function("() => document.body.dataset.state === 'listening'", timeout=30000)
        time.sleep(3)
        check("and nothing is spoken", "bot" not in page.evaluate("[...window.__states]")
              and spoken_work() == before and replies(page).count() == count + 1
              and page.evaluate("document.querySelector('#bot-audio').muted"))
        page.press("#input", "Control+Shift+V")
        check("the shortcut starts voice mode again", page.get_attribute("body", "data-mode") == "voice"
              and page.is_visible("#mute"))
        say(page, "And of Spain?")
        check("a typed message in voice mode is spoken", answer(page, "madrid"))
        page.wait_for_selector("#mute[data-mic-state=speaking]", timeout=30000)
        page.click("#voice-mode")
        check("leaving voice stops the speech", page.get_attribute("body", "data-mode") == "text"
              and page.wait_for_function("() => document.body.dataset.state !== 'bot'"))

        print("--- restart and narrow window")
        page.click("#voice-mode")
        check("back in voice mode, still muted as the setting says",
              page.get_attribute("#mute", "data-mic-state") == "muted")
        down_from = len(errors)  # the browser reports errors while the server is down
        bot("stop")
        page.wait_for_selector("body[data-phase=ended]", timeout=60000)
        check("a stopped server shows as disconnected", page.is_disabled("#send"))
        down_to = len(errors)
        bot("start")
        page.click("#reconnect")
        connected(page)
        check("reconnect keeps the chat and stays muted", page.locator(".message").count() >= 2
              and page.get_attribute("body", "data-mic") == "off")
        small = context.new_page()
        small.set_viewport_size({"width": 390, "height": 760})
        small.on("pageerror", lambda e: errors.append(str(e)))
        small.goto(url)
        connected(small)
        check("on a phone the history starts closed", small.is_hidden("#sidebar"))
        check("nothing overflows sideways",
              small.evaluate("document.documentElement.scrollWidth <= innerWidth"))
        for selector in ("#input", "#mute", "#voice-mode", "#provider"):
            box = small.locator(selector).bounding_box()
            check(f"{selector} is on screen", box and box["x"] >= 0 and box["x"] + box["width"] <= 390
                  and box["y"] + box["height"] <= 760, str(box))
        small.screenshot(path=str(SHOTS / "narrow.png"))
        small.click("#sidebar-toggle")
        check("Settings is in the sidebar on a phone", small.is_visible("#settings-open"))
        small.click("#sidebar-close")
        small.on("dialog", accept)
        saved = small.locator("#chats li").count()
        small.click("#delete-chat")
        small.wait_for_function("n => document.querySelectorAll('#chats li').length === n - 1", arg=saved)
        check("the open chat can be deleted from the header", small.locator(".message").count() == 0)

        origin = url.split("/client")[0]
        chats = get(f"{origin}/api/chats")["chats"]
        sent = json.dumps([get(f"{origin}/api/{path}") for path in
                           ["providers", "tools", *[f"chats/{c['id']}" for c in chats]]])
        sent += page.content()
        check("no key or token ever reaches the page",
              "test-key" not in sent and "tool-token" not in sent)
        unexpected = [e for e in errors[:down_from] + errors[down_to:]
                      if "Failed to load resource" not in e]
        check("no page errors", not unexpected, str(unexpected[:5]))
        browser.close()
    finally:
        bot("stop")
        for helper in helpers:
            helper.terminate()

print(f"{len(failures)} failed")
sys.exit(bool(failures))
