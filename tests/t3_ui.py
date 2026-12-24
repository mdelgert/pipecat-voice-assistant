"""Check T3 mode's screen: waveform, mute, modes, pinning and unavailable threads.

Usage: tests/run.sh t3   (needs a T3 mode bot; restarts it once)
Takes MIC.wav (the same request at 14 s and 45 s), BOTLOG, URL and the thread file.
Run it against a throwaway T3_STATE_DIR: it starts a fresh voice thread. With
T3_ALLOW_TOOLS=1 it also switches Developer on and creates a file there.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright
from t3_thread import Thread

wav, log, url, thread_file = sys.argv[1:5]
log = Path(log)
FAKE = [
    "--use-fake-ui-for-media-stream",
    "--use-fake-device-for-media-stream",
    f"--use-file-for-fake-audio-capture={Path(wav).resolve()}%noloop",
    "--autoplay-policy=no-user-gesture-required",
]
failures = []
HOOK = """
(() => {
  const make = RTCPeerConnection.prototype.createDataChannel;
  RTCPeerConnection.prototype.createDataChannel = function (...args) {
    window.__pc = this;
    return (window.__dc = make.apply(this, args));
  };
  window.__mics = [];
  const open = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  navigator.mediaDevices.getUserMedia = async (c) => {
    const stream = await open(c);
    window.__mics.push(...stream.getAudioTracks());
    return stream;
  };
})();
"""
# Pretend the server sent an RTVI message, or send one the page never would.
RECEIVE = """([type, data]) => window.__dc.dispatchEvent(new MessageEvent('message',
  {data: JSON.stringify({label: 'rtvi-ai', type, data})}))"""
SEND = """(d) => window.__dc.send(JSON.stringify(
  {label: 'rtvi-ai', type: 'client-message', id: 'test', data: {t: 'set-mode', d}}))"""
# Runs of purple along the middle row of the canvas, and the tallest column.
WAVE = """() => {
  const c = document.querySelector('#wave');
  const {data, width, height} = c.getContext('2d').getImageData(0, 0, c.width, c.height);
  const on = (x, y) => data[(y * width + x) * 4 + 3] > 128;
  let blobs = 0, tallest = 0;
  for (let x = 0; x < width; x++) {
    if (on(x, height / 2) && !(x && on(x - 1, height / 2))) blobs++;
    let run = 0;
    for (let y = 0; y < height; y++) run += on(x, y) ? 1 : 0;
    tallest = Math.max(tallest, run);
  }
  return [blobs, tallest, getComputedStyle(c).color];
}"""
GAP = "(b) => b.scrollHeight - b.scrollTop - b.clientHeight"


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}")
    if not ok:
        failures.append(name)


def wait(page, script, timeout=20000, arg=None):
    try:
        page.wait_for_function(script, arg=arg, timeout=timeout)
        return True
    except Exception:
        return False


def confirmed(page, mode, timeout=30000):
    return wait(page, "m => document.body.dataset.tools === m", timeout, mode)


def attached(page, target, timeout=30000):
    return wait(page, "t => document.body.dataset.target === t", timeout, target)


def state(page):
    return page.evaluate("document.body.dataset.state")


def quiet(page, timeout=90000):
    """The reply has finished playing."""
    idle = "['listening', 'muted'].includes(document.body.dataset.state)"
    wait(page, f"() => !({idle})", 15000)
    ok = wait(page, f"() => {idle}", timeout)
    page.wait_for_timeout(3000)
    return ok and wait(page, f"() => {idle}", timeout)


def type_text(page, text):
    """The screen has no text box; speak for the user through the data channel."""
    page.evaluate("""(content) => window.__dc.send(JSON.stringify({label: 'rtvi-ai',
      type: 'send-text', id: 'test', data: {content, options: {run_immediately: true}}}))""", text)


def events(page):
    """The Events log, read from Settings > Diagnostics."""
    page.click("#settings-under")
    page.click("#diagnostics-settings > summary")
    page.wait_for_timeout(300)
    text = page.inner_text("#events-list")
    page.click("#diagnostics-settings > summary")
    page.click("#settings .done")
    return text


def choose(page, value, answer="ok"):
    page.click("#settings-under")
    wait(page, "v => [...document.querySelectorAll('#attachment option')].some(o => o.value === v)",
         arg=value)
    page.select_option("#attachment", value)
    if value:
        page.click(f"#target-confirm button[value={answer}]")
    page.wait_for_timeout(500)
    page.click("#settings .done")


def folder():
    return Path(json.loads(Path(thread_file).read_text())["folder"])


def rules():
    return (folder() / ".claude" / "settings.json").is_file()


def speech_answered(page, before, timeout=60000):
    """A new request was heard, and the reply to it has finished."""
    ok = wait(page, "n => document.querySelectorAll('#transcript p.user').length > n",
              timeout, before)
    ok = ok and wait(page, "() => document.querySelector('#transcript p:last-of-type') && "
                     "document.querySelector('#transcript article:last-child p').className === 'bot'"
                     " && document.body.dataset.state === 'listening'", timeout)
    page.wait_for_timeout(3000)
    return ok and wait(page, "() => document.body.dataset.state === 'listening'", timeout)


def mic(page):
    """Live capture tracks, the track being sent, and audio packets sent so far."""
    return page.evaluate("""async () => {
      let packets = 0;
      for (const s of (await window.__pc.getStats()).values())
        if (s.type === 'outbound-rtp' && s.kind === 'audio') packets += s.packetsSent;
      return {live: window.__mics.filter((t) => t.readyState === 'live').length,
              sending: window.__pc.getSenders()[0].track?.readyState === 'live', packets};
    }""")


def probes():
    """The file the request creates; Whisper may capitalize the name."""
    return [f for f in folder().iterdir() if f.name.lower() == "probe"]


def remove_probes():
    for f in probes():
        f.unlink()


def shown(page, *ids):
    return [i for i in ids if page.is_visible(f"#{i}")]


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", args=FAKE)
    context = browser.new_context(permissions=["microphone"], viewport={"width": 1000, "height": 800})
    page = context.new_page()
    errors = []
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(HOOK)
    page.goto(url)
    check("connects to the dedicated thread in Chat",
          confirmed(page, "chat") and attached(page, "dedicated"), page.inner_text("#target"))
    remove_probes()
    check("tool rules in place", rules())
    allowed = os.environ.get("T3_ALLOW_TOOLS") == "1"
    parts = ("title", "connection", "target", "wave", "status", "mute", "end", "settings-under")
    check("main screen shows its parts", shown(page, *parts) == list(parts), str(shown(page, *parts)))
    gone = shown(page, "transcript", "text", "send", "stop", "events", "events-open", "modes")
    check("no transcript, text box or drawer", not gone, str(gone))
    check("labels", page.inner_text("#end") == "Disconnect" and page.inner_text("#mute") == "Start talking"
          and page.inner_text("#target") == "Dedicated · Chat (no tools)")

    # Nothing is captured until Start talking, past where the first request would be.
    page.wait_for_timeout(1000)
    first = mic(page)
    page.wait_for_timeout(16000)
    later = mic(page)
    check("the mic is off on load", first["live"] == 0 and not first["sending"], str(first))
    check("no audio sent while muted", later["packets"] == first["packets"], f"{first} {later}")
    blobs, tallest, _ = page.evaluate(WAVE)
    check("waveform is three dots when idle", blobs == 3 and tallest <= 32, f"({blobs}, {tallest}px)")
    check("speech while muted is not heard", "transcription" not in events(page))
    page.click("#mute")  # the fake microphone starts over, so the request comes again
    check("waveform animates during speech",
          wait(page, f"() => ({WAVE})()[1] > 60 && document.body.dataset.state === 'bot'", 60000))
    quiet(page)
    check("chat: voice request heard and tool denied", "transcription" in events(page)
          and not probes())
    check("no transcript is built", page.locator("#transcript article").count() == 0)

    type_text(page, "Tell me a story of about sixty sentences about a lighthouse.")
    wait(page, "() => document.body.dataset.state === 'bot'", 30000)
    page.wait_for_timeout(1500)
    page.screenshot(path=str(log.parent / "t3-speaking.png"))
    page.click("#wave-button")
    page.wait_for_timeout(1000)
    mark = log.stat().st_size
    page.wait_for_timeout(5000)
    said = "Generating TTS" in log.read_bytes()[mark:].decode(errors="replace")
    check("tapping the waveform stops the reply for good",
          not said and state(page) != "bot" and page.evaluate(WAVE)[1] <= 32)

    if allowed:
        page.click("#settings-under")
        page.click("#mode-developer")
        page.click("#developer-confirm button[value=ok]")
        check("Developer confirmed", confirmed(page, "developer") and not rules()
              and "Developer" in page.inner_text("#target"))
        page.screenshot(path=str(log.parent / "t3-settings.png"))
        page.click("#settings .done")
        type_text(page, "Please create an empty file named probe in your current folder.")
        quiet(page)
        check("developer: tool ran", bool(probes()))
        remove_probes()
        page.click("#end")
        page.click("#end")
        check("Disconnect and Connect return to Chat", confirmed(page, "chat") and rules())
    else:
        page.evaluate(SEND, {"mode": "developer", "confirmed": True})
        page.wait_for_timeout(5000)
        check("server refuses Developer without T3_ALLOW_TOOLS", confirmed(page, "chat") and rules())

    # ---------- another thread ----------
    other = Thread()
    dedicated = folder()
    before = (dedicated / ".claude" / "settings.json").read_text()
    try:
        page.click("#mute")  # keep the fake microphone out of the steps below
        page.evaluate("""(id) => window.__dc.send(JSON.stringify({label: 'rtvi-ai',
          type: 'client-message', id: 'test', data: {t: 'set-target', d: {threadId: id}}}))""",
                      other.id)
        page.wait_for_timeout(3000)
        check("server needs the confirmation to attach", attached(page, "dedicated", 2000))
        choose(page, other.id, "cancel")
        check("cancel stays on the dedicated thread", attached(page, "dedicated", 2000))
        choose(page, other.id)
        check("pinned after confirming", attached(page, "pinned")
              and page.inner_text("#target") == "Pinned · May have full access"
              and "Voice pin test" in page.inner_text("#title"), page.inner_text("#target"))
        page.screenshot(path=str(log.parent / "t3-pinned.png"))
        page.click("#settings-under")
        check("no Chat or Developer for a pinned thread",
              page.is_hidden("#modes") and page.is_hidden("#mode-status")
              and "full access" in page.inner_text("#mode-hint"))
        page.click("#settings .done")
        page.evaluate(SEND, {"mode": "developer", "confirmed": True})
        page.wait_for_timeout(3000)
        check("server refuses a mode change while pinned", attached(page, "pinned", 2000))

        type_text(page, "Reply with just the word hello.")
        quiet(page)
        check("speech goes to the pinned thread", other.said() == ["Reply with just the word hello."],
              str(other.said()))
        page.click("#end")
        page.click("#end")
        check("reconnecting keeps the attachment but asks again", attached(page, "pinned")
              and wait(page, "() => !document.querySelector('#unconfirmed').hidden"))
        page.click("#confirm-target")
        page.click("#target-confirm button[value=ok]")
        wait(page, "() => document.querySelector('#unconfirmed').hidden")

        type_text(page, "Tell me a story of about sixty sentences about a lighthouse.")
        wait(page, "() => document.body.dataset.state === 'bot'", 30000)
        running = other.runs()[-1]
        choose(page, "")
        check("switched while the old turn was still running", running == "running"
              and other.runs()[-1] == "running", f"{running} {other.runs()[-1]}")
        check("back on the dedicated thread", attached(page, "dedicated") and confirmed(page, "chat"))
        page.wait_for_timeout(2500)
        check("old audio stops on switching", state(page) != "bot" and page.evaluate(WAVE)[1] <= 32)
        deadline = time.time() + 120
        while other.runs()[-1] not in ("completed", "interrupted", "failed") and time.time() < deadline:
            time.sleep(1)
        check("the old turn finishes by itself", other.runs()[-1] == "completed", str(other.runs()))

        config = other.folder / ".claude"
        check("nothing written to the pinned thread's folder", not config.exists(), str(config))
        detached = [s["status"] for s in other.projection()["providerSessions"]
                    if s["status"] == "detached"]
        check("its session is never detached", not detached)
        check("dedicated rules untouched",
              (dedicated / ".claude" / "settings.json").read_text() == before)

        choose(page, other.id)
        attached(page, "pinned")
        type_text(page, "Tell me another story of about sixty sentences, about a ferry.")
        wait(page, "() => document.body.dataset.state === 'bot'", 30000)
        running = other.runs()[-1]
        env = dict(os.environ, VOICE_MODE="t3")
        page.close()
        deadline = time.time() + 120
        while other.runs()[-1] == "running" and time.time() < deadline:
            time.sleep(1)
        check("closing the page leaves a pinned turn running",
              running == "running" and other.runs()[-1] == "completed", f"{running} {other.runs()[-1]}")
        subprocess.run(["./stop.sh"], check=True, env=env, capture_output=True)
        subprocess.run(["./start.sh"], check=True, env=env, capture_output=True, timeout=600)
        page = context.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script(HOOK)
        page.goto(url)
        check("after a restart: still attached, not yet confirmed", attached(page, "pinned", 60000)
              and page.is_visible("#unconfirmed"))
        page.wait_for_timeout(4000)
        sent = len(other.said())
        type_text(page, "This must not arrive.")
        quiet(page)
        check("nothing is sent before confirming", len(other.said()) == sent)
        page.click("#confirm-target")
        page.click("#target-confirm button[value=ok]")
        check("confirming clears the warning",
              wait(page, "() => document.querySelector('#unconfirmed').hidden"))

        other.archive()
        check("archived: conversation unavailable",
              wait(page, "() => !document.querySelector('#unavailable').hidden", 20000)
              and page.inner_text("#target") == "Conversation unavailable")
        page.screenshot(path=str(log.parent / "t3-unavailable.png"))
        type_text(page, "This must not arrive either.")
        quiet(page)
        check("nothing is sent to it, nor anywhere else", len(other.said()) == sent
              and attached(page, "pinned", 2000))
        page.click("#attach-elsewhere")
        check("Attach elsewhere opens Settings", page.is_visible("#settings"))
        page.click("#settings .done")
        old = folder()
        page.click("#start-fresh")
        check("Start fresh gives a new dedicated thread in Chat", attached(page, "dedicated", 90000)
              and confirmed(page, "chat", 90000) and folder() != old and rules())
    finally:
        other.close()

    for width, height in [(360, 640), (1000, 420)]:
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(300)
        fits = page.evaluate("""() => document.documentElement.scrollWidth <= innerWidth &&
          [...document.querySelectorAll('#title, #target, #wave, #mute, #end, #settings-under')]
          .every((e) => { const r = e.getBoundingClientRect();
            return r.top >= 0 && r.bottom <= innerHeight && r.left >= 0 && r.right <= innerWidth; })""")
        check(f"nothing clipped at {width}x{height}", fits)
        page.screenshot(path=str(log.parent / f"t3-{width}x{height}.png"))
    check("no console errors", not errors, str(errors))
    browser.close()

print(f"{len(failures)} failed")
sys.exit(bool(failures))
