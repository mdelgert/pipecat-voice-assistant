#!/usr/bin/env bash
# Install on Omarchy (Arch) with an NVIDIA GPU. Safe to re-run.
# It asks before using sudo and before downloading, and never changes the
# firewall, T3 Code or Ollama's configuration.
set -euo pipefail

usage() {
  cat <<USAGE
Usage: ./install.sh [options]
  --mode t3|local   t3 (default): T3 Code answers; no Ollama. local: Qwen in Ollama answers.
  --ref REF         check out this tag, branch or commit first
  --port N          save the port to use (default 7860)
  --launcher        add an application launcher entry
  --service         start the backend at login (the microphone stays off until you click)
  --yes             answer yes to the questions
USAGE
}

main() {
  source "$(dirname "$0")/env.sh"
  local mode="${VOICE_MODE:-t3}" ref="" port="" launcher=0 service=0
  yes=0
  local args=("$@")
  while (($#)); do
    case $1 in
      --mode) mode="${2:?--mode needs t3 or local}"; shift ;;
      --ref) ref="${2:?--ref needs a tag, branch or commit}"; shift ;;
      --port) port="${2:?--port needs a number}"; shift ;;
      --launcher) launcher=1 ;;
      --service) service=1 ;;
      --yes) yes=1 ;;
      -h | --help) usage; return 0 ;;
      *) usage; return 2 ;;
    esac
    shift
  done
  [[ $mode == t3 || $mode == local ]] || { echo "--mode must be t3 or local"; return 2; }
  [[ -z $port || $port =~ ^[0-9]{2,5}$ ]] || { echo "--port must be a number"; return 2; }

  [[ -z $ref ]] || switch_to "$ref" "${args[@]}"

  "$ROOT/scripts/preflight.sh" --mode "$mode" || { echo "Fix the failures above, then run this again."; return 1; }

  local missing=() pkg
  for pkg in uv curl git; do command -v "$pkg" >/dev/null || missing+=("$pkg"); done
  command -v npm >/dev/null || missing+=(nodejs npm)
  [[ $mode != local ]] || command -v ollama >/dev/null || missing+=(ollama-cuda)
  if ((${#missing[@]})); then
    confirm "Install ${missing[*]} with 'sudo pacman -S --needed'?" || return 1
    local noconfirm=()
    ((!yes)) || noconfirm=(--noconfirm)
    sudo pacman -S --needed "${noconfirm[@]}" "${missing[@]}"
  fi

  if [[ ! -d $ROOT/server/.venv || ! -d $ROOT/models/hf ]]; then
    confirm "Download Python packages (about 3 GB) and speech models (about 1.9 GB) into $ROOT?" || return 1
  fi
  [[ $mode != local ]] || setup_ollama

  (cd "$ROOT/server" && uv sync --frozen --no-dev)
  "$ROOT/scripts/fetch_models.sh"
  "$ROOT/scripts/build_client.sh"

  save_config VOICE_MODE "$mode"
  [[ -z $port ]] || save_config PORT "$port"
  ((!launcher)) || "$ROOT/scripts/launcher.sh" install
  ((!service)) || PORT="${port:-$PORT}" VOICE_MODE="$mode" "$ROOT/scripts/service.sh" enable
  echo
  echo "Installed $(cat "$ROOT/VERSION") ($mode mode). Settings: $VOICE_CONFIG"
  ((service)) || echo "Start it with $ROOT/start.sh, then open http://localhost:${port:-$PORT}/client/"
}

confirm() {
  ((yes)) && return 0
  [[ -t 0 ]] || { echo "Not a terminal; re-run with --yes to agree: $1"; return 1; }
  local reply
  read -rp "$1 [y/N] " reply || return 1
  [[ $reply == [yY]* ]]
}

# Check out the wanted version, then run that version's installer.
switch_to() {
  local ref=$1
  shift
  cd "$ROOT"
  [[ -z $(git status --porcelain) ]] || { echo "Local changes in $ROOT; not switching versions."; exit 1; }
  git fetch --tags --quiet || echo "Could not fetch; using what is already here."
  git rev-parse -q --verify "$ref^{commit}" >/dev/null || git rev-parse -q --verify "origin/$ref" >/dev/null ||
    { echo "No such version: $ref"; exit 1; }
  git checkout --quiet "$ref"
  if git symbolic-ref -q HEAD >/dev/null; then
    git pull --ff-only --quiet || echo "Could not update the branch; using what is already here."
  fi
  local rest=()
  while (($#)); do
    if [[ $1 == --ref ]]; then shift 2; continue; fi
    rest+=("$1")
    shift
  done
  exec "$ROOT/install.sh" "${rest[@]}"
}

setup_ollama() {
  local model="${OLLAMA_MODEL:-qwen3.5:4b}" url="${OLLAMA_URL:-http://127.0.0.1:11434}"
  if ! curl -sf -m 3 "$url/api/version" >/dev/null; then
    confirm "Ollama isn't running. Start it now with 'sudo systemctl start ollama' (not enabled at boot)?" || exit 1
    sudo systemctl start ollama
    for _ in $(seq 30); do curl -sf -m 3 "$url/api/version" >/dev/null && break; sleep 1; done
    curl -sf -m 3 "$url/api/version" >/dev/null || { echo "Ollama did not start."; exit 1; }
  fi
  if ! ollama show "$model" >/dev/null 2>&1; then
    confirm "Download the $model language model?" || exit 1
    ollama pull "$model"
  fi
  if [[ $model == qwen3.5:4b ]] && ! ollama list | grep -q '^qwen3.5:4b .*e0b8c85c75aa'; then
    echo "Note: qwen3.5:4b differs from the verified build (e0b8c85c75aa)."
  fi
}

# Keep what the user already set; replace only this key.
save_config() {
  local key=$1 value=$2
  mkdir -p "$(dirname "$VOICE_CONFIG")"
  [[ -f $VOICE_CONFIG ]] || printf '# Settings for the voice assistant. See config.env.example.\n' >"$VOICE_CONFIG"
  if grep -q "^$key=" "$VOICE_CONFIG"; then
    sed -i "s|^$key=.*|$key=$value|" "$VOICE_CONFIG"
  else
    printf '%s=%s\n' "$key" "$value" >>"$VOICE_CONFIG"
  fi
}

main "$@"
exit
