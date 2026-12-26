# shellcheck shell=bash
# Sourced by the scripts: saved settings, plus model caches and CUDA libraries kept inside the project.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export VOICE_CONFIG="${VOICE_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/pipecat-voice-assistant/config.env}"

# The saved settings are read as data, never run. The environment wins over them.
load_config() {
  local key value
  [[ -f $VOICE_CONFIG ]] || return 0
  while IFS='=' read -r key value || [[ -n $key ]]; do
    case $key in
      PORT | VOICE_IDLE_SECONDS | KOKORO_VOICE | WHISPER_MODEL | \
        LLM_BASE_URL | LLM_MODEL | LLM_API_KEY | LLM_REASONING_EFFORT | MCP_CONFIG | \
        VOICE_HOST | VOICE_HOSTS | PIPECAT_ICE_SERVERS | FORWARDED_ALLOW_IPS)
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
export VOICE_HOST="${VOICE_HOST:-127.0.0.1}" # this computer only, unless told otherwise
case $VOICE_HOST in # where this computer reaches its own server
  127.* | localhost | ::1 | 0.0.0.0 | ::) export LOCAL_HOST=localhost ;;
  *) export LOCAL_HOST=$VOICE_HOST ;;
esac
UNIT=pipecat-voice-assistant.service

# True if the installed user service belongs to this checkout.
our_service() {
  grep -qxF "WorkingDirectory=$ROOT" "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$UNIT" 2>/dev/null
}

if [ -x "$HOME/.t3/runtime/versions/0.1.17/t3" ]; then
  export PATH="$HOME/.t3/runtime/versions/0.1.17:$PATH"
fi
