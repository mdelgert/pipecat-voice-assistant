#!/usr/bin/env bash
# Stop the bot and release Whisper's GPU memory. Leaves Ollama, T3 and everything else alone.
# --cleanup only takes back tools and tokens (the user service runs it after stopping).
source "$(dirname "$0")/env.sh"
PIDFILE="$ROOT/logs/bot.pid"

stop_bot() {
  if our_service && systemctl --user is-active --quiet "$UNIT"; then
    systemctl --user stop "$UNIT" && echo "Stopped $UNIT"
  fi
  [[ -f $PIDFILE ]] || { echo "Not running"; return; }
  local pid
  pid="$(cat "$PIDFILE")"
  if [[ -r /proc/$pid/cmdline ]] && tr '\0' ' ' </proc/$pid/cmdline | grep -q 'bot.py'; then
    kill "$pid"
    for _ in $(seq 20); do kill -0 "$pid" 2>/dev/null || break; sleep 0.5; done
    kill -0 "$pid" 2>/dev/null && kill -9 "$pid"
    echo "Stopped (pid $pid)"
  else
    echo "Not running (stale pid file)"
  fi
  rm -f -- "${PIDFILE:?}"
}

[[ ${1:-} == --cleanup ]] || stop_bot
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
  rm -f -- "${ROOT:?}/logs/t3-sessions"
fi
