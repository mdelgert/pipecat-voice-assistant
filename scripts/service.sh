#!/usr/bin/env bash
# The optional user service: the backend starts at login, or with --boot when the
# computer starts, and is restarted if it fails. The microphone is not involved;
# it stays off until you click Start talking in the page.
#   scripts/service.sh enable [--boot]|disable|status
set -euo pipefail
source "$(dirname "$0")/../env.sh"
dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

case ${1:-} in
  enable)
    after=$'After=graphical-session.target\nPartOf=graphical-session.target'
    wanted=graphical-session.target
    case ${2:-} in
      "") ;;
      --boot)
        # Without lingering, a user's services only run while they are logged in.
        [[ $(loginctl show-user "$(id -un)" -p Linger --value) == yes ]] ||
          { echo "First allow services to run without a login: sudo loginctl enable-linger $(id -un)"; exit 1; }
        after='' wanted=default.target
        # Ollama is a system service: a user service cannot start it or wait for it.
        [[ -n ${LLM_BASE_URL:-} || $(systemctl is-enabled ollama 2>/dev/null) != disabled ]] ||
          echo "Ollama does not start at boot. Enable it with: sudo systemctl enable ollama" ;;
      *) echo "Usage: $0 enable [--boot]"; exit 2 ;;
    esac
    mkdir -p "$dir"
    # systemd's PATH may not include where the MCP servers' launchers are.
    path="$HOME/.local/bin:/usr/local/bin:/usr/bin"
    if uvx="$(command -v uvx)"; then path="$(dirname "$uvx"):$path"; fi
    cat >"$dir/$UNIT" <<UNIT_FILE
[Unit]
Description=Pipecat voice assistant (backend only; the microphone stays off)
$after
StartLimitIntervalSec=0

[Service]
WorkingDirectory=$ROOT
Environment="PATH=$path"
ExecStart="$ROOT/start.sh" --foreground
# The language model server may come up after the login; keep trying.
Restart=on-failure
RestartSec=15

[Install]
WantedBy=$wanted
UNIT_FILE
    "$ROOT/stop.sh" >/dev/null
    systemctl --user daemon-reload
    systemctl --user disable "$UNIT" >/dev/null 2>&1 || true # the link of an earlier choice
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
  *) echo "Usage: $0 enable [--boot]|disable|status"; exit 2 ;;
esac
