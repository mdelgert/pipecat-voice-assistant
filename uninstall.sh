#!/usr/bin/env bash
# Remove what install.sh added for this checkout. Leaves the checkout itself,
# Ollama, system packages and anything behind the MCP servers alone.
#   --yes     remove downloads without asking
#   --purge   also remove settings, keys and chat history
set -uo pipefail
source "$(dirname "$0")/env.sh"
yes=0 purge=0
for arg in "$@"; do
  case $arg in
    --yes) yes=1 ;;
    --purge) purge=1 ;;
    *) echo "Usage: $0 [--yes] [--purge]"; exit 2 ;;
  esac
done

confirm() {
  ((yes)) && return 0
  [[ -t 0 ]] || return 1
  local reply
  read -rp "$1 [y/N] " reply || return 1
  [[ $reply == [yY]* ]]
}

"$ROOT/scripts/service.sh" disable
"$ROOT/scripts/launcher.sh" remove
"$ROOT/stop.sh"
if "$ROOT/scripts/offline.sh" status >/dev/null; then
  { confirm "Remove the address that lets voice work without a network, with sudo?" &&
    "$ROOT/scripts/offline.sh" disable; } || echo "To remove it: $ROOT/scripts/offline.sh disable"
fi
if confirm "Delete downloaded packages, models, the built page and logs in $ROOT?"; then
  rm -rf -- "${ROOT:?}/server/.venv" "${ROOT:?}/client/node_modules" "${ROOT:?}/client/dist" \
    "${ROOT:?}/models" "${ROOT:?}/logs"
  echo "Removed downloads."
fi
config="$(dirname "$VOICE_CONFIG")"
state="${XDG_STATE_HOME:-$HOME/.local/state}/pipecat-voice-assistant"
data="${VOICE_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/pipecat-voice-assistant}"
if ((purge)); then
  rm -f -- "${VOICE_CONFIG:?}" "${config:?}/mcp.json" "${config:?}/providers.json" \
    "${config:?}/secrets.json" \
    "${config:?}/instructions.json" "${config:?}/auth.json" "${config:?}/sessions.json" "${config:?}/network.json" \
    "${data:?}/chats.db" "${data:?}/chats.db-wal" "${data:?}/chats.db-shm"
  rm -rf -- "${config:?}/tokens" "${config:?}/oauth"
  rmdir -- "$config" "$state" "$data" 2>/dev/null
  echo "Removed settings and chat history."
else
  echo "Kept settings in $config and chats in $data (--purge removes them)."
fi
echo "To finish, delete $ROOT."
