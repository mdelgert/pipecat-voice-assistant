#!/usr/bin/env bash
# The optional user service: the backend starts at login. The microphone is not
# involved; it stays off until you click Start talking in the page.
#   scripts/service.sh enable|disable|status
set -euo pipefail
source "$(dirname "$0")/../env.sh"
dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

case ${1:-} in
  enable)
    mkdir -p "$dir"
    # systemd's PATH may not include where t3 is.
    path="$HOME/.local/bin:/usr/local/bin:/usr/bin"
    if t3="$(command -v t3)"; then path="$(dirname "$t3"):$path"; fi
    cat >"$dir/$UNIT" <<UNIT_FILE
[Unit]
Description=Pipecat voice assistant (backend only; the microphone stays off)
After=graphical-session.target t3code.service
PartOf=graphical-session.target
StartLimitIntervalSec=0

[Service]
WorkingDirectory=$ROOT
Environment="PATH=$path"
ExecStart="$ROOT/start.sh" --foreground
ExecStopPost="$ROOT/stop.sh" --cleanup
# T3 Code may come up after the login; keep trying.
Restart=on-failure
RestartSec=15

[Install]
WantedBy=graphical-session.target
UNIT_FILE
    "$ROOT/stop.sh" >/dev/null
    systemctl --user daemon-reload
    systemctl --user enable --now "$UNIT"
    echo "Enabled $UNIT. Logs: journalctl --user -u $UNIT"
    ;;
  disable)
    our_service || exit 0
    systemctl --user disable --now "$UNIT" || true
    rm -f -- "${dir:?}/${UNIT:?}"
    systemctl --user daemon-reload
    echo "Removed $UNIT"
    ;;
  status)
    if our_service; then systemctl --user status "$UNIT" --no-pager; else echo "No service installed for $ROOT"; fi
    ;;
  *) echo "Usage: $0 enable|disable|status"; exit 2 ;;
esac
