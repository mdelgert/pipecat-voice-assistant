#!/usr/bin/env bash
# Start the voice bot: in the background, or with --foreground for the user service.
# Starting it never turns a microphone on; that takes a click in the page.
set -euo pipefail
source "$(dirname "$0")/env.sh"
umask 077 # logs hold sign-in addresses and tool names
mkdir -p "$ROOT/logs"
for file in "${VOICE_CONFIG:-}" "$ROOT"/logs/{bot.log,metrics.jsonl}; do
  [[ ! -f $file || ! -O $file ]] || chmod 600 "$file"
done
PIDFILE="$ROOT/logs/bot.pid"
# After a crash or a reboot the saved number can belong to another program.
running() { [[ -f $PIDFILE ]] && tr '\0' ' ' 2>/dev/null <"/proc/$(cat "$PIDFILE")/cmdline" | grep -q 'bot\.py'; }
if running; then echo "Already running (pid $(cat "$PIDFILE"))"; exit 0; fi
if ss -ltn | grep -q ":$PORT "; then echo "Port $PORT is in use; try PORT=7861 $0"; exit 1; fi
llm="${LLM_BASE_URL:-http://127.0.0.1:11434/v1}"
# Only a warning: another provider can be chosen in the page. The key goes through
# stdin so that it never shows in the process list.
key=none # sent only over https, or to this computer
[[ $llm =~ ^(https://|http://(127\.0\.0\.1|localhost|\[::1\])[:/]) ]] && key=${LLM_API_KEY:-none}
curl -sf -m 5 -o /dev/null -K - <<<"header = \"Authorization: Bearer $key\"" "${llm%/}/models" ||
  echo "Warning: the language model server is not answering at $llm (Ollama not running?)"
[[ -x $ROOT/server/.venv/bin/python && -f $ROOT/client/dist/app.js ]] || { echo "Not installed; run $ROOT/install.sh"; exit 1; }
# Once the models are downloaded, never contact Hugging Face again.
[[ -d $HF_HOME/hub ]] && export HF_HUB_OFFLINE=1
cd "$ROOT/server"
case ${VOICE_HOST:-} in
  "" | 127.* | localhost | ::1) ;;
  *) "$ROOT/scripts/password.sh" status | grep -q '^A password' ||
    { echo "VOICE_HOST=$VOICE_HOST opens the page to the network; run scripts/password.sh set, or unset VOICE_HOST and use Settings, Access"; exit 1; } ;;
esac
run=(.venv/bin/python bot.py --transport webrtc --port "$PORT")
if [[ ${1:-} == --foreground ]]; then
  echo $$ >"$PIDFILE"
  exec "${run[@]}"
fi
: >"$ROOT/logs/metrics.jsonl" # both logs start over, so neither grows without end
nohup "${run[@]}" >"$ROOT/logs/bot.log" 2>&1 &
echo $! >"$PIDFILE"
for _ in $(seq 600); do
  curl -sf -m 1 "http://$LOCAL_HOST:$PORT/client/" >/dev/null && { echo "Ready: http://$LOCAL_HOST:$PORT/client/"; exit 0; }
  kill -0 "$(cat "$PIDFILE")" 2>/dev/null || { echo "Bot exited; see $ROOT/logs/bot.log"; exit 1; }
  sleep 1
done
echo "Not ready after 10 minutes; see $ROOT/logs/bot.log"; exit 1
