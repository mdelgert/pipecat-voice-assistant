#!/usr/bin/env bash
# One-shot native install, for Omarchy only: get the code, then run install.sh.
#   bash -c "$(curl -fsSL https://raw.githubusercontent.com/mdelgert/pipecat-voice-assistant/master/scripts/get-native.sh)"
# Safe to re-run: an existing checkout is updated with update.sh, and settings,
# keys and chats are left alone. Options are install.sh's, given after a `--`:
#   bash -c "$(curl -fsSL .../get-native.sh)" -- --launcher
# VOICE_DIR chooses the folder (default ~/pipecat-voice-assistant).
set -euo pipefail

REPO="${VOICE_REPO:-https://github.com/mdelgert/pipecat-voice-assistant.git}"
RAW=https://raw.githubusercontent.com/mdelgert/pipecat-voice-assistant/master

die() { printf '%s\n' "$*" >&2; exit 1; }

omarchy() {
  command -v pacman >/dev/null &&
    grep -qx 'ID="\?omarchy"\?' "${VOICE_OS_RELEASE:-/etc/os-release}" 2>/dev/null
}

main() {
  if ! omarchy; then
    die "The native installer is for Omarchy only. On other Linux systems, use the Docker installer:
  bash -c \"\$(curl -fsSL $RAW/scripts/get-docker.sh)\""
  fi
  command -v git >/dev/null || die "git is missing: sudo pacman -S git"

  local dir="${VOICE_DIR:-$HOME/pipecat-voice-assistant}"
  local args=("$@") update=() other=0
  while (($#)); do
    case $1 in
      --ref) update+=(--ref "${2:?--ref needs a tag, branch or commit}"); shift ;;
      --yes) update+=(--yes) ;;
      *) other=1 ;;
    esac
    shift
  done

  if [[ ! -e $dir ]] || [[ -d $dir && -z $(ls -A "$dir") ]]; then
    echo "Getting the code into $dir"
    git clone --quiet "$REPO" "$dir"
    exec "$dir/install.sh" "${args[@]}"
  fi

  [[ -d $dir/.git || -f $dir/.git ]] && [[ -x $dir/install.sh && -x $dir/update.sh ]] ||
    die "$dir exists and is not a checkout of this project. Move it, or set VOICE_DIR."
  local origin
  origin=$(git -C "$dir" remote get-url origin 2>/dev/null || true)
  [[ $origin == "$REPO" || ${origin%.git} == *[/:]mdelgert/pipecat-voice-assistant ]] ||
    die "$dir is a checkout of something else. Move it, or set VOICE_DIR."
  echo "Updating the install in $dir"
  "$dir/update.sh" "${update[@]}"
  # update.sh takes only --ref and --yes; the rest belong to install.sh.
  ((!other)) || exec "$dir/install.sh" "${args[@]}"
}

main "$@"
