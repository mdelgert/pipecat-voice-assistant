"""Check T3 mode's page: tool modes, waveform, transcript scrolling and Events panel.

Usage: tests/run.sh t3   (needs a T3 mode bot; uses its voice thread)
Takes MIC.wav (the same request at 14 s and 45 s), BOTLOG, URL and the thread file.
With the server's T3_ALLOW_TOOLS on, Developer mode is switched on and the voice
thread creates one empty file in its own folder (removed again).
"""

import json
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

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


def spoken(page):
    return page.locator("#transcript p.user").count()


def said(page):
    return " | ".join(page.locator("#transcript p").all_inner_texts()[-3:])[:300]


def inject(page, text):
    page.evaluate(RECEIVE, ["user-transcription",
                            {"text": text, "final": True, "user_id": "", "timestamp": ""}])


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", args=FAKE)
    context = browser.new_context(permissions=["microphone"], viewport={"width": 1000, "height": 800})
    page = context.new_page()
    errors = []
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.add_init_script(HOOK)
    page.goto(url)
    check("connects in Chat mode", confirmed(page, "chat"), page.inner_text("#mode-status"))
    remove_probes()
    check("tool rules in place", rules())
    allowed = page.is_enabled("#mode-developer")

    check("events panel hidden by default", page.is_hidden("#events"))

    # Mute before the first spoken request is due, and stay muted past it.
    page.click("#mute")
    page.wait_for_timeout(1000)
    first = mic(page)
    page.wait_for_timeout(16000)
    later = mic(page)
    check("mute releases the microphone", first["live"] == 0 and not first["sending"], str(first))
    check("no audio sent while muted", later["packets"] == first["packets"], f"{first} {later}")
    check("speech while muted is not heard", spoken(page) == 0, said(page))
    blobs, tallest, colour = page.evaluate(WAVE)
    check("waveform is three dots when idle", blobs == 3 and tallest <= 32,
          f"({blobs}, {tallest}px, {colour})")
    check("muted state shown", page.get_attribute("#mute", "aria-pressed") == "true"
          and "Muted" in page.inner_text("#status")
          and page.inner_text("#connection") == "Connected")
    before = spoken(page)
    page.click("#mute")  # the fake microphone starts over, so the request comes again
    page.wait_for_timeout(1500)
    back = mic(page)
    check("unmute sends again", back["live"] == 1 and back["sending"]
          and back["packets"] > later["packets"], str(back))

    # Spoken request in Chat mode, with the Events drawer opened and closed meanwhile.
    wait(page, "n => document.querySelectorAll('#transcript p.user').length > n", 30000, before)
    page.click("#events-open")
    check("events panel opens", page.is_visible("#events"))
    drawer = page.locator("#events").bounding_box()
    check("drawer is full width, a third of the height",
          drawer["width"] == 1000 and 240 <= drawer["height"] <= 290
          and abs(drawer["y"] + drawer["height"] - 800) < 2, str(drawer))
    page.click("#diagnostics summary")
    info = page.inner_text("#diagnostics")
    check("diagnostics in the drawer",
          all(w in info for w in ("Connection", "Microphone device", "Transport", "Tool mode")), info)
    page.screenshot(path=str(log.parent / "t3-drawer.png"))
    page.click("#diagnostics summary")
    page.fill("#events-filter", "t3")
    page.click("#events-open")
    page.click("#events-open")
    check("chat: voice request answered", speech_answered(page, before), said(page))
    check("chat: tool denied", not probes(), said(page))
    rows = page.locator("#events-list > div").all_inner_texts()
    check("filter shows only matches", rows and all("t3" in r.lower() for r in rows), str(len(rows)))
    page.fill("#events-filter", "")
    text = page.inner_text("#events-list")
    wanted = ["t3 send", "t3 run", "first text from T3", "transcription", "bot started speaking",
              "tool mode"]
    check("streaming, timing and mode events listed", all(w in text for w in wanted),
          str([w for w in wanted if w not in text]))
    check("no speech content in events", "probe" not in text.lower())
    page.click("#events-pause")
    count = page.locator("#events-list > div").count()
    inject(page, "while paused")
    check("pause freezes the list", page.locator("#events-list > div").count() == count)
    page.click("#events-pause")
    check("resume catches up", page.locator("#events-list > div").count() > count)
    page.evaluate(RECEIVE, ["server-message", {"type": "t3-event", "name": "redaction test",
                  "data": {"token": "hunter2", "note": "Bearer abc.def wsTicket=zzz123"}}])
    text = page.inner_text("#events-list")
    check("secrets redacted", "redaction test" in text
          and not any(s in text for s in ("hunter2", "abc.def", "zzz123")))
    for i in range(600):
        page.evaluate(RECEIVE, ["server-message", {"type": "t3-event", "name": f"flood {i}"}])
    check("events bounded", page.locator("#events-list > div").count() == 500)
    page.click("#events-clear")
    check("clear empties", page.locator("#events-list > div").count() == 0)
    page.click("#events-open")
    check("events panel closes", page.is_hidden("#events"))

    # Typed text, then Stop speaking.
    before = spoken(page)
    page.fill("#text", "Tell me a story of about ten sentences about a lighthouse.")
    page.press("#text", "Enter")
    check("typed message shown", spoken(page) == before + 1 and page.input_value("#text") == "")
    check("typed message is spoken back",
          wait(page, "() => document.body.dataset.state === 'bot'", 30000))
    check("waveform animates during speech", wait(page, f"() => ({WAVE})()[1] > 60", 20000))
    page.wait_for_timeout(1500)
    page.screenshot(path=str(log.parent / "t3-speaking.png"))
    mark = log.stat().st_size
    page.click("#stop")
    page.wait_for_timeout(2500)
    quiet = page.evaluate(WAVE)[1] <= 32
    check("stop speaking silences the bot",
          quiet and page.evaluate("document.body.dataset.state") != "bot", said(page))

    # Scrolling.
    box = page.locator("#transcript")
    for i in range(25):
        inject(page, f"filler line {i}")
    check("follows new messages at the bottom", box.evaluate(GAP) < 2)
    page.click("#events-open")
    page.wait_for_timeout(300)
    check("stays at the bottom when the drawer opens", box.evaluate(GAP) < 2)
    page.click("#events-open")
    box.evaluate("b => b.scrollTop = 0")
    inject(page, "another")
    check("stays put when scrolled up", box.evaluate("b => b.scrollTop") == 0)
    box.evaluate("b => b.scrollTop = b.scrollHeight - b.clientHeight - 20")
    inject(page, "near the bottom")
    check("follows again when near the bottom", box.evaluate(GAP) < 2)
    labels = page.locator("#transcript .role").all_inner_texts()
    check("labels and timestamps", {"user", "assistant"} <= set(labels)
          and page.locator("#transcript time").count() == len(labels))

    if not allowed:
        mark = log.stat().st_size
        page.evaluate(SEND, {"mode": "developer", "confirmed": True})
        page.wait_for_timeout(5000)
        check("server refuses Developer without T3_ALLOW_TOOLS",
              "developer mode is disabled" in log.read_bytes()[mark:].decode(errors="replace")
              and confirmed(page, "chat") and rules())
    else:
        page.evaluate(SEND, {"mode": "developer"})
        page.wait_for_timeout(3000)
        check("server needs the confirmation", confirmed(page, "chat", 1000) and rules())
        page.click("#mode-developer")
        check("asks for confirmation", page.is_visible("#developer-confirm"))
        page.click("#developer-confirm button[value=cancel]")
        page.wait_for_timeout(1500)
        check("cancel keeps Chat", confirmed(page, "chat", 1000) and rules())
        page.click("#mode-developer")
        page.keyboard.press("Escape")
        page.wait_for_timeout(1500)
        check("escape keeps Chat", confirmed(page, "chat", 1000) and rules())
        before = spoken(page)
        page.click("#mode-developer")
        page.click("#developer-confirm button[value=ok]")
        check("Developer confirmed", confirmed(page, "developer") and not rules(),
              page.inner_text("#mode-status"))
        check("developer: voice request answered", speech_answered(page, before), said(page))
        check("developer: tool ran", bool(probes()), said(page))
        page.screenshot(path=str(log.parent / "t3-developer.png"))
        remove_probes()

        page.reload()  # the fake microphone starts over: the request comes again
        check("reload returns to Chat", confirmed(page, "chat") and rules())
        check("speech begins", wait(page, "() => document.body.dataset.state === 'user'", 30000))
        page.wait_for_timeout(800)
        page.click("#mute")  # mid-sentence
        page.wait_for_timeout(8000)
        check("pending speech is discarded", spoken(page) == 0, said(page))
        page.click("#mute")
        check("chat again: voice request answered", speech_answered(page, 0), said(page))
        check("chat again: tool denied", not probes(), said(page))

        page.click("#mode-developer")
        page.click("#developer-confirm button[value=ok]")
        check("Developer again", confirmed(page, "developer"))
        page.click("#end")
        deadline = time.time() + 15
        while not rules() and time.time() < deadline:
            time.sleep(0.2)
        check("disconnect returns to Chat", rules())
        page.click("#end")
        check("reconnect starts in Chat", confirmed(page, "chat"))

    page.screenshot(path=str(log.parent / "t3-chat.png"))
    for width, height in [(360, 640), (1000, 420)]:
        page.set_viewport_size({"width": width, "height": height})
        page.click("#events-open")
        page.wait_for_timeout(300)
        fits = page.evaluate("""() => {
          const main = document.querySelector('main').getBoundingClientRect();
          const events = document.querySelector('#events').getBoundingClientRect();
          return document.documentElement.scrollWidth <= innerWidth
            && events.top >= main.bottom - 1;
        }""")
        check(f"no clipping or overlap at {width}x{height}", fits)
        page.screenshot(path=str(log.parent / f"t3-{width}x{height}.png"))
        page.click("#events-open")
    check("no console errors", not errors, str(errors))
    browser.close()

print(f"{len(failures)} failed")
sys.exit(bool(failures))
