#!/usr/bin/env bash
# Install on Omarchy (Arch) with an NVIDIA GPU. Safe to re-run.
# It asks before using sudo and before downloading, and never changes the
# firewall or Ollama's configuration. It offers to start Ollama with the computer.
set -euo pipefail

usage() {
  cat <<USAGE
Usage: ./install.sh [options]
  --ref REF         check out this tag, branch or commit first
  --port N          save the port to use (default 7860)
  --launcher        add an application launcher entry
  --service         start the backend at login (the microphone stays off until you click)
  --yes             answer yes to the questions
USAGE
}

main() {
  source "$(dirname "$0")/env.sh"
  local ref="" port="" launcher=0 service=0
  yes=0
  local args=("$@")
  while (($#)); do
    case $1 in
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
  # Ollama is set up only when it is the language model server, as by default.
  local ollama=0
  [[ -n ${LLM_BASE_URL:-} ]] || ollama=1
  [[ -z $port || $port =~ ^[0-9]{2,5}$ ]] || { echo "--port must be a number"; return 2; }

  [[ -z $ref ]] || switch_to "$ref" "${args[@]}"

  "$ROOT/scripts/preflight.sh" || { echo "Fix the failures above, then run this again."; return 1; }

  local missing=() pkg
  for pkg in uv curl git; do command -v "$pkg" >/dev/null || missing+=("$pkg"); done
  command -v npm >/dev/null || missing+=(nodejs npm)
  ((!ollama)) || command -v ollama >/dev/null || missing+=(ollama-cuda)
  if ((${#missing[@]})); then
    confirm "Install ${missing[*]} with 'sudo pacman -S --needed'?" || return 1
    local noconfirm=()
    ((!yes)) || noconfirm=(--noconfirm)
    sudo pacman -S --needed "${noconfirm[@]}" "${missing[@]}"
  fi

  if [[ ! -d $ROOT/server/.venv || ! -d $ROOT/models/hf ]]; then
    confirm "Download Python packages (about 3 GB) and speech models (about 1.9 GB) into $ROOT?" || return 1
  fi
  ((!ollama)) || setup_ollama

  (cd "$ROOT/server" && uv sync --frozen --no-dev)
  # The clock a new install starts with; downloading it later could outlast its first use.
  uvx "$(grep -o 'mcp-server-time==[0-9.]*' "$ROOT/mcp.example.json")" --help >/dev/null ||
    echo "The clock (mcp-server-time) did not download; it is tried again on first use."
  "$ROOT/scripts/fetch_models.sh"
  "$ROOT/scripts/build_client.sh"
  offline_voice

  [[ -z $port ]] || save_config PORT "$port"
  ((!launcher)) || "$ROOT/scripts/launcher.sh" install
  ((!service)) || PORT="${port:-$PORT}" "$ROOT/scripts/service.sh" enable
  echo
  echo "Installed $(cat "$ROOT/VERSION"). Settings: $VOICE_CONFIG"
  echo "Other models and tools are optional: add them under Settings in the page."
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
  local model="${LLM_MODEL:-qwen3.5:4b}" url=http://127.0.0.1:11434
  if ! curl -sf -m 3 "$url/api/version" >/dev/null; then
    confirm "Ollama isn't running. Start it now with 'sudo systemctl start ollama' (not enabled at boot)?" || exit 1
    sudo systemctl start ollama
    for _ in $(seq 30); do curl -sf -m 3 "$url/api/version" >/dev/null && break; sleep 1; done
    curl -sf -m 3 "$url/api/version" >/dev/null || { echo "Ollama did not start."; exit 1; }
  fi
  boot_ollama
  if ! ollama show "$model" >/dev/null 2>&1; then
    confirm "Download the $model language model?" || exit 1
    ollama pull "$model"
  fi
  if [[ $model == qwen3.5:4b ]] && ! ollama list | grep -q '^qwen3.5:4b .*e0b8c85c75aa'; then
    echo "Note: qwen3.5:4b differs from the verified build (e0b8c85c75aa)."
  fi
}

# Without this the default model is gone after a reboot. A user service cannot
# depend on a system one, so it has to be enabled itself. Never stops an install.
boot_ollama() {
  [[ $(systemctl is-enabled ollama 2>/dev/null) == disabled ]] || return 0
  # Only where sudo can be answered: a terminal, or no password needed.
  if [[ -t 0 ]] || sudo -n true 2>/dev/null; then
    confirm "Start Ollama at boot with 'sudo systemctl enable ollama'?" &&
      sudo systemctl enable ollama && return 0
  fi
  echo "Ollama does not start at boot. Enable it with: sudo systemctl enable ollama"
}

# Never stops an install: voice needs this only while no network is connected.
offline_voice() {
  ! "$ROOT/scripts/offline.sh" status >/dev/null || return 0
  # Only where sudo can be answered: a terminal, or agreed to and no password needed.
  if [[ -t 0 ]] || { ((yes)) && sudo -n true 2>/dev/null; }; then
    confirm "Let voice work with no network connected? It adds a local network address, with sudo." &&
      "$ROOT/scripts/offline.sh" enable && return 0
  fi
  echo "Voice needs a network connection, even on this computer. To use it without one: $ROOT/scripts/offline.sh enable"
}

# Keep what the user already set; replace only this key.
save_config() {
  local key=$1 value=$2 old_umask
  old_umask=$(umask)
  umask 077
  mkdir -p "$(dirname "$VOICE_CONFIG")"
  [[ -f $VOICE_CONFIG ]] || printf '# Settings for the voice assistant. See config.env.example.\n' >"$VOICE_CONFIG"
  if grep -q "^$key=" "$VOICE_CONFIG"; then
    sed -i "s|^$key=.*|$key=$value|" "$VOICE_CONFIG"
  else
    printf '%s=%s\n' "$key" "$value" >>"$VOICE_CONFIG"
  fi
  chmod 600 "$VOICE_CONFIG" # it can hold an API key
  umask "$old_umask"
}

main "$@"
exit
