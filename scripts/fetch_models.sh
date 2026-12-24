#!/usr/bin/env bash
# Download the speech models at the versions the baseline was verified with.
# Safe to re-run: anything already present is kept.
set -euo pipefail
source "$(dirname "$0")/../env.sh"
export HF_HUB_OFFLINE=0

KOKORO="$ROOT/models/kokoro"
URL=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
mkdir -p "$KOKORO"
while read -r sum name; do
  if ! echo "$sum  $KOKORO/$name" | sha256sum --check --status 2>/dev/null; then
    curl -fL --retry 3 -o "$KOKORO/$name.part" "$URL/$name"
    echo "$sum  $KOKORO/$name.part" | sha256sum --check --quiet
    mv "$KOKORO/$name.part" "$KOKORO/$name"
  fi
done <"$ROOT/scripts/kokoro.sha256"

"$ROOT/server/.venv/bin/python" - <<'PY'
import os
from pathlib import Path

from huggingface_hub import snapshot_download

repo = "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
revision = "0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf"
path = Path(snapshot_download(
    repo,
    revision=revision,
    allow_patterns=["config.json", "preprocessor_config.json", "model.bin",
                    "tokenizer.json", "vocabulary.*"],
))
# faster-whisper asks for "main" offline, so point it at the pinned revision.
ref = path.parent.parent / "refs" / "main"
ref.parent.mkdir(exist_ok=True)
ref.write_text(revision)

model = os.getenv("WHISPER_MODEL", "large-v3-turbo")
if model != "large-v3-turbo":
    from faster_whisper import download_model

    download_model(model)
PY
