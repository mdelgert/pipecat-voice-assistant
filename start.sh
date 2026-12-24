#!/usr/bin/env bash
# Start the voice bot: in the background, or with --foreground for the user service.
# Starting it never turns a microphone on; that takes a click in the page.
set -euo pipefail
source "$(dirname "$0")/env.sh"
mkdir -p "$ROOT/logs"
PIDFILE="$ROOT/logs/bot.pid"
if [[ -f $PIDFILE ]] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then echo "Already running (pid $(cat "$PIDFILE"))"; exit 0; fi
if ss -ltn | grep -q ":$PORT "; then echo "Port $PORT is in use; try PORT=7861 $0"; exit 1; fi
export VOICE_MODE="${VOICE_MODE:-local}"
if [[ $VOICE_MODE == t3 ]]; then
  command -v t3 >/dev/null || { echo "T3 mode needs the t3 command"; exit 1; }
  curl -sf -m 3 "${T3_URL:-http://127.0.0.1:3773}/.well-known/t3/environment" >/dev/null || { echo "T3 Code is not running"; exit 1; }
else
  curl -sf -m 3 "${OLLAMA_URL:-http://127.0.0.1:11434}/api/version" >/dev/null || { echo "Ollama is not running"; exit 1; }
fi
[[ -x $ROOT/server/.venv/bin/python && -f $ROOT/client/dist/app.js ]] || { echo "Not installed; run $ROOT/install.sh"; exit 1; }
# Once the models are downloaded, never contact Hugging Face again.
[[ -d $HF_HOME/hub ]] && export HF_HUB_OFFLINE=1
cd "$ROOT/server"
run=(.venv/bin/python bot.py --transport webrtc --host 127.0.0.1 --port "$PORT")
if [[ ${1:-} == --foreground ]]; then
  echo $$ >"$PIDFILE"
  exec "${run[@]}"
fi
nohup "${run[@]}" >>"$ROOT/logs/bot.log" 2>&1 &
echo $! >"$PIDFILE"
for _ in $(seq 600); do
  curl -sf -m 1 "http://127.0.0.1:$PORT/client/" >/dev/null && { echo "Ready: http://localhost:$PORT/client/"; exit 0; }
  kill -0 "$(cat "$PIDFILE")" 2>/dev/null || { echo "Bot exited; see $ROOT/logs/bot.log"; exit 1; }
  sleep 1
done
echo "Not ready after 10 minutes; see $ROOT/logs/bot.log"; exit 1
