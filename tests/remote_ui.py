"""The road-test path: a phone-sized browser, a made-up public name, HTTPS through a
reverse proxy, sign-in, a spoken turn over WebRTC, an MCP server's OAuth approval, and
sign-out.

Usage: tests/run.sh remote   (bot and proxy both stay on loopback)
"""

import atexit
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

wav, url, proxy_port = Path(sys.argv[1]).resolve(), sys.argv[2], int(sys.argv[3])
NAME = "voice.test"
BASE = f"https://{NAME}:{proxy_port}"
USER, PASSWORD = "tester", "a long test password"
HERE = Path(__file__).resolve().parent
SHOTS = HERE.parent / "logs/e2e"
failures = []
# Voice mode with the microphone muted at the start; the factory default is tested apart.
MUTED = """try { if (!localStorage.getItem('voice-assistant.start-muted'))
  localStorage.setItem('voice-assistant.start-muted', 'on'); } catch {}"""


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}", flush=True)
    if not ok:
        failures.append(name)



def free_port():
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


# An MCP server whose approval page is on HTTPS at a name only the browser knows,
# as for a service on the internet.
oauth_port, approval_port = free_port(), free_port()
APPROVAL = f"https://approve.test:{approval_port}"
for command in (
        [str(HERE.parent / "server/.venv/bin/python"), str(HERE / "oauth_mcp_server.py"),
         str(oauth_port), "--authorize-at", APPROVAL, "--ask"],
        [sys.executable, str(HERE / "tls_proxy.py"), str(approval_port), str(oauth_port), *sys.argv[4:6]]):
    atexit.register(subprocess.Popen(command).kill)
wait_port(oauth_port)
wait_port(approval_port)

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", args=[
        f"--host-resolver-rules=MAP {NAME} 127.0.0.1, MAP approve.test 127.0.0.1", "--no-proxy-server",
        "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
        f"--use-file-for-fake-audio-capture={wav}%noloop",
        "--autoplay-policy=no-user-gesture-required"])  # fmt: skip
    context = browser.new_context(
        permissions=["microphone"], ignore_https_errors=True,
        viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)  # fmt: skip
    context.add_init_script(MUTED)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def status():
        return page.evaluate("fetch('/api/chats').then(r => r.status)")

    page.goto(f"{BASE}/client/")
    check("a stranger gets the sign-in page", page.url == f"{BASE}/login")
    check("and no data", status() == 401)
    page.fill("input[name=username]", USER)
    page.fill("input[name=password]", "wrong password here")
    page.click("button")
    check("a wrong password is refused", "wrong" in page.inner_text("[role=alert]"))
    page.fill("input[name=username]", USER)
    page.fill("input[name=password]", PASSWORD)
    page.screenshot(path=SHOTS / "login.png")
    page.click("button")
    page.wait_for_url(f"{BASE}/client/")
    cookie = context.cookies()[0]
    check("the session cookie is Secure, HttpOnly and same-site",
          cookie["secure"] and cookie["httpOnly"] and cookie["sameSite"] == "Lax")
    check("the page is a secure context, so it may use a microphone",
          page.evaluate("isSecureContext"))
    page.wait_for_selector("body[data-phase=ready]", timeout=60000)
    page.wait_for_selector("#mute:not([disabled])", timeout=30000)
    check("voice connects through the proxy's signaling", True)
    check("the mic starts muted", page.get_attribute("body", "data-mic") == "off")
    page.click("#mute")
    page.wait_for_selector(".message.user p", timeout=40000)
    check("speech from the remote browser is heard", True,
          repr(page.locator(".message.user p").first.inner_text()[:60]))
    page.wait_for_selector(".message.assistant p", timeout=60000)
    check("and answered", True)
    heard = page.wait_for_function(
        """() => { const a = [...document.querySelectorAll('audio')].find(x => x.srcObject);
                   return !!a && !a.paused && a.currentTime > 1; }""", timeout=30000)
    check("the reply audio plays", bool(heard))
    page.screenshot(path=SHOTS / "remote-phone.png")
    check("nothing scrolls sideways on a phone", page.evaluate(
        "document.documentElement.scrollWidth <= window.innerWidth"))

    def oauth_card():
        return page.locator("details[data-name=cloud]")

    page.click("#sidebar-toggle")
    page.click("#settings-open")
    page.click("[role=tab][data-tab=tool-servers]")
    page.wait_for_function("() => document.querySelector('#t-file').textContent")
    page.click("#t-add")
    page.fill("#t-name", "cloud")
    page.fill("#t-url", f"http://127.0.0.1:{oauth_port}/mcp")
    page.click("#t-connect")
    page.wait_for_selector("details[data-name=cloud] .badge[data-kind=warn]", timeout=20000)
    oauth_card().locator("summary .action").click()
    page.wait_for_selector("#approve", timeout=30000)
    check("an MCP server's approval page opens in the remote browser",
          page.url.startswith(f"{APPROVAL}/authorize?"))
    page.click("#approve")
    page.wait_for_selector("#settings[open] details[data-name=cloud] .badge[data-kind=ok]", timeout=30000)
    check("approving comes back over HTTPS, signed in", page.url.startswith(f"{BASE}/client/")
          and "signed in" in oauth_card().locator("summary .badge").inner_text())
    oauth_card().evaluate("n => n.open = true")
    oauth_card().locator(".tools li", has_text="who_am_i").wait_for(timeout=20000)
    check("and its tools are listed", True)
    page.click("#settings-done")
    page.wait_for_selector("body[data-phase=ready]", timeout=60000)
    page.wait_for_selector("#mute:not([disabled])", timeout=30000)
    page.click("#mute")
    page.wait_for_selector("body[data-mic=on]", timeout=20000)

    page.evaluate("""() => { Object.defineProperty(document, 'hidden', {get: () => true});
                             document.dispatchEvent(new Event('visibilitychange')); }""")
    page.wait_for_selector("body[data-mic=off]", timeout=10000)
    check("locking the phone or switching app releases the mic", True)

    page.click("#sidebar-toggle")
    page.click("#sign-out button")
    page.wait_for_url(f"{BASE}/login")
    check("signing out returns to the sign-in page", True)
    check("and the old session is dead", status() == 401)

    # A password change must also end a voice session that is already open.
    page.fill("input[name=username]", USER)
    page.fill("input[name=password]", PASSWORD)
    page.click("button")
    page.wait_for_selector("body[data-phase=ready]", timeout=60000)
    subprocess.run([str(Path(__file__).resolve().parent.parent / "scripts/password.sh"),
                    "set", "--stdin"], input=f"{USER}\n{PASSWORD} two\n", text=True, check=True,
                   capture_output=True)  # fmt: skip
    page.wait_for_url(f"{BASE}/login", timeout=30000)
    check("changing the password ends open sessions", True)

    # One voice session at a time: a second device takes over, and the first says so.
    subprocess.run([str(Path(__file__).resolve().parent.parent / "scripts/password.sh"),
                    "set", "--stdin"], input=f"{USER}\n{PASSWORD}\n", text=True, check=True,
                   capture_output=True)  # fmt: skip
    for tab in (page, other := context.new_page()):
        tab.goto(f"{BASE}/login")
        tab.fill("input[name=username]", USER)
        tab.fill("input[name=password]", PASSWORD)
        tab.click("button")
        tab.wait_for_selector("body[data-phase=ready]", timeout=60000)
    page.wait_for_selector("text=another window or device", timeout=20000)
    check("the device that was taken over says so", True)

    # Without the proxy, on the computer itself, the same password applies.
    try:
        urllib.request.urlopen(f"{url.rstrip('/').removesuffix('/client')}/api/chats", timeout=5)
        check("localhost also needs the password", False)
    except urllib.error.HTTPError as error:
        check("localhost also needs the password", error.code == 401)
    check("no page errors", not errors, errors)
    browser.close()

sys.exit(f"{len(failures)} failed: {failures}" if failures else 0)
