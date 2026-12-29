"""Summarise one e2e run: browser timings, server metrics, VRAM, and what the bot said."""

import json
import statistics
import sys
from pathlib import Path

import av
import numpy as np
from faster_whisper import WhisperModel

logs = Path(__file__).resolve().parent.parent / "logs"
run = logs / "e2e"
browser = json.loads((run / "browser.json").read_text())
users, bots = browser["segments"]["user"], browser["segments"]["bot"]

print("ICE servers:", browser["ice"], "| hosts:", browser["request_hosts"])
print("Console errors:", browser["console_errors"])
for start, end in users:
    nxt = next((b for b in bots if b[0] > end), None)
    print(f"speech ended {end / 1000:6.2f}s -> bot audible +{(nxt[0] - end) / 1000:.3f}s")
for start, end in bots:
    cut = next((u for u in users if start < u[0] < end), None)
    if cut:
        print(f"barge-in: bot silent {(end - cut[0]) / 1000:.3f}s after user started speaking")

rows = [json.loads(line) for line in (logs / "metrics.jsonl").read_text().splitlines()]
groups = {}
for r in rows:
    groups.setdefault((r["processor"].split("#")[0], r["kind"]), []).append(r["seconds"])
for (name, kind), v in sorted(groups.items()):
    print(f"{name:26} {kind:15} n={len(v):2} median={statistics.median(v):.3f} "
          f"min={min(v):.3f} max={max(v):.3f}")

vram = [int(line.split(",")[1]) for line in (logs / "vram.csv").read_text().splitlines() if "," in line]
print(f"GPU memory, all processes (MiB): first={vram[0]} peak={max(vram)}")


def audio_of(path):
    """16 kHz mono samples. faster-whisper 1.2 cannot open files with PyAV 19."""
    resampler = av.AudioResampler("s16", "mono", 16000)
    with av.open(str(path)) as container:
        frames = [f for frame in container.decode(audio=0) for f in resampler.resample(frame)]
    frames += resampler.resample(None)
    return np.concatenate([f.to_ndarray()[0] for f in frames]).astype(np.float32) / 32768


# Transcribe on the CPU so this doesn't put a second model on the GPU.
model = WhisperModel("large-v3-turbo", device="cpu", compute_type="int8")
segments, _ = model.transcribe(audio_of(run / "bot.webm"), language="en", vad_filter=True)
print("Bot audio as heard by the browser:")
for s in segments:
    print(f"  {s.text.strip()}")
