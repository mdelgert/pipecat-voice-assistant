#!/usr/bin/env bash
# Tests against the running bot (needs Google Chrome).
#   tests/run.sh      end-to-end voice test
#   tests/run.sh ui   web client controls, voice setting and permission fallbacks
#   tests/run.sh tools  a spoken delete needs a click (starts its own bot)
#   tests/run.sh mic    microphone off unless clicked, idle, lock (starts its own bot)
set -euo pipefail
source "$(dirname "$0")/../env.sh"
export HF_HUB_OFFLINE=1 PYTHONUNBUFFERED=1
cd "$ROOT"
if [[ ${1:-} == ui ]]; then
  mkdir -p logs/e2e
  [[ -f logs/ui-mic.wav ]] || server/.venv/bin/python tests/make_audio.py logs/ui-mic.wav ui
  exec timeout 240 uvx --with playwright==1.66.1 --with numpy python tests/ui.py \
    logs/ui-mic.wav logs/bot.log "http://localhost:$PORT/client/"
fi
if [[ ${1:-} == mic ]]; then
  mkdir -p logs/fake-bin
  cp tests/bin_hyprctl logs/fake-bin/hyprctl && chmod +x logs/fake-bin/hyprctl
  export PATH="$ROOT/logs/fake-bin:$PATH" FAKE_LOCK="$ROOT/logs/fake-lock" VOICE_IDLE_SECONDS=15 PORT
  exec timeout 700 uvx --with playwright==1.66.1 python tests/mic_lifecycle.py \
    "http://localhost:$PORT/client/"
fi
if [[ ${1:-} == tools ]]; then
  mkdir -p logs/e2e
  [[ -f logs/tools-mic.wav ]] || server/.venv/bin/python tests/make_audio.py logs/tools-mic.wav tools
  export PORT
  exec timeout 700 uvx --with playwright==1.66.1 python tests/tools_ui.py \
    logs/tools-mic.wav "http://localhost:$PORT/client/"
fi
[[ -f logs/mic.wav ]] || server/.venv/bin/python tests/make_audio.py logs/mic.wav
: >logs/metrics.jsonl
nvidia-smi --query-gpu=timestamp,memory.used --format=csv,noheader,nounits -lms 200 >logs/vram.csv &
trap "kill $!" EXIT
timeout 180 uvx --with playwright==1.66.1 python tests/e2e.py logs/mic.wav logs/e2e "http://localhost:$PORT/client/" >/dev/null
server/.venv/bin/python tests/report.py
