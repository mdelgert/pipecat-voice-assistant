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
export T3_HOME="$work/t3" LOG="$work/calls"
unset VOICE_CONFIG VOICE_MODE PORT VOICE_IDLE_SECONDS T3_URL T3_STATE_DIR T3_ALLOW_TOOLS

stub() { printf '#!/usr/bin/env bash\n%s\n' "$2" >"$bin/$1"; chmod +x "$bin/$1"; }
for name in pacman uv curl git npm claude hyprctl google-chrome-stable; do stub "$name" 'exit 0'; done
stub nvidia-smi 'echo "16000, 12000, Test GPU"'
stub t3 'echo "t3 v${FAKE_T3_VERSION:-0.1.17}"'
stub systemctl 'echo "systemctl $*" >>"$LOG"; [[ $* == *is-active* ]] && exit 1; exit 0'
stub sudo 'echo "sudo $*" >>"$LOG"'
stub ollama 'echo "ollama $*" >>"$LOG"'
real_path=$PATH
export PATH="$bin:$PATH"

# ---------- preflight ----------
out="$("$copy/scripts/preflight.sh" --mode t3 2>&1)"; code=$?
check "preflight passes on a suitable machine" '((code == 0))'
check "T3-only preflight never asks for Ollama" '! grep -qi ollama <<<"$out"'
out="$(FAKE_T3_VERSION=9.9.9 "$copy/scripts/preflight.sh" --mode t3)"; code=$?
check "an untested T3 version fails, and says so" '((code == 1)) && grep -q "FAIL  T3 Code 9.9.9" <<<"$out"'
stub nvidia-smi 'exit 9'
out="$("$copy/scripts/preflight.sh" --mode t3)"; code=$?
check "no GPU driver fails" '((code == 1)) && grep -q "FAIL  no working NVIDIA" <<<"$out"'
stub nvidia-smi 'echo "16000, 12000, Test GPU"'
stub curl 'exit 7'
out="$("$copy/scripts/preflight.sh" --mode t3)"; code=$?
check "T3 not running fails" '((code == 1)) && grep -q "FAIL  T3 Code is not running" <<<"$out"'
stub curl 'exit 0'

# ---------- saved settings ----------
config="$work/config/pipecat-voice-assistant/config.env"
mkdir -p "$(dirname "$config")"
printf 'VOICE_MODE=t3\nPORT=7999\nT3_ALLOW_TOOLS=1\nVOICE_IDLE_SECONDS=$(touch %s/ran)\n' "$work" >"$config"
read_env() { (source "$copy/env.sh" && printf '%s|%s|%s' "$VOICE_MODE" "$PORT" "${T3_ALLOW_TOOLS:-unset}"); }
check "settings are loaded, tools never from the file" '[[ $(read_env) == "t3|7999|unset" ]]'
check "settings are data, never run" '[[ ! -e $work/ran ]]'
check "the environment wins" '[[ $(PORT=7001 read_env) == "t3|7001|unset" ]]'

# ---------- installer ----------
printf 'VOICE_MODE=local\nKOKORO_VOICE=am_michael\n' >"$config"
mkdir -p "$copy/server/.venv" "$copy/models/hf"
printf '#!/bin/sh\n' >"$copy/scripts/fetch_models.sh"
printf '#!/bin/sh\n' >"$copy/scripts/build_client.sh"
: >"$LOG"
"$copy/install.sh" --mode t3 --port 7998 </dev/null >"$work/install.log" 2>&1; code=$?
check "T3-only install succeeds" '((code == 0))'
check "and touches neither Ollama nor sudo" '! grep -qE "ollama|sudo" "$LOG"'
check "it saves mode and port and keeps other settings" \
  'grep -qx VOICE_MODE=t3 "$config" && grep -qx PORT=7998 "$config" && grep -qx KOKORO_VOICE=am_michael "$config"'
"$copy/install.sh" --mode t3 </dev/null >/dev/null 2>&1
check "running it again changes nothing" '[[ $(grep -c VOICE_MODE "$config") == 1 ]]'
rm -rf -- "${copy:?}/models"
"$copy/install.sh" --mode t3 </dev/null >"$work/install.log" 2>&1; code=$?
check "without consent nothing is downloaded" '((code != 0)) && grep -q "re-run with --yes" "$work/install.log"'
"$copy/install.sh" --mode nonsense >/dev/null 2>&1; code=$?
check "a bad option is refused" '((code == 2))'

# ---------- launcher, service, uninstall ----------
entry="$work/data/applications/pipecat-voice-assistant.desktop"
unit="$work/config/systemd/user/pipecat-voice-assistant.service"
"$copy/scripts/launcher.sh" install >/dev/null
check "launcher added" 'grep -q "scripts/open.sh" "$entry"'
"$copy/scripts/service.sh" enable >/dev/null
check "service written, running this checkout in the foreground" \
  'grep -qF "ExecStart=\"$copy/start.sh\" --foreground" "$unit" && grep -q "enable --now" "$LOG"'
check "the service never allows tools" '! grep -q T3_ALLOW_TOOLS "$unit"'
if PATH=$real_path command -v systemd-analyze >/dev/null; then
  problems="$(PATH=$real_path systemd-analyze --user verify "$unit" 2>&1 | grep -F "pipecat-voice" || true)"
  check "systemd accepts the unit $problems" '[[ -z $problems ]]'
fi
mkdir -p "$copy/models" "$copy/logs" "$work/state/pipecat-voice-assistant"
echo '{}' >"$work/state/pipecat-voice-assistant/t3-thread.json"
"$copy/uninstall.sh" --yes >/dev/null 2>&1
check "uninstall removes service, launcher and downloads" \
  '[[ ! -e $unit && ! -e $entry && ! -e $copy/models && ! -e $copy/server/.venv ]]'
check "and keeps settings, state and the checkout" \
  '[[ -f $config && -f $work/state/pipecat-voice-assistant/t3-thread.json && -f $copy/install.sh ]]'
"$copy/uninstall.sh" --yes --purge >/dev/null 2>&1
check "purge removes settings and state" '[[ ! -e $config && ! -e $work/state/pipecat-voice-assistant ]]'

exit $failed
