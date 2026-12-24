"""The microphone is off unless the user clicked Start talking, whatever else happens.

Usage: tests/run.sh mic   (starts and stops its own bot on $PORT, in either mode)
Uses a silent fake microphone, a short idle timeout and a stand-in hyprctl, so the
real screen is never locked. In T3 mode use a throwaway T3_STATE_DIR.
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
T3 = os.environ.get("VOICE_MODE") == "t3"
silence = lock.with_name("silence.wav")
failures = []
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
    return wait(page, "() => document.querySelector('#connection').textContent === 'Connected' "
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
        page.click("#end")
        check("Disconnect releases the mic within a second", off(page), str(mic(page)))
        calls = mic(page)["calls"]
        page.click("#end")
        connected(page)
        page.wait_for_timeout(2000)
        check("Connect again: mic stays off", off(page) and mic(page)["calls"] == calls, str(mic(page)))

        start(page)
        page.click("#settings-open" if not T3 else "#settings-under")
        page.click("#preview")
        check("a voice preview turns the mic off", off(page))
        wait(page, "() => document.querySelector('#preview').textContent === 'Preview'", 20000)
        page.wait_for_timeout(1000)
        check("and leaves it off", off(page))
        page.click("#settings .done")

        start(page)
        calls = mic(page)["calls"]
        page.evaluate("window.__tracks.at(-1).dispatchEvent(new Event('ended'))")
        page.wait_for_timeout(1500)
        now = mic(page)
        check("a lost device is not replaced unasked", now["calls"] == calls and now["mic"] == "off"
              and not now["sending"] and "disconnected" in page.inner_text("#notice-text"), str(now))
        page.evaluate("window.__tracks.forEach((t) => t.stop())")

        pinned = None
        if T3:
            from t3_thread import Thread

            pinned = Thread("Voice mic test")
            page.click("#settings-under")
            page.wait_for_function(
                "v => [...document.querySelectorAll('#attachment option')].some(o => o.value === v)",
                arg=pinned.id)
            page.select_option("#attachment", pinned.id)
            page.click("#target-confirm button[value=ok]")
            page.click("#settings .done")
            check("attached and confirmed", wait(page, "() => document.body.dataset.target === "
                  "'pinned' && document.querySelector('#unconfirmed').hidden"))

        def reconfirm(name):
            if not T3:
                return
            check(f"{name}: confirmation is asked again",
                  wait(page, "() => !document.querySelector('#unconfirmed').hidden", 10000))
            page.click("#confirm-target")
            page.click("#target-confirm button[value=ok]")
            wait(page, "() => document.querySelector('#unconfirmed').hidden")

        start(page)
        began = time.time()
        check("idle turns the mic off", off(page, (IDLE + 8) * 1000),
              f"after {time.time() - began:.0f}s of {IDLE}")
        check("and says why", "quiet" in page.inner_text("#status"), page.inner_text("#status"))
        reconfirm("after idle")

        start(page)
        lock.touch()
        check("locking the screen turns the mic off", off(page, 6000), str(mic(page)))
        check("and says why", "locked" in page.inner_text("#status"))
        reconfirm("after a lock")  # confirming is a click; speech still needs the mic
        page.click("#mute")
        page.wait_for_timeout(2000)
        check("no Start talking while locked", off(page), str(mic(page)))
        lock.unlink()
        page.wait_for_timeout(3000)
        check("unlocking does not turn it on", off(page))

        page.reload()
        connected(page)
        reconfirm("after a reload")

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

        denied = browser.new_context()
        fresh = denied.new_page()
        fresh.add_init_script(HOOK)
        fresh.goto(url)
        connected(fresh)
        denied.grant_permissions(["microphone"])
        fresh.wait_for_timeout(3000)
        check("granting permission later does not start the mic", mic(fresh)["calls"] == 0)
        check("no page errors", not errors, str(errors))
        if pinned:
            pinned.archive()
            pinned.close()
        browser.close()
finally:
    lock.unlink(missing_ok=True)
    bot("stop")
    if T3:  # don't leave the next test attached to the archived thread
        (Path(os.environ["T3_STATE_DIR"]) / "t3-attachment.json").unlink(missing_ok=True)

print(f"{len(failures)} failed")
sys.exit(bool(failures))
