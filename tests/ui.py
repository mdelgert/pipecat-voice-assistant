"""Check the web client's controls, voice setting and permission fallbacks.

Usage: tests/run.sh ui   (needs the bot running)
Takes MIC.wav (speech at 16 s), BOTLOG and URL.
"""

import base64
import io
import sys
import time
from pathlib import Path

import numpy as np
from playwright.sync_api import sync_playwright

wav, log, url = Path(sys.argv[1]).resolve(), Path(sys.argv[2]), sys.argv[3]
FAKE = ["--use-fake-device-for-media-stream", f"--use-file-for-fake-audio-capture={wav}%noloop"]
failures = []
# Voice mode with the microphone muted at the start; the factory default is tested apart.
MUTED = """try { if (!localStorage.getItem('voice-assistant.start-muted'))
  localStorage.setItem('voice-assistant.start-muted', 'on'); } catch {}"""

# Keep the peer connection and record what the bot sends.
HOOK = """
(() => {
  const Native = window.RTCPeerConnection;
  window.__pcs = [];
  window.__chunks = [];
  window.RTCPeerConnection = class extends Native {
    constructor(...args) {
      super(...args);
      window.__pcs.push(this);
      this.addEventListener('track', (e) => {
        if (e.track.kind !== 'audio' || window.__rec) return;
        window.__rec = new MediaRecorder(new MediaStream([e.track]));
        window.__rec.ondataavailable = async (d) =>
          window.__chunks.push([Date.now(), d.data]);
        window.__rec.start(250);
      });
    }
  };
})();
"""


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}")
    if not ok:
        failures.append(name)


def state(page, *wanted, timeout=20000):
    try:
        page.wait_for_function(
            "w => w.includes(document.body.dataset.state)", arg=list(wanted), timeout=timeout
        )
        return True
    except Exception:
        print("      state is", page.evaluate("document.body.dataset.state"))
        return False


def mic_track(page):
    return page.evaluate(
        """() => { const t = window.__pcs.at(-1)?.getSenders()[0]?.track;
                   return t && t.readyState === 'live' ? {enabled: t.enabled, state: t.readyState} : null; }"""
    )


def log_since(mark):
    time.sleep(0.5)
    return log.read_bytes()[mark:].decode(errors="replace")


def open_page(browser, muted=True, **context):
    context = browser.new_context(**context)
    page = context.new_page()
    errors = []
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(HOOK)
    if muted:
        page.add_init_script(MUTED)
    return context, page, errors


with sync_playwright() as p:
    print("--- allowed microphone")
    browser = p.chromium.launch(channel="chrome", args=[*FAKE, "--use-fake-ui-for-media-stream"])
    context, page, errors = open_page(browser, permissions=["microphone"])
    mark = log.stat().st_size
    page.goto(url)
    check("connects without a click, mic off", state(page, "muted", "bot") and mic_track(page) is None)
    page.wait_for_selector("#mute:not([disabled])")
    page.click("#mute")
    check("no video elements", page.locator("video").count() == 0)
    check("default voice at start", "Starting session with voice af_heart" in log_since(mark))

    page.click("#settings-open")
    options = page.eval_on_selector_all("#voice option", "o => o.map(x => x.value)")
    check("voice list", "am_michael" in options and all(v[0] in "ab" for v in options), len(options))

    state(page, "listening", "muted")
    mark = log.stat().st_size
    page.select_option("#voice", "am_michael")
    check("server applied the voice", "Voice set to am_michael" in log_since(mark))

    with page.expect_response("**/api/voices/am_michael/preview", timeout=30000) as info:
        page.click("#preview")
    reply = info.value
    check("preview is audio", reply.status == 200 and reply.headers["content-type"] == "audio/wav")
    check("mic muted during preview", mic_track(page) is None)
    page.wait_for_function("() => document.querySelector('#preview').textContent === 'Preview'",
                           timeout=15000)
    check("mic stays off after preview", mic_track(page) is None)
    page.click("#settings-done")
    page.click("#mute")

    # The fake mic asks a question after the switch: that reply must use it.
    asked = time.time()
    page.wait_for_function("() => document.body.dataset.state === 'user'", timeout=40000)
    state(page, "bot")
    state(page, "listening", "muted", timeout=30000)
    audio = page.evaluate(
        """async () => {
          const read = (b) => new Promise((r) => { const f = new FileReader();
            f.onload = () => r(f.result.split(',')[1]); f.readAsDataURL(b); });
          window.__rec.stop(); await new Promise((r) => setTimeout(r, 300));
          const ctx = new AudioContext();
          const buf = await ctx.decodeAudioData(
            await new Blob(window.__chunks.map((c) => c[1])).arrayBuffer());
          const x = new Int16Array(buf.getChannelData(0).map((v) => v * 32767));
          return {rate: buf.sampleRate, pcm: await read(new Blob([x.buffer]))};
        }"""
    )
    pcm = np.frombuffer(base64.b64decode(audio["pcm"]), dtype=np.int16).astype(float) / 32767
    rate = audio["rate"]

    def pitch(samples):
        """Median fundamental frequency of the voiced frames."""
        size, found = int(rate * 0.04), []
        for i in range(0, len(samples) - size, size):
            frame = samples[i : i + size] - samples[i : i + size].mean()
            if np.sqrt((frame**2).mean()) < 0.02:
                continue
            corr = np.correlate(frame, frame, "full")[size - 1 :]
            low, high = int(rate / 350), int(rate / 70)
            lag = low + int(np.argmax(corr[low:high]))
            if corr[lag] > 0.5 * corr[0]:
                found.append(rate / lag)
        return float(np.median(found)) if found else 0.0

    # The default voice is a woman's and the chosen one a man's.
    heard = pitch(pcm)
    check("reply uses the new voice", 0 < heard < 160, f"(pitch {heard:.0f} Hz)")

    page.click("#mute")
    check("mute", state(page, "muted") and mic_track(page) is None)
    page.click("#mute")
    page.wait_for_function("() => window.__pcs.at(-1).getSenders()[0].track?.readyState === 'live'", timeout=5000)
    check("unmute", state(page, "listening", "user") and mic_track(page)["enabled"] is True)

    mark = log.stat().st_size
    page.click("#new-chat")  # leaves the session and starts another
    check("new session, mic off", state(page, "muted", "bot") and mic_track(page) is None)
    time.sleep(3)
    check("server saw the disconnect", "Client disconnected" in log_since(mark))
    check("saved voice used on reconnect", "with voice am_michael" in log_since(mark))
    mark = log.stat().st_size
    page.reload()
    check("reconnects after reload, mic off", state(page, "muted", "bot") and mic_track(page) is None)
    check("voice persisted", "with voice am_michael" in log_since(mark)
          and page.input_value("#voice") == "am_michael")
    check("no console errors", not errors, errors)
    page.set_viewport_size({"width": 360, "height": 700})
    check("fits a phone width",
          page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
    page.set_viewport_size({"width": 1000, "height": 720})
    page.screenshot(path=str(log.parent / "e2e" / "ui.png"))
    time.sleep(0.5)  # the narrow window closed the sidebar, where Settings is
    if not page.is_visible("#settings-open"):
        page.click("#sidebar-toggle")
    page.click("#settings-open")
    page.screenshot(path=str(log.parent / "e2e" / "ui-settings.png"))
    browser.close()

    print("--- blocked microphone, strict autoplay")
    browser = p.chromium.launch(
        channel="chrome",
        args=[*FAKE, "--deny-permission-prompts",
              "--autoplay-policy=document-user-activation-required"],
    )
    context, page, errors = open_page(browser)
    page.goto(url)
    page.wait_for_selector("#mute:not([disabled])")
    page.click("#mute")
    page.wait_for_selector("#notice", state="visible")
    check("explains how to allow it", "blocked" in page.inner_text("#notice-text"))
    state(page, "muted")
    time.sleep(2)
    paused = page.evaluate("document.querySelector('#bot-audio').paused")
    page.click("#title")
    time.sleep(0.5)
    check("audio playing after a click",
          page.evaluate("!document.querySelector('#bot-audio').paused"), f"(paused before: {paused})")
    context.grant_permissions(["microphone"])
    time.sleep(2)
    check("permission alone does not start the mic", mic_track(page) is None)
    page.click("#mute")
    try:
        page.wait_for_function(
            "() => window.__pcs.at(-1)?.getSenders()[0]?.track?.enabled === true", timeout=20000
        )
        started = True
    except Exception:
        started = False
    check("mic starts on the next click", started)
    check("notice cleared", not page.is_visible("#notice"))
    check("no page errors", not errors, errors)

    print("--- factory defaults with the microphone refused")
    context.close()
    context, page, errors = open_page(browser, muted=False)
    page.goto(url)
    page.wait_for_selector("#notice", state="visible", timeout=30000)
    check("it says how to recover, and that typing works",
          "keep typing" in page.inner_text("#notice-text"), page.inner_text("#notice-text"))
    check("still voice mode, muted", page.get_attribute("body", "data-mode") == "voice"
          and page.get_attribute("#mute", "data-mic-state") == "muted")
    page.fill("#input", "Say the word yes.")
    page.wait_for_selector("#send:not([disabled])", timeout=30000)
    page.press("#input", "Enter")
    page.wait_for_selector(".message.assistant p", timeout=60000)
    check("a typed message is answered", True)
    browser.close()

    print("--- unanswered permission prompt")
    browser = p.chromium.launch(channel="chrome", args=FAKE, headless=True)
    context, page, errors = open_page(browser)
    page.add_init_script(
        "navigator.mediaDevices.getUserMedia = () => new Promise(() => {});"
    )
    page.goto(url)
    page.wait_for_selector("#mute:not([disabled])")
    page.click("#mute")
    check("asks for the mic", state(page, "permission", timeout=8000))
    page.click("#new-chat")
    check("can leave while waiting", state(page, "muted") and mic_track(page) is None)
    browser.close()

print(f"{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
