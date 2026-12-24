#!/usr/bin/env bash
# One-shot install for Omarchy (Arch) with an NVIDIA GPU. Safe to re-run.
# It asks before anything that needs sudo, and never enables services,
# changes the firewall or edits Ollama's configuration.
set -euo pipefail
source "$(dirname "$0")/env.sh"
OLLAMA_MODEL="${OLLAMA_MODEL:-qwen3.5:4b}"

confirm() {
  local reply
  read -rp "$1 [y/N] " reply || return 1
  [[ $reply == [yY]* ]]
}

command -v pacman >/dev/null || { echo "This installer supports Omarchy/Arch only."; exit 1; }
nvidia-smi >/dev/null 2>&1 || { echo "No working NVIDIA driver (nvidia-smi failed). Set that up first."; exit 1; }

missing=()
for pkg in uv curl git; do command -v "$pkg" >/dev/null || missing+=("$pkg"); done
command -v npm >/dev/null || missing+=(nodejs npm)
command -v ollama >/dev/null || missing+=(ollama-cuda)
if ((${#missing[@]})); then
  echo "Missing system packages: ${missing[*]}"
  confirm "Install them with 'sudo pacman -S --needed'?" || exit 1
  sudo pacman -S --needed "${missing[@]}"
fi

ollama_up() { curl -sf -m 3 http://127.0.0.1:11434/api/version >/dev/null; }
if ! ollama_up; then
  confirm "Ollama isn't running. Start it now with 'sudo systemctl start ollama' (not enabled at boot)?" || exit 1
  sudo systemctl start ollama
  for _ in $(seq 30); do ollama_up && break; sleep 1; done
  ollama_up || { echo "Ollama did not start."; exit 1; }
fi

ollama show "$OLLAMA_MODEL" >/dev/null 2>&1 || ollama pull "$OLLAMA_MODEL"
if [[ $OLLAMA_MODEL == qwen3.5:4b ]] && ! ollama list | grep -q '^qwen3.5:4b .*e0b8c85c75aa'; then
  echo "Note: qwen3.5:4b differs from the verified build (e0b8c85c75aa)."
fi

(cd "$ROOT/server" && uv sync --frozen --no-dev)
"$ROOT/scripts/fetch_models.sh"
"$ROOT/scripts/build_client.sh"
echo "Installed. Run $ROOT/start.sh"
