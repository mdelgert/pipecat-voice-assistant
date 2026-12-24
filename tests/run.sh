#!/usr/bin/env bash
# Tests against the running bot (needs Google Chrome).
#   tests/run.sh      end-to-end voice test
#   tests/run.sh ui   web client controls, voice setting and permission fallbacks
#   tests/run.sh follow  T3 mode: following the selected thread (starts its own bot)
#   tests/run.sh t3   T3 mode: waveform screen, modes, pinning (restarts the bot)
#   tests/run.sh mic  microphone off unless clicked, idle, lock, consent (starts its own bot)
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
  [[ ${VOICE_MODE:-local} != t3 ]] || : "${T3_STATE_DIR:?use a throwaway state directory}"
  mkdir -p logs/fake-bin
  cp tests/bin_hyprctl logs/fake-bin/hyprctl && chmod +x logs/fake-bin/hyprctl
  export PATH="$ROOT/logs/fake-bin:$PATH" FAKE_LOCK="$ROOT/logs/fake-lock" VOICE_IDLE_SECONDS=15 PORT
  export VOICE_MODE="${VOICE_MODE:-local}"
  exec timeout 700 uvx --with playwright==1.66.1 --with httpx --with websockets --with loguru python \
    tests/mic_lifecycle.py "http://localhost:$PORT/client/"
fi
if [[ ${1:-} == follow ]]; then
  : "${T3_STATE_DIR:?use a throwaway state directory}"
  # The test works with the mic off, so keep the idle timeout from asking for consent again.
  export VOICE_IDLE_SECONDS=3600
  mkdir -p logs/fake-bin
  cp tests/bin_hyprctl logs/fake-bin/hyprctl && chmod +x logs/fake-bin/hyprctl
  export PATH="$ROOT/logs/fake-bin:$PATH" FAKE_T3_TITLE="$ROOT/logs/fake-title" VOICE_MODE=t3 PORT
  exec timeout 800 uvx --with playwright==1.66.1 --with httpx --with websockets --with loguru python \
    tests/t3_follow.py "http://localhost:$PORT/client/"
fi
if [[ ${1:-} == t3 ]]; then
  mkdir -p logs/e2e
  [[ -f logs/t3-mic.wav ]] || server/.venv/bin/python tests/make_audio.py logs/t3-mic.wav t3
  export VOICE_IDLE_SECONDS=3600  # for the restart inside the test
  state="${T3_STATE_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/pipecat-voice-assistant}"
  exec timeout 700 uvx --with playwright==1.66.1 --with httpx --with websockets --with loguru python tests/t3_ui.py \
    logs/t3-mic.wav logs/bot.log "http://localhost:$PORT/client/" "$state/t3-thread.json"
fi
[[ -f logs/mic.wav ]] || server/.venv/bin/python tests/make_audio.py logs/mic.wav
: >logs/metrics.jsonl
nvidia-smi --query-gpu=timestamp,memory.used --format=csv,noheader,nounits -lms 200 >logs/vram.csv &
trap "kill $!" EXIT
timeout 180 uvx --with playwright==1.66.1 python tests/e2e.py logs/mic.wav logs/e2e "http://localhost:$PORT/client/" >/dev/null
server/.venv/bin/python tests/report.py
