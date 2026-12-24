#!/usr/bin/env bash
# Stop the bot and release Whisper's GPU memory. Leaves Ollama and everything else alone.
source "$(dirname "$0")/env.sh"
PIDFILE="$ROOT/logs/bot.pid"
[[ -f $PIDFILE ]] || { echo "Not running"; exit 0; }
PID="$(cat "$PIDFILE")"
if [[ -r /proc/$PID/cmdline ]] && tr '\0' ' ' </proc/$PID/cmdline | grep -q 'bot.py'; then
  kill "$PID"
  for _ in $(seq 20); do kill -0 "$PID" 2>/dev/null || break; sleep 0.5; done
  kill -0 "$PID" 2>/dev/null && kill -9 "$PID"
  echo "Stopped (pid $PID)"
else
  echo "Not running (stale pid file)"
fi
rm -f "$PIDFILE"
# If the voice thread was left in developer mode, deny its tools again.
if [[ -f $ROOT/logs/t3-developer ]]; then
  "$ROOT/server/.venv/bin/python" "$ROOT/server/t3_client.py" lock ||
    echo "WARNING: the T3 voice thread may still have tools; see $ROOT/logs/t3-developer"
fi
# Revoke the T3 tokens this instance issued (T3 mode only).
if [[ -f $ROOT/logs/t3-sessions ]]; then
  while read -r session; do
    t3 auth session revoke "$session" >/dev/null || echo "Could not revoke T3 session $session"
  done <"$ROOT/logs/t3-sessions"
  rm -f "$ROOT/logs/t3-sessions"
fi
