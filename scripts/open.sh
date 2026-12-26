#!/usr/bin/env bash
# Start the backend if needed and open the page. It does not turn the microphone on.
set -euo pipefail
source "$(dirname "$0")/../env.sh"
url="http://$LOCAL_HOST:$PORT/client/"
report() { if command -v notify-send >/dev/null; then notify-send "Voice assistant" "$1"; fi; echo "$1"; }

if ! curl -sf -m 1 "$url" >/dev/null; then
  if our_service; then
    systemctl --user start "$UNIT"
  else
    "$ROOT/start.sh" || { report "Could not start; see $ROOT/logs/bot.log"; exit 1; }
  fi
  for _ in $(seq 300); do curl -sf -m 1 "$url" >/dev/null && break; sleep 1; done
  curl -sf -m 1 "$url" >/dev/null || { report "The backend did not come up"; exit 1; }
fi
exec xdg-open "$url"
