#!/usr/bin/env bash
# Start inside the container: fetch the speech models once, then run the server.
set -euo pipefail
source "$(dirname "$0")/../env.sh"
# Written only after every model arrived, and again if another one is asked for.
model="${WHISPER_MODEL:-large-v3-turbo}"
done_mark="$ROOT/models/.complete-${model//\//_}"
if [[ ! -f $done_mark ]]; then
  echo "Downloading the speech models (about 1.9 GB, first start only)…"
  "$ROOT/scripts/fetch_models.sh"
  touch "$done_mark"
fi
export HF_HUB_OFFLINE=1
cd "$ROOT/server"
exec .venv/bin/python bot.py --transport webrtc --host "$VOICE_HOST" --port "$PORT"
