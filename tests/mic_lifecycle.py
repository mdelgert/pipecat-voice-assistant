"""The microphone is off unless the user clicked Start talking, whatever else happens.

Usage: tests/run.sh mic   (starts and stops its own bot on $PORT)
Uses a silent fake microphone, a short idle timeout and a stand-in hyprctl, so the
real screen is never locked.
"""

import os
import subprocess
import sys
import time
import wave
from pathlib import Path

from playwright.sync_api import sync_playwright

url = sys.argv[1]
lock = Path(os.environ["FAKE_LOCK"])
IDLE = int(os.environ["VOICE_IDLE_SECONDS"])
silence = lock.with_name("silence.wav")
failures = []
# Voice mode with the microphone muted at the start; the factory default is tested apart.
MUTED = """try { if (!localStorage.getItem('voice-assistant.start-muted'))
  localStorage.setItem('voice-assistant.start-muted', 'on'); } catch {}"""
# Count every request for the microphone and keep every track it hands out.
HOOK = """
(() => {
  window.__calls = 0;
  window.__tracks = [];
  const devices = navigator.mediaDevices;
  if (!devices) return;  // about:blank
  const open = devices.getUserMedia.bind(devices);
  devices.getUserMedia = async (c) => {
    window.__calls++;
    const stream = await open(c);
    window.__tracks.push(...stream.getAudioTracks());
    return stream;
  };
  const Native = window.RTCPeerConnection;
  window.RTCPeerConnection = class extends Native {
    constructor(...a) { super(...a); window.__pc = this; }
  };
})();
"""


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}", flush=True)
    if not ok:
        failures.append(name)


def wait(page, script, timeout=20000):
    try:
        page.wait_for_function(script, timeout=timeout)
        return True
    except Exception:
        return False


def mic(page):
    return page.evaluate("""() => ({calls: window.__calls,
      live: window.__tracks.filter((t) => t.readyState === 'live').length,
      state: document.body.dataset.state, mic: document.body.dataset.mic,
      sending: window.__pc?.getSenders()[0]?.track?.readyState === 'live'})""")


def connected(page):
    return wait(page, "() => document.body.dataset.phase === 'ready' "
                "&& !document.querySelector('#mute').disabled", 60000)


def off(page, timeout=1000):
    """No live track, nothing being sent, and the page says so."""
    return wait(page, """() => !window.__tracks.some((t) => t.readyState === 'live')
      && window.__pc?.getSenders()[0]?.track?.readyState !== 'live'
      && document.body.dataset.mic === 'off'""", timeout)


def untouched(name, page, settle=3000):
    """A fresh page: connected, and it has never asked for the microphone."""
    ok = connected(page)
    page.wait_for_timeout(settle)
    now = mic(page)
    check(name, ok and now["calls"] == 0 and now["live"] == 0 and not now["sending"]
          and now["mic"] == "off", str(now))


def start(page):
    page.click("#mute")
    return wait(page, "() => window.__tracks.some((t) => t.readyState === 'live')", 5000)


def bot(command):
    subprocess.run([f"./{command}.sh"], check=True, capture_output=True, timeout=600)


with wave.open(str(silence), "wb") as file:
    file.setparams((1, 2, 16000, 0, "NONE", ""))
    file.writeframes(bytes(2 * 16000 * 120))
lock.unlink(missing_ok=True)
bot("stop")
bot("start")
errors = []
try:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", args=[
            "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={silence}",
            "--autoplay-policy=no-user-gesture-required"])
        context = browser.new_context(permissions=["microphone"])
        context.add_init_script(MUTED)

        def open_page():
            page = context.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script(HOOK)
            page.goto(url)
            return page

        page = open_page()
        untouched("load: no microphone request", page)
        page.reload()
        untouched("reload: no microphone request", page)

        check("Start talking opens the mic", start(page) and mic(page)["calls"] == 1)
        page.reload()
        untouched("reload while talking: mic stays off", page)

        start(page)
        page.goto("about:blank")
        page.go_back()
        untouched("Back to the page: mic stays off", page)

        start(page)
        page.click("#mute")
        check("Mute releases the mic within a second", off(page), str(mic(page)))

        start(page)
        calls = mic(page)["calls"]
        page.click("#new-chat")
        check("leaving the session releases the mic within a second", off(page), str(mic(page)))
        connected(page)
        page.wait_for_timeout(2000)
        check("the next session: mic stays off", off(page) and mic(page)["calls"] == calls, str(mic(page)))

        start(page)
        page.click("#settings-open")
        page.click("#preview")
        check("a voice preview turns the mic off", off(page))
        wait(page, "() => document.querySelector('#preview').textContent === 'Preview'", 20000)
        page.wait_for_timeout(1000)
        check("and leaves it off", off(page))
        page.click("#settings-done")

        start(page)
        calls = mic(page)["calls"]
        page.evaluate("window.__tracks.at(-1).dispatchEvent(new Event('ended'))")
        page.wait_for_timeout(1500)
        now = mic(page)
        check("a lost device is not replaced unasked", now["calls"] == calls and now["mic"] == "off"
              and not now["sending"] and "disconnected" in page.inner_text("#notice-text"), str(now))
        page.evaluate("window.__tracks.forEach((t) => t.stop())")

        start(page)
        began = time.time()
        check("idle turns the mic off", off(page, (IDLE + 8) * 1000),
              f"after {time.time() - began:.0f}s of {IDLE}")
        check("and says why", "quiet" in page.inner_text("#status"), page.inner_text("#status"))

        start(page)
        lock.touch()
        check("locking the screen turns the mic off", off(page, 6000), str(mic(page)))
        check("and says why", "locked" in page.inner_text("#status"))
        page.click("#mute")
        page.wait_for_timeout(2000)
        check("no Start talking while locked", off(page), str(mic(page)))
        lock.unlink()
        page.wait_for_timeout(3000)
        check("unlocking does not turn it on", off(page))

        page.reload()
        connected(page)

        second = open_page()
        connected(second)
        start(page) if not page.is_disabled("#mute") else None
        check("a newer page ends the older one's session", off(page, 10000)
              and wait(page, "() => document.body.dataset.state === 'ended'", 15000), str(mic(page)))
        page.wait_for_timeout(5000)
        check("and the older one stays out", mic(page)["state"] == "ended"
              and mic(second)["state"] != "ended", f"{mic(page)} {mic(second)}")
        page.close()
        page = second

        start(page)
        calls = mic(page)["calls"]
        bot("stop")
        check("backend stopped: mic released", off(page, 40000), str(mic(page)))
        bot("start")
        page.wait_for_timeout(5000)
        check("backend restarted: no microphone request", off(page) and mic(page)["calls"] == calls,
              str(mic(page)))
        page.click("#reconnect")
        connected(page)
        page.wait_for_timeout(2000)
        check("Reconnect leaves the mic off", off(page) and mic(page)["calls"] == calls, str(mic(page)))

        def fresh_browser(before=""):
            other = browser.new_context(permissions=["microphone"])
            if before:  # what an earlier release left behind, set once
                other.add_init_script(f"if (!sessionStorage.seeded) {{ sessionStorage.seeded = 1; {before} }}")
            tab = other.new_page()
            tab.add_init_script(HOOK)
            tab.on("pageerror", lambda e: errors.append(str(e)))
            tab.goto(url)
            connected(tab)
            return other, tab

        other, tab = fresh_browser()
        check("a new browser starts in voice mode, listening",
              wait(tab, "() => window.__tracks.some((t) => t.readyState === 'live')", 10000)
              and tab.get_attribute("body", "data-mode") == "voice"
              and tab.get_attribute("#mute", "data-mic-state") == "listening")
        tab.reload()
        check("and still does on the next visit",
              wait(tab, "() => window.__tracks.some((t) => t.readyState === 'live')", 30000))
        tab.click("#mute")
        tab.click("#new-chat")
        check("a new chat starts as the settings say",
              wait(tab, "() => window.__tracks.some((t) => t.readyState === 'live')", 30000))
        other.close()
        for before, listens, name in [
            ("localStorage.setItem('voice-assistant.sidebar', 'open')", False,
             "someone who never asked for the mic at start stays muted"),
            ("localStorage.setItem('voice-assistant.mic-start', 'on')", True,
             "someone who did still starts listening"),
        ]:
            other, tab = fresh_browser(before)
            tab.wait_for_timeout(3000)
            check(name, (mic(tab)["live"] == 1) == listens, str(mic(tab)))
            other.close()

        denied = browser.new_context()
        denied.add_init_script(MUTED)
        fresh = denied.new_page()
        fresh.add_init_script(HOOK)
        fresh.goto(url)
        connected(fresh)
        denied.grant_permissions(["microphone"])
        fresh.wait_for_timeout(3000)
        check("granting permission later does not start the mic", mic(fresh)["calls"] == 0)
        check("no page errors", not errors, str(errors))
        browser.close()
finally:
    lock.unlink(missing_ok=True)
    bot("stop")

print(f"{len(failures)} failed")
sys.exit(bool(failures))
