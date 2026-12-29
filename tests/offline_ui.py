"""Voice and typing with no network connected, and with a cable that comes and goes.

Usage: tests/run.sh offline   (each part in a network namespace of its own: this computer's
network is not touched). Uses the real Whisper and page, and a fake model.
"""

import json
import shlex
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

part, wav, url, config = sys.argv[1], Path(sys.argv[2]).resolve(), sys.argv[3], Path(sys.argv[4])
ROOT = Path(__file__).resolve().parent.parent
CLOCK = json.loads((ROOT / "mcp.example.json").read_text())["mcpServers"]["time"]
failures = []
HOOK = """(() => {
  const Native = window.RTCPeerConnection;
  window.RTCPeerConnection = class extends Native {
    constructor(...a) { super(...a); (window.__pcs ??= []).push(this); }
  };
  try { if (!localStorage.getItem('voice-assistant.start-muted'))
    localStorage.setItem('voice-assistant.start-muted', 'on'); } catch {}
})();"""


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}", flush=True)
    if not ok:
        failures.append(name)


def ip(command):
    subprocess.run(["ip", *shlex.split(command)], check=True)


def always_up(on):
    """The native install's address: the commands of its own service file."""
    unit = (ROOT / "scripts/pipecat-voice-offline.service").read_text()
    for line in unit.splitlines():
        if line.startswith("ExecStart=" if on else "ExecStop="):
            subprocess.run(shlex.split(line.partition("=")[2]), check=True)


def cable(plugged):
    if plugged:
        ip("link set lanpeer up")
        ip("address replace 192.168.77.10/24 dev eth0")
    else:
        ip("address flush dev eth0")
        ip("link set lanpeer down")


def names_looked_up():
    """Answer no DNS question, and keep the names."""
    names, server = [], socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    server.bind(("127.0.0.53", 53))

    def listen():
        while True:
            question, sender = server.recvfrom(4096)
            labels, at = [], 12
            while question[at]:
                labels.append(question[at + 1:at + 1 + question[at]].decode())
                at += question[at] + 1
            names.append(".".join(labels))
            server.sendto(question[:2] + b"\x81\x83" + question[4:6] + bytes(6) + question[12:], sender)

    threading.Thread(target=listen, daemon=True).start()
    return names


def wait(page, script, seconds):
    """How long it took to be true, or None."""
    started = time.monotonic()
    try:
        page.wait_for_function(script, timeout=seconds * 1000)
        return round(time.monotonic() - started, 1)
    except Exception:
        return None


READY = "() => document.body.dataset.phase === 'ready'"
ENDED = """() => document.body.dataset.phase === 'ended' && !document.querySelector('#error').hidden
  && !document.querySelector('#reconnect').hidden"""
CAN_SEND = "() => !document.querySelector('#send').disabled"
LINK = "() => window.__pcs.at(-1).connectionState"


def reply(page, text, seconds=30):
    return wait(page, f"""() => [...document.querySelectorAll('.message.assistant p')].at(-1)
        ?.textContent.includes({json.dumps(text)})""", seconds)


def visit(browser, **more):
    page = browser.new_context(**more).new_page()
    page.add_init_script(HOOK)
    page.goto(url)
    return page


def add_cable():
    ip("link add eth0 type veth peer name lanpeer")
    ip("link set eth0 up")
    cable(True)


def alone(browser):
    """Only 127.0.0.1, then the address of the offline service; the microphone is not allowed."""
    silent = socket.create_server(("127.0.0.1", 0))  # a tool server that never answers
    config.write_text(json.dumps({"mcpServers": {
        "time": CLOCK, "silent": {"url": f"http://127.0.0.1:{silent.getsockname()[1]}/mcp"}}}))
    page = visit(browser)
    took = wait(page, ENDED, 25)
    check("with only 127.0.0.1 the page says that voice cannot connect", took is not None, f"{took}s")
    check("and points to the setup", "Without a network" in page.inner_text("#error"))
    check("the status is not Connecting any more", page.inner_text("#status") == "Disconnected")
    page.click("#reconnect")
    check("Reconnect tries again", page.get_attribute("body", "data-phase") == "connecting")
    check("and says so again", wait(page, ENDED, 25) is not None)

    always_up(True)
    took = wait(page, READY, 20)
    check("with the service's address it connects, unasked", took is not None, f"{took}s")
    page.fill("#input", 'use tool get_current_time {"timezone": "UTC"}')
    took = wait(page, CAN_SEND, 20)
    check("typing does not wait for a tool server that does not answer", took is not None and took < 4, f"{took}s")
    page.press("#input", "Enter")
    check("the clock works", reply(page, "The tool said") is not None,
          page.locator(".message.assistant p").all_inner_texts())
    check("the silent server is reported in the end", wait(
        page, "() => document.querySelector('#tools').textContent.includes('silent')", 45) is not None,
        page.inner_text("#tools"))


def talk(browser):
    """A spoken conversation with the service's address, while a cable is pulled and put back."""
    always_up(True)
    add_cable()
    page = visit(browser, permissions=["microphone"])
    check("it connects", wait(page, READY, 20) is not None)
    page.click("#mute")
    heard = "document.querySelectorAll('.message.user').length"
    check("speech is understood", wait(page, f"() => {heard} >= 1", 40) is not None)
    cable(False)
    states = set()
    for _ in range(24):
        page.wait_for_timeout(500)
        states |= {page.evaluate(LINK), page.get_attribute("body", "data-phase")}
    check("the session goes on without the cable", states == {"connected", "ready"}, states)
    check("speech too", wait(page, f"() => {heard} >= 3", 40) is not None, page.evaluate(heard))
    cable(True)
    check("and with it back", wait(page, f"() => {heard} >= 5", 45) is not None, page.evaluate(heard))
    check("every question was answered", reply(page, "That is user turn 5") is not None)
    for message in page.locator(".message p").all_inner_texts():
        print("     ", message[:100])


def cut(browser):
    """Without that address, a cable that is pulled ends the session, and the page says so."""
    add_cable()
    page = visit(browser, permissions=["microphone"])
    check("it connects over the cable", wait(page, READY, 20) is not None)
    page.click("#mute")
    check("it listens", wait(page, "() => document.body.dataset.state === 'listening'", 10) is not None)
    cable(False)
    took = wait(page, "() => document.body.dataset.state === 'reconnecting'", 20)
    check("without the cable the page stops saying Listening", took is not None, f"{took}s")
    took = wait(page, ENDED, 10)
    check("then says that the connection was lost, and offers Reconnect", took is not None
          and "lost" in page.inner_text("#error"), f"{took}s {page.inner_text('#error')}")
    check("with the microphone off", page.get_attribute("body", "data-mic") == "off")
    page.wait_for_timeout(3000)
    cable(True)
    took = wait(page, READY, 25)
    check("it reconnects by itself when the cable is back", took is not None, f"{took}s")
    page.wait_for_timeout(1500)
    check("with the microphone still off", page.get_attribute("body", "data-mic") == "off")
    page.fill("#input", "hello again")
    wait(page, CAN_SEND, 10)
    page.press("#input", "Enter")
    check("and the new session answers", reply(page, "You said: hello again") is not None)


print(f"--- {globals()[part].__doc__}")
names = names_looked_up()
try:
    socket.getaddrinfo("canary.example", 80)
except OSError:
    pass
check("the test sees names being looked up", "canary.example" in names)
names.clear()
config.write_text(json.dumps({"mcpServers": {"time": CLOCK}}))
with sync_playwright() as p:
    chrome = p.chromium.launch(channel="chrome", args=[
        "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
        f"--use-file-for-fake-audio-capture={wav}%noloop",
        "--autoplay-policy=no-user-gesture-required",
        "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE localhost"])  # fmt: skip
    globals()[part](chrome)
    chrome.close()
check("the app looked up no name", not names, sorted(set(names)))
sys.exit(1 if failures else 0)
