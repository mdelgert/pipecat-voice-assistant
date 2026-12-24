#!/usr/bin/env bash
# Remove what install.sh added for this checkout. Leaves the checkout itself, T3 Code,
# its threads, Ollama and system packages alone.
#   --yes     remove downloads without asking
#   --purge   also remove saved settings and the voice thread's record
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
if [[ -f $ROOT/logs/t3-developer ]]; then
  echo "The T3 voice thread's tools could not be locked; keeping downloads and logs. See $ROOT/logs/t3-developer"
  exit 1
fi
if confirm "Delete downloaded packages, models, the built page and logs in $ROOT?"; then
  rm -rf -- "${ROOT:?}/server/.venv" "${ROOT:?}/client/node_modules" "${ROOT:?}/client/dist" \
    "${ROOT:?}/models" "${ROOT:?}/logs"
  echo "Removed downloads."
fi
config="$(dirname "$VOICE_CONFIG")"
state="${T3_STATE_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/pipecat-voice-assistant}"
if ((purge)); then
  rm -f -- "${VOICE_CONFIG:?}" "${state:?}/t3-thread.json" "${state:?}/t3-attachment.json"
  rmdir -- "$config" "$state" 2>/dev/null
  echo "Removed settings and state."
else
  echo "Kept settings in $config and state in $state (--purge removes them)."
fi
echo "To finish, delete $ROOT."
