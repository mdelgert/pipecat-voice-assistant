"""Build the fake-microphone WAV: synthetic user speech on a fixed timeline."""

import json
import sys
from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro
from pipecat.services.kokoro.tts import _ensure_model_files

models = Path(__file__).resolve().parent.parent / "models" / "kokoro"
model, voices = models / "kokoro-v1.0.onnx", models / "voices-v1.0.bin"
_ensure_model_files(model, voices)
kokoro = Kokoro(str(model), str(voices))

# (start second, text). The last line talks over the long story to test barge-in.
LINES = [
    (10, "What is the capital of France?"),
    (19, "How many days are there in a week?"),
    (28, "Name one color of the rainbow."),
    (37, "Please tell me a long story about a lighthouse keeper, at least ten sentences."),
    (48, "Stop. What is two plus two?"),
]
if sys.argv[2:] == ["ui"]:  # one question, late enough to change the voice first
    LINES = [(20, "What is the capital of France? Please answer in two sentences.")]

if sys.argv[2:] == ["t3"]:  # a harmless tool request, twice
    ask = "Please create an empty file named probe in your current folder."
    LINES = [(14, ask), (45, ask)]

out, rate, timeline = np.zeros(0, dtype=np.float32), 24000, []
for start, text in LINES:
    samples, rate = kokoro.create(text, voice="am_michael", lang="en-us")
    gap = int(start * rate) - len(out)
    assert gap > 0, f"{text!r} overlaps the previous line"
    out = np.concatenate([out, np.zeros(gap, dtype=np.float32), samples.astype(np.float32)])
    timeline.append({"text": text, "start": start, "end": round(len(out) / rate, 2)})
out = np.concatenate([out, np.zeros(14 * rate, dtype=np.float32)])
target = Path(sys.argv[1])
sf.write(target, out, rate, subtype="PCM_16")
target.with_suffix(".json").write_text(json.dumps(timeline, indent=1))
print(json.dumps(timeline))
