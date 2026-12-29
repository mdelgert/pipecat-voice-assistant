#!/usr/bin/env bash
# Voice with no network connected, for the native install: a system service that gives
# this computer an address of its own. In Docker, compose.yaml does the same.
#   scripts/offline.sh enable|disable|status      enable and disable use sudo
set -euo pipefail
unit=pipecat-voice-offline.service
file="${VOICE_UNIT_ROOT:-}/etc/systemd/system/$unit" # another root, for the tests
source="$(dirname "$0")/$unit"

case ${1:-} in
  enable)
    sudo install -m 644 "$source" "$file"
    sudo systemctl daemon-reload
    sudo systemctl enable --now "$unit"
    echo "Voice now works with no network connected ($unit)."
    ;;
  disable)
    [[ -f $file ]] || exit 0
    sudo systemctl disable --now "$unit"
    sudo rm -f -- "$file"
    sudo systemctl daemon-reload
    echo "Removed $unit"
    ;;
  status) # 0 when it is set up as this version has it
    if cmp -s "$source" "$file"; then echo "on"; else echo "off"; exit 1; fi
    ;;
  *) echo "Usage: $0 enable|disable|status"; exit 2 ;;
esac
