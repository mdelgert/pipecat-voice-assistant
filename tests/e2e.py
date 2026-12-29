"""Drive the /client page in a throwaway headless Chrome with a fake mic.

Usage: uvx --with playwright==1.66.1 python tests/e2e.py MIC.wav OUTDIR [URL]
Writes OUTDIR/bot.webm (what the browser received) and OUTDIR/browser.json.
"""

import base64
import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

wav, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
url = sys.argv[3] if len(sys.argv) > 3 else "http://localhost:7860/client/"
out.mkdir(parents=True, exist_ok=True)

# Watch the audio level of the sent (mic) and received (bot) tracks, record the bot.
HOOK = """
(() => {
  const t = window.__t = {segments: {user: [], bot: []}, chunks: [], messages: []};
  const watch = (track, who) => {
    const ctx = new AudioContext(), an = ctx.createAnalyser();
    an.fftSize = 1024;
    ctx.createMediaStreamSource(new MediaStream([track])).connect(an);
    const buf = new Float32Array(an.fftSize);
    let open = null, last = 0;
    setInterval(() => {
      an.getFloatTimeDomainData(buf);
      const rms = Math.sqrt(buf.reduce((s, v) => s + v * v, 0) / buf.length);
      const now = performance.now();
      if (rms > 0.01) { if (open === null) open = now; last = now; }
      else if (open !== null && now - last > 500) { t.segments[who].push([open, last]); open = null; }
    }, 10);
  };
  const Native = window.RTCPeerConnection;
  window.RTCPeerConnection = class extends Native {
    createDataChannel(...args) {
      const dc = super.createDataChannel(...args);
      dc.addEventListener('message', (e) => t.messages.push(e.data));
      return dc;
    }
    constructor(...args) {
      super(...args);
      window.__ice = args[0] && args[0].iceServers;
      this.addEventListener('track', (e) => {
        if (e.track.kind !== 'audio' || t.rec) return;
        watch(e.track, 'bot');
        t.rec = new MediaRecorder(new MediaStream([e.track]));
        t.rec.ondataavailable = (d) => t.chunks.push(d.data);
        t.rec.start(1000);
      });
    }
    addTrack(track, ...rest) {
      if (track.kind === 'audio') watch(track, 'user');
      return super.addTrack(track, ...rest);
    }
    addTransceiver(trackOrKind, ...rest) {
      const tr = super.addTransceiver(trackOrKind, ...rest);
      if (typeof trackOrKind !== 'string' && trackOrKind.kind === 'audio') watch(trackOrKind, 'user');
      const replace = tr.sender.replaceTrack.bind(tr.sender);
      tr.sender.replaceTrack = (tk) => { if (tk && tk.kind === 'audio') watch(tk, 'user'); return replace(tk); };
      return tr;
    }
  };
})();
"""


# Voice mode with the microphone muted at the start; the factory default is tested apart.
MUTED = """try { if (!localStorage.getItem('voice-assistant.start-muted'))
  localStorage.setItem('voice-assistant.start-muted', 'on'); } catch {}"""
with sync_playwright() as p:
    browser = p.chromium.launch(
        channel="chrome",
        args=[
            "--use-fake-ui-for-media-stream",
            "--use-fake-device-for-media-stream",
            f"--use-file-for-fake-audio-capture={wav}%noloop",
            "--autoplay-policy=no-user-gesture-required",
        ],
    )
    page = browser.new_context(permissions=["microphone"]).new_page()
    hosts = set()
    errors = []
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: hosts.add(r.url.split("/")[2] if "//" in r.url else r.url[:20]))
    page.add_init_script(HOOK)
    page.add_init_script(MUTED)
    page.goto(url)
    # The page connects by itself; the mic takes a click.
    page.wait_for_selector("#mute:not([disabled])", timeout=30000)
    page.click("#mute")
    page.wait_for_timeout(int(sys.argv[4]) * 1000 if len(sys.argv) > 4 else 68000)
    page.screenshot(path=str(out / "client.png"))
    data = page.evaluate(
        """async () => {
          const t = window.__t;
          await new Promise((r) => { t.rec.onstop = r; t.rec.stop(); });
          const blob = new Blob(t.chunks);
          const b64 = await new Promise((r) => { const f = new FileReader();
            f.onload = () => r(f.result.split(',')[1]); f.readAsDataURL(blob); });
          return {segments: t.segments, ice: window.__ice, audio: b64,
            messages: t.messages};
        }"""
    )
    (out / "bot.webm").write_bytes(base64.b64decode(data.pop("audio")))
    data["request_hosts"] = sorted(hosts)
    data["console_errors"] = errors
    (out / "browser.json").write_text(json.dumps(data, indent=1))
    browser.close()
