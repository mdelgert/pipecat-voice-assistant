#!/usr/bin/env bash
# The optional application launcher entry.
#   scripts/launcher.sh install|remove
set -euo pipefail
source "$(dirname "$0")/../env.sh"
entry="${XDG_DATA_HOME:-$HOME/.local/share}/applications/pipecat-voice-assistant.desktop"

case ${1:-} in
  install)
    mkdir -p "$(dirname "$entry")"
    cat >"$entry" <<ENTRY
[Desktop Entry]
Type=Application
Name=Voice assistant
Comment=Open the voice assistant; the microphone stays off until you click
Exec="$ROOT/scripts/open.sh"
Icon=$ROOT/client/src/icon.png
Terminal=false
Categories=Utility;
ENTRY
    echo "Added $entry"
    ;;
  remove)
    if grep -qxF "Exec=\"$ROOT/scripts/open.sh\"" "$entry" 2>/dev/null; then
      rm -f -- "${entry:?}"
      echo "Removed $entry"
    fi
    ;;
  *) echo "Usage: $0 install|remove"; exit 2 ;;
esac
