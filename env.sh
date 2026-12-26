# shellcheck shell=bash
# Sourced by the scripts: saved settings, plus model caches and CUDA libraries kept inside the project.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export VOICE_CONFIG="${VOICE_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/pipecat-voice-assistant/config.env}"

# The saved settings are read as data, never run. The environment wins over them.
# T3_ALLOW_TOOLS is deliberately not among them: tools are never on by saved default.
load_config() {
  local key value
  [[ -f $VOICE_CONFIG ]] || return 0
  while IFS='=' read -r key value || [[ -n $key ]]; do
    case $key in
      VOICE_MODE | PORT | VOICE_IDLE_SECONDS | KOKORO_VOICE | WHISPER_MODEL | \
        OLLAMA_MODEL | OLLAMA_URL | T3_URL | T3_MODEL)
        [[ -n ${!key:-} ]] || export "$key=$value"
        ;;
    esac
  done <"$VOICE_CONFIG"
}
load_config

export HF_HOME="$ROOT/models/hf"
export HF_HUB_DISABLE_TELEMETRY=1
export ORT_DISABLE_TELEMETRY=1  # ONNX Runtime otherwise reports to Microsoft
SITE="$(echo "$ROOT"/server/.venv/lib/python*/site-packages)"
export LD_LIBRARY_PATH="$SITE/nvidia/cublas/lib:$SITE/nvidia/cudnn/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export PORT="${PORT:-7860}"
UNIT=pipecat-voice-assistant.service

# True if the installed user service belongs to this checkout.
our_service() {
  grep -qxF "WorkingDirectory=$ROOT" "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$UNIT" 2>/dev/null
}

if [ -x "$HOME/.t3/runtime/versions/0.1.17/t3" ]; then
  export PATH="$HOME/.t3/runtime/versions/0.1.17:$PATH"
fi
