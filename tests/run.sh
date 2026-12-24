#!/usr/bin/env bash
# End-to-end voice test against the running bot (needs Google Chrome).
set -euo pipefail
source "$(dirname "$0")/../env.sh"
export HF_HUB_OFFLINE=1
cd "$ROOT"
[[ -f logs/mic.wav ]] || server/.venv/bin/python tests/make_audio.py logs/mic.wav
: >logs/metrics.jsonl
nvidia-smi --query-gpu=timestamp,memory.used --format=csv,noheader,nounits -lms 200 >logs/vram.csv &
trap "kill $!" EXIT
timeout 180 uvx --with playwright==1.66.1 python tests/e2e.py logs/mic.wav logs/e2e "http://localhost:$PORT/client/" >/dev/null
server/.venv/bin/python tests/report.py
