"""Settings, Access, end to end: listening on every interface, strangers are kept out
until a sign-in is set from the page; then use the page at this computer's network
address, and remove the sign-in again.

Usage: tests/run.sh access
The "other device" is this computer using its own network address: the server sees a
non-local client, but nothing crosses a real network or its firewall.
"""

import socket
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

url, port = sys.argv[1], int(sys.argv[2])
SHOTS = Path(__file__).resolve().parent.parent / "logs/e2e"
failures = []
# Voice mode with the microphone muted at the start; the factory default is tested apart.
MUTED = """try { if (!localStorage.getItem('voice-assistant.start-muted'))
  localStorage.setItem('voice-assistant.start-muted', 'on'); } catch {}"""
PASSWORD = "a long test password"


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name} {detail}", flush=True)
    if not ok:
        failures.append(name)


with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
    probe.connect(("192.0.2.1", 9))
    LAN = probe.getsockname()[0]


def reachable() -> bool:
    with socket.socket() as sock:
        sock.settimeout(2)
        return sock.connect_ex((LAN, port)) == 0


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", args=[
        "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
        "--no-proxy-server", "--autoplay-policy=no-user-gesture-required"])  # fmt: skip
    context = browser.new_context(permissions=["microphone"])
    context.add_init_script(MUTED)
    page = context.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("dialog", lambda d: d.accept())

    def ready(tab=page):
        tab.wait_for_selector("body[data-phase=ready]", timeout=90000)

    def says(text, tab=page, timeout=60000):
        tab.wait_for_function("t => document.querySelector('#a-result').textContent.includes(t)",
                              arg=text, timeout=timeout)

    def open_access(tab=page):
        tab.click("#settings-open")
        tab.click("[role=tab][data-tab=access]")
        tab.wait_for_function("() => document.querySelector('#a-state').textContent")

    address = f"http://{LAN}:{port}"
    page.goto(url)
    ready()
    check("no sign-in is asked for on this computer", page.url == url)
    check("it listens on the network address", reachable(), LAN)
    stranger = browser.new_context().new_page()
    refused = stranger.goto(f"{address}/client/")
    check("but without a sign-in a stranger is refused", refused.status == 403, refused.status)
    stranger.close()
    open_access()
    check("Access holds only the sign-in",
          page.locator("#tab-access input").count() == 3
          and "network" not in page.inner_text("#tab-access").lower())
    page.fill("#a-user", "tester")
    page.fill("#a-password", PASSWORD)
    page.fill("#a-again", PASSWORD + "x")
    page.click("#a-save")
    says("differ")
    page.fill("#a-again", PASSWORD)
    page.click("#a-save")
    says("Saved.")
    check("a sign-in is set from the page, which stays signed in", page.is_visible("#a-remove"))
    page.fill("#a-password", PASSWORD)
    page.fill("#a-again", PASSWORD)
    page.click("#a-save")
    says("Saved.")
    check("signed in, a change asks for no current password",
          page.locator("#settings input[autocomplete=current-password]").count() == 0)
    link = page.locator("#version a")
    check("the version links to the repository, in a new tab",
          link.get_attribute("href") == "https://github.com/mdelgert/pipecat-voice-assistant"
          and link.get_attribute("target") == "_blank"
          and link.get_attribute("rel") == "noopener noreferrer"
          and link.inner_text().startswith("Version "), link.inner_text())
    page.screenshot(path=SHOTS / "access.png")
    page.click("#settings-done")
    ready()

    other = browser.new_context().new_page()
    other.add_init_script(MUTED)
    other.on("pageerror", lambda e: errors.append(str(e)))
    other.goto(f"{address}/client/")
    check("at the network address a sign-in is required", other.url == f"{address}/login")
    check("and it says the connection is not encrypted", "Not encrypted" in other.content())
    other.fill("input[name=username]", "tester")
    other.fill("input[name=password]", PASSWORD)
    other.click("button")
    ready(other)
    check("signed in over plain http, it connects", True)
    check("but the microphone is off limits, and it says why",
          other.is_disabled("#mute") and "HTTPS" in other.inner_text("#notice-text"))
    other.fill("#input", "Say the word yes.")
    other.wait_for_selector("#send:not([disabled])", timeout=30000)
    other.press("#input", "Enter")
    other.wait_for_selector(".message.assistant p", timeout=60000)
    check("typing works", True)
    open_access(other)
    check("access can't be changed from there", other.is_disabled("#a-save")
          and "localhost" in other.inner_text("#a-state"))
    other.close()

    page.reload()
    ready()
    open_access()
    page.click("#a-remove")
    says("Saved.")
    stranger = browser.new_context().new_page()
    check("with the sign-in removed, strangers are refused again",
          stranger.goto(f"{address}/client/").status == 403)
    stranger.close()
    page.click("#settings-done")
    page.reload()
    ready()
    check("with the sign-in removed, no sign-in is asked for", page.url == url)
    check("no page errors", not errors, errors)
    browser.close()

sys.exit(f"{len(failures)} failed: {failures}" if failures else 0)
