#!/usr/bin/env bash
# Stop the bot and release Whisper's GPU memory. Leaves Ollama and everything else alone.
source "$(dirname "$0")/env.sh"
PIDFILE="$ROOT/logs/bot.pid"

if our_service && systemctl --user is-active --quiet "$UNIT"; then
  systemctl --user stop "$UNIT" && echo "Stopped $UNIT"
fi
[[ -f $PIDFILE ]] || { echo "Not running"; exit 0; }
pid="$(cat "$PIDFILE")"
if [[ -r /proc/$pid/cmdline ]] && tr '\0' ' ' </proc/$pid/cmdline | grep -q 'bot.py'; then
  kill "$pid"
  for _ in $(seq 72); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done # approved changes get 30 s
  kill -0 "$pid" 2>/dev/null && kill -9 "$pid"
  echo "Stopped (pid $pid)"
else
  echo "Not running (stale pid file)"
fi
rm -f -- "${PIDFILE:?}"
