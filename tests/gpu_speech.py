"""Speech recognition on this computer's GPU, with no server, browser or language model.

Loads the app's own speech.py, speaks sentences with Kokoro (CPU) and has Whisper
(GPU) write them down. Run it inside either image, with the speech models present:

    docker compose -f compose.amd.yaml run --rm -T --entrypoint bash voice \\
      -c 'source env.sh && cd server && .venv/bin/python -' <tests/gpu_speech.py
"""

import re
import statistics
import sys
import time

import numpy as np

sys.path.insert(0, "/app/server")
start = time.perf_counter()
import ctranslate2  # noqa: E402

import speech  # noqa: E402

LINES = [
    "What is the capital of France?",
    "Please tell me a long story about a lighthouse keeper.",
    "The quick brown fox jumps over the lazy dog near the old barn.",
    "Remind me to call the dentist on Thursday afternoon.",
]


def words(text: str) -> str:
    return " ".join(re.findall(r"[a-z']+", text.lower()))


print(f"CTranslate2 {ctranslate2.__version__}, {ctranslate2.get_cuda_device_count()} GPU(s), "
      f"model {speech.WHISPER_MODEL} as {speech._whisper.model.compute_type} "
      f"on {speech._whisper.model.device}; loaded in {time.perf_counter() - start:.1f} s")

failed, times = 0, []
for line in LINES:
    samples, rate = speech._kokoro.create(line, voice=speech.DEFAULT_VOICE, lang="en-us")
    at = np.arange(0, len(samples), rate / 16000)
    audio = np.interp(at, np.arange(len(samples)), samples).astype(np.float32)
    for _ in range(10):
        begin = time.perf_counter()
        segments, _info = speech._whisper.transcribe(audio, language="en")
        heard = "".join(s.text for s in segments).strip()
        times.append(time.perf_counter() - begin)
        if words(heard) != words(line):
            failed += 1
            print(f"FAIL  said {line!r}, heard {heard!r}")
    print(f"{len(audio) / 16000:.1f} s of speech: {heard!r}")
print(f"{len(times)} transcriptions, {failed} wrong; "
      f"median {statistics.median(times) * 1000:.0f} ms, max {max(times) * 1000:.0f} ms")
sys.exit(bool(failed))
