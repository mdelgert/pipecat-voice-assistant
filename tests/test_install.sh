#!/usr/bin/env bash
# The install scripts, against a throwaway home and stand-in system commands.
# Nothing is installed, downloaded or started.   tests/test_install.sh
set -uo pipefail
src="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf -- "${work:?}"' EXIT
failed=0
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; failed=1; fi; }

copy="$work/checkout" bin="$work/bin"
mkdir -p "$copy" "$bin" "$work/config" "$work/data" "$work/state"
git -C "$src" ls-files -z --cached --others --exclude-standard | (cd "$src" && xargs -0 cp --parents -t "$copy")
export XDG_CONFIG_HOME="$work/config" XDG_DATA_HOME="$work/data" XDG_STATE_HOME="$work/state"
export LOG="$work/calls"
unset VOICE_CONFIG PORT VOICE_IDLE_SECONDS LLM_BASE_URL LLM_MODEL LLM_API_KEY LLM_REASONING_EFFORT MCP_CONFIG

stub() { printf '#!/usr/bin/env bash\n%s\n' "$2" >"$bin/$1"; chmod +x "$bin/$1"; }
for name in pacman uv curl git npm claude hyprctl google-chrome-stable; do stub "$name" 'exit 0'; done
stub nvidia-smi 'echo "16000, 12000, Test GPU"'
stub df 'printf "Avail\n99000000\n"'  # not this machine's free space
stub systemctl 'echo "systemctl $*" >>"$LOG"; [[ $* == *is-active* ]] && exit 1; exit 0'
stub loginctl 'echo "${LINGER:-yes}"'
stub sudo 'echo "sudo $*" >>"$LOG"'
stub ollama 'echo "ollama $*" >>"$LOG"'
real_path=$PATH
export PATH="$bin:$PATH"

export HOME="$work/home"
mkdir -p "$HOME"

# ---------- preflight ----------
out="$("$copy/scripts/preflight.sh" 2>&1)"; code=$?
check "preflight passes on a suitable machine" '((code == 0))'
((code == 0)) || echo "$out"
stub nvidia-smi 'exit 9'
out="$("$copy/scripts/preflight.sh")"; code=$?
check "no GPU driver fails" '((code == 1)) && grep -q "FAIL  no working NVIDIA" <<<"$out"'
stub nvidia-smi 'echo "16000, 12000, Test GPU"'

# ---------- saved settings ----------
config="$work/config/pipecat-voice-assistant/config.env"
mkdir -p "$(dirname "$config")"
printf 'PORT=7999\nLLM_MODEL=m\nVOICE_IDLE_SECONDS=$(touch %s/ran)\n' "$work" >"$config"
read_env() { (source "$copy/env.sh" && printf '%s|%s' "$PORT" "$LLM_MODEL"); }
check "settings are loaded" '[[ $(read_env) == "7999|m" ]]'
check "settings are data, never run" '[[ ! -e $work/ran ]]'
check "the environment wins" '[[ $(PORT=7001 read_env) == "7001|m" ]]'

# ---------- installer ----------
printf 'KOKORO_VOICE=am_michael\n' >"$config"
mkdir -p "$copy/server/.venv" "$copy/models/hf"
printf '#!/bin/sh\n' >"$copy/scripts/fetch_models.sh"
printf '#!/bin/sh\n' >"$copy/scripts/build_client.sh"
: >"$LOG"
LLM_BASE_URL=http://127.0.0.1:1234/v1 "$copy/install.sh" --port 7998 </dev/null >"$work/install.log" 2>&1; code=$?
check "install with another model server succeeds" '((code == 0))'
check "and touches neither Ollama nor sudo" '! grep -qE "ollama|sudo" "$LOG"'
check "it saves the port and keeps other settings" \
  'grep -qx PORT=7998 "$config" && grep -qx KOKORO_VOICE=am_michael "$config"'
"$copy/install.sh" </dev/null >"$work/install.log" 2>&1; code=$?
check "the default installs for Ollama" '((code == 0)) && grep -q "^ollama " "$LOG"'
# Ollama installed but not enabled: offered with --yes, only reported without.
stub systemctl 'echo "systemctl $*" >>"$LOG"; [[ $* == "is-enabled ollama" ]] && echo disabled; [[ $* == *is-active* ]] && exit 1; exit 0'
: >"$LOG"
"$copy/install.sh" --yes </dev/null >"$work/install.log" 2>&1; code=$?
check "--yes starts Ollama at boot too" '((code == 0)) && grep -qx "sudo systemctl enable ollama" "$LOG"'
: >"$LOG"
"$copy/install.sh" </dev/null >"$work/install.log" 2>&1; code=$?
check "without consent it only says how" \
  '((code == 0)) && ! grep -q "sudo systemctl enable" "$LOG" && grep -q "does not start at boot" "$work/install.log"'
stub sudo 'echo "sudo $*" >>"$LOG"; exit 1'
"$copy/install.sh" --yes </dev/null >"$work/install.log" 2>&1; code=$?
check "a sudo that needs a password does not stop an install" \
  '((code == 0)) && grep -q "does not start at boot" "$work/install.log"'
stub sudo 'echo "sudo $*" >>"$LOG"'
stub systemctl 'echo "systemctl $*" >>"$LOG"; [[ $* == *is-active* ]] && exit 1; exit 0'
rm -rf -- "${copy:?}/models"
"$copy/install.sh" </dev/null >"$work/install.log" 2>&1; code=$?
check "without consent nothing is downloaded" '((code != 0)) && grep -q "re-run with --yes" "$work/install.log"'
"$copy/install.sh" --nonsense >/dev/null 2>&1; code=$?
check "a bad option is refused" '((code == 2))'

# ---------- launcher, service, uninstall ----------
entry="$work/data/applications/pipecat-voice-assistant.desktop"
unit="$work/config/systemd/user/pipecat-voice-assistant.service"
"$copy/scripts/launcher.sh" install >/dev/null
check "launcher added" 'grep -q "scripts/open.sh" "$entry"'
"$copy/scripts/service.sh" enable >/dev/null
check "service written, running this checkout in the foreground" \
  'grep -qF "ExecStart=\"$copy/start.sh\" --foreground" "$unit" && grep -q "enable --now" "$LOG"'
if PATH=$real_path command -v systemd-analyze >/dev/null; then
  problems="$(PATH=$real_path systemd-analyze --user verify "$unit" 2>&1 | grep -F "pipecat-voice" || true)"
  check "systemd accepts the unit $problems" '[[ -z $problems ]]'
fi
LINGER=no "$copy/scripts/service.sh" enable --boot >/dev/null; code=$?
check "starting with the computer needs lingering" '((code == 1)) && grep -qx WantedBy=graphical-session.target "$unit"'
"$copy/scripts/service.sh" enable --boot >/dev/null
check "--boot starts with the computer and restarts after a failure" \
  'grep -qx WantedBy=default.target "$unit" && ! grep -q graphical-session "$unit" && grep -qx Restart=on-failure "$unit"'
if PATH=$real_path command -v systemd-analyze >/dev/null; then
  problems="$(PATH=$real_path systemd-analyze --user verify "$unit" 2>&1 | grep -F "pipecat-voice" || true)"
  check "systemd accepts that unit too $problems" '[[ -z $problems ]]'
fi

# A saved process number that now belongs to another program must not stop a start.
mkdir -p "$copy/logs"
sleep 30 & other=$!
echo "$other" >"$copy/logs/bot.pid"
out="$(PORT=1 "$copy/start.sh" 2>&1)"
kill "$other"
check "a reused process number does not count as running" '! grep -q "Already running" <<<"$out"'
rm -f -- "${copy:?}/logs/bot.pid"

mkdir -p "$copy/models" "$copy/logs"
echo '{}' >"$work/config/pipecat-voice-assistant/mcp.json"
state="$work/state/pipecat-voice-assistant"
"$copy/uninstall.sh" --yes >/dev/null 2>&1
check "uninstall removes service, launcher and downloads" \
  '[[ ! -e $unit && ! -e $entry && ! -e $copy/models && ! -e $copy/server/.venv ]]'
check "and keeps settings and the checkout" \
  '[[ -f $config && -f $work/config/pipecat-voice-assistant/mcp.json && -f $copy/install.sh ]]'
mkdir -p "$work/data/pipecat-voice-assistant" && touch "$work/data/pipecat-voice-assistant/chats.db"
"$copy/uninstall.sh" --yes >/dev/null 2>&1
check "chat history is kept without purge" '[[ -f $work/data/pipecat-voice-assistant/chats.db ]]'
"$copy/uninstall.sh" --yes --purge >/dev/null 2>&1
check "purge removes settings" '[[ ! -e $config && ! -e $state ]]'
check "and the chat history" '[[ ! -e $work/data/pipecat-voice-assistant/chats.db ]]'

exit $failed
