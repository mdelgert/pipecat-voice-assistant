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
unset DISPLAY WAYLAND_DISPLAY TZ VOICE_IMAGE # no real browser
export VOICE_UNIT_ROOT="$work/system-root" # not this machine's /etc
mkdir -p "$VOICE_UNIT_ROOT/etc/systemd/system"
unset VOICE_CONFIG PORT VOICE_IDLE_SECONDS LLM_BASE_URL LLM_MODEL LLM_API_KEY LLM_REASONING_EFFORT MCP_CONFIG

stub() { printf '#!/usr/bin/env bash\n%s\n' "$2" >"$bin/$1"; chmod +x "$bin/$1"; }
for name in pacman uv uvx curl git npm claude hyprctl google-chrome-stable; do stub "$name" 'exit 0'; done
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
offline="$VOICE_UNIT_ROOT/etc/systemd/system/pipecat-voice-offline.service"
stub sudo '[[ $1 != -n ]] || exit 1; echo "sudo $*" >>"$LOG"'
"$copy/install.sh" --yes </dev/null >"$work/install.log" 2>&1; code=$?
check "voice without a network is only explained when sudo needs a password" \
  '((code == 0)) && ! grep -q "sudo.*voice-offline" "$LOG" && grep -q "offline.sh enable" "$work/install.log"'
stub sudo 'echo "sudo $*" >>"$LOG"; case $1 in install | rm) "$@" ;; esac'
"$copy/install.sh" --yes </dev/null >"$work/install.log" 2>&1; code=$?
check "and set up with --yes otherwise" \
  '((code == 0)) && [[ -f $offline ]] && grep -q "sudo systemctl enable --now pipecat-voice-offline.service" "$LOG"'
: >"$LOG"; "$copy/install.sh" --yes </dev/null >"$work/install.log" 2>&1
check "once" '! grep -q voice-offline "$LOG"'
if PATH=$real_path command -v systemd-analyze >/dev/null; then
  problems="$(PATH=$real_path systemd-analyze verify "$offline" 2>&1 | grep -F "pipecat-voice" || true)"
  check "systemd accepts its unit $problems" '[[ -z $problems ]]'
fi
stub sudo 'echo "sudo $*" >>"$LOG"'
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
stub sudo 'echo "sudo $*" >>"$LOG"; [[ $1 != rm ]] || "$@"'
"$copy/uninstall.sh" --yes >/dev/null 2>&1
stub sudo 'echo "sudo $*" >>"$LOG"'
check "uninstall removes service, launcher and downloads" \
  '[[ ! -e $unit && ! -e $entry && ! -e $copy/models && ! -e $copy/server/.venv ]]'
check "and the offline address" '[[ ! -e $offline ]] && grep -q "sudo systemctl disable --now pipecat-voice-offline" "$LOG"'
check "and keeps settings and the checkout" \
  '[[ -f $config && -f $work/config/pipecat-voice-assistant/mcp.json && -f $copy/install.sh ]]'
mkdir -p "$work/data/pipecat-voice-assistant" && touch "$work/data/pipecat-voice-assistant/chats.db"
"$copy/uninstall.sh" --yes >/dev/null 2>&1
check "chat history is kept without purge" '[[ -f $work/data/pipecat-voice-assistant/chats.db ]]'
"$copy/uninstall.sh" --yes --purge >/dev/null 2>&1
check "purge removes settings" '[[ ! -e $config && ! -e $state ]]'
check "and the chat history" '[[ ! -e $work/data/pipecat-voice-assistant/chats.db ]]'

# ---------- one-shot native installer ----------
os_release="$work/os-release"
echo 'ID=arch' >"$os_release"
out="$(VOICE_OS_RELEASE=$os_release VOICE_DIR=$work/native bash "$src/scripts/get-native.sh" 2>&1)"; code=$?
check "native one-shot refuses other systems and names Docker" \
  '((code == 1)) && grep -q get-docker.sh <<<"$out" && [[ ! -e $work/native ]]'
echo 'ID=omarchy' >"$os_release"
origin="$work/origin"
mkdir -p "$origin"
printf '#!/bin/sh\necho "install $*" >>"$LOG"\n' >"$origin/install.sh"
printf '#!/bin/sh\necho "update $*" >>"$LOG"\n' >"$origin/update.sh"
chmod +x "$origin"/*.sh
PATH=$real_path git -C "$origin" init -q
PATH=$real_path git -C "$origin" add . 
PATH=$real_path git -C "$origin" -c user.name=t -c user.email=t@t commit -qm one
native() { PATH="$bin:$real_path" VOICE_OS_RELEASE=$os_release VOICE_DIR=$work/native VOICE_REPO=$origin \
  bash "$src/scripts/get-native.sh" "$@" >"$work/native.log" 2>&1; }
rm -f -- "${bin:?}/git"
: >"$LOG"; native; code=$?
check "native one-shot clones and installs" '((code == 0)) && grep -qx "install " "$LOG"'
: >"$LOG"; native --yes; code=$?
check "a re-run updates the same checkout" '((code == 0)) && [[ $(cat "$LOG") == "update --yes" ]]'
mkdir -p "$work/other" && touch "$work/other/file"
PATH="$bin:$real_path" VOICE_OS_RELEASE=$os_release VOICE_DIR=$work/other bash "$src/scripts/get-native.sh" >/dev/null 2>&1; code=$?
check "an unrelated folder is left alone" '((code == 1)) && [[ -f $work/other/file ]]'

# ---------- one-shot Docker installer ----------
stub docker 'echo "docker $*" >>"$LOG"
case $1 in
  info) echo "cdi: nvidia.com/gpu=all" ;;
  ps) ;;
esac
exit 0'
stub curl 'out=""; url=""
while (($#)); do case $1 in -o) out=$2; shift ;; -m) shift ;; -*) ;; *) url=$1 ;; esac; shift; done
if [[ $url == file://* ]]; then cp "${url#file://}" "$out"; fi'
stub ss 'exit 0'
mkdir -p "$work/raw/master" && cp "$src/compose.yaml" "$src/compose.amd.yaml" "$work/raw/master/"
dockerdir="$work/docker"
get_docker() { PATH="$bin:$real_path" VOICE_RAW="file://$work/raw" VOICE_DOCKER_DIR=$dockerdir \
  bash "$src/scripts/get-docker.sh" "$@" >"$work/docker.log" 2>&1; }
: >"$LOG"; get_docker; code=$?
check "Docker one-shot pulls and starts without building" \
  '((code == 0)) && grep -q " pull" "$LOG" && grep -q "up -d --no-build" "$LOG" && ! grep -qE "docker .*(build |--build$)" "$LOG"'
check "with the published image, private settings and no network exposure" \
  'grep -qx "VOICE_IMAGE=ghcr.io/mdelgert/pipecat-voice-assistant:latest" "$dockerdir/.env" &&
   [[ $(stat -c %a "$dockerdir/.env") == 600 ]] && ! grep -q VOICE_HOST "$dockerdir/.env"'
echo 'VOICE_HOSTS=voice.example.com' >>"$dockerdir/.env"
get_docker --port 7890 --tag 9.9.9; get_docker; code=$?
check "a re-run keeps settings, port and version" \
  '((code == 0)) && grep -qx VOICE_HOSTS=voice.example.com "$dockerdir/.env" && grep -qx PORT=7890 "$dockerdir/.env" &&
   grep -q ":9.9.9$" "$dockerdir/.env" && (( $(grep -c ^PORT= "$dockerdir/.env") == 1 ))'
check "and never removes volumes" '! grep -qE "down|volume" "$LOG"'
for url in http://192.168.1.20:11434/v1 http://ollama:11434/v1 https://models.example/v1; do
  get_docker --llm-url "$url"; code=$?
  check "the model server $url is accepted" '((code == 0)) && grep -qxF "LLM_BASE_URL=$url" "$dockerdir/.env"'
done
for url in file:///etc/passwd http:// 'http://a b/v1'; do
  get_docker --llm-url "$url"; code=$?
  check "the model server '$url' is refused" '((code != 0)) && grep -q "must be an http" "$work/docker.log"'
done
stub docker 'case $1 in info) echo nothing ;; esac; exit 0'
get_docker; code=$?
check "without the NVIDIA runtime it stops" '((code != 0)) && grep -qE "Container Toolkit|does not offer the NVIDIA GPU" "$work/docker.log"'

# ---------- a computer with nothing on it yet ----------
# Only these real commands, so that this machine's own Docker or driver is not found.
tools="$work/tools" fresh="$work/fresh" sys="$work/system"
mkdir -p "$tools" "$fresh" "$sys/etc" "$sys/dev/dri"
for name in awk bash cat chmod cmp cp cut df env getent grep head id install mkdir mktemp mv rm sed \
  seq setsid sh sleep sort stat tail touch tr uname; do
  ln -s "$(PATH=$real_path type -P "$name")" "$tools/$name"
done
card() { # card PCI-VENDOR...: the display devices this computer has
  rm -rf -- "${sys:?}/sys"
  local id=0 vendor
  for vendor in "$@"; do
    id=$((id + 1))
    mkdir -p "$sys/sys/bus/pci/devices/$id"
    echo 0x030000 >"$sys/sys/bus/pci/devices/$id/class"
    echo "$vendor" >"$sys/sys/bus/pci/devices/$id/vendor"
  done
}
put() { printf '#!/usr/bin/env bash\n%s\n' "$2" >"$fresh/$1"; chmod +x "$fresh/$1"; }
bare() { # a new computer: Arch, no Docker, no driver, no Ollama
  rm -f -- "${fresh:?}"/*
  rm -rf -- "${work:?}/new"
  : >"$LOG"
  echo 'ID=arch' >"$sys/etc/os-release"
  : >"$sys/dev/kfd"
  cp "$bin/curl" "$fresh/curl"
  # No Ollama answers; everything else does.
  sed -i '2i [[ $* != *11434* ]] || exit 7' "$fresh/curl"
  for name in xdg-open pacman; do put "$name" "echo \"$name \$*\" >>\"\$LOG\""; done
  put ss 'exit 0'
  put timedatectl 'echo Europe/Oslo'
  put systemctl 'exit 0'
  # Installing Docker or the toolkit makes them appear.
  put sudo 'echo "sudo $*" >>"$LOG"
case "$*" in
  *"docker docker-compose"* | "sh "*) cp "$FRESH/../docker-stub" "$FRESH/docker" ;;
  *nvidia-container-toolkit*) printf "#!/bin/sh\n" >"$FRESH/nvidia-ctk"; chmod +x "$FRESH/nvidia-ctk" ;;
  "nvidia-ctk cdi generate"*) touch "$FRESH/../cdi" ;;
esac'
  rm -f -- "$work/cdi"
}
printf '#!/usr/bin/env bash\n%s\n' 'echo "docker $*" >>"$LOG"
[[ $1 != info || ! -e $FRESH/../cdi ]] || echo "cdi: nvidia.com/gpu=all"
exit 0' >"$work/docker-stub"
chmod +x "$work/docker-stub"
fresh_install() { FRESH=$fresh PATH="$fresh:$tools" DISPLAY=:9 VOICE_SYSTEM=$sys VOICE_RAW="file://$work/raw" \
  VOICE_DOCKER_DIR=$work/new bash "$src/scripts/get-docker.sh" "$@" </dev/null >"$work/new.log" 2>&1; }
env_has() { grep -qx "$1" "$work/new/.env"; }

bare; card 0x8086; fresh_install --yes; code=$?
check "without an NVIDIA or AMD card nothing is installed" \
  '((code == 1)) && grep -q "No NVIDIA or AMD" "$work/new.log" && ! grep -q sudo "$LOG"'
bare; card 0x1002; fresh_install; code=$?
check "Docker is not installed without a yes; its page opens" \
  '((code == 1)) && ! grep -q sudo "$LOG" && { sleep 1; grep -q "xdg-open https://docs.docker.com/engine/install/" "$LOG"; }'
bare; card 0x1002; fresh_install --yes; code=$?
check "an AMD card is found, and Docker and Ollama are set up for it" \
  '((code == 0)) && grep -q "sudo pacman .*docker docker-compose" "$LOG" &&
   env_has "VOICE_IMAGE=.*:latest-rocm" && env_has COMPOSE_PROFILES=ollama &&
   grep -q "ollama ollama pull qwen3.5:4b" "$LOG" && ! grep -q nvidia "$LOG"'
((code == 0)) || cat "$work/new.log"
check "the clock gets this computer's time zone" 'env_has TZ=Europe/Oslo'
check "the page opens at the end" 'sleep 1; grep -q "xdg-open http://localhost:7860/client/" "$LOG"'
bare; card 0x1002 0x10de; put nvidia-smi 'echo 16000'; fresh_install --yes --no-open; code=$?
check "NVIDIA comes before AMD graphics, and its toolkit is installed" \
  '((code == 0)) && grep -q "sudo pacman .*nvidia-container-toolkit" "$LOG" &&
   grep -q "sudo nvidia-ctk cdi generate" "$LOG" && env_has "VOICE_IMAGE=.*:latest"'
((code == 0)) || cat "$work/new.log"
check "--no-open opens nothing" 'sleep 1; ! grep -q xdg-open "$LOG"'
bare; card 0x10de; fresh_install --yes; code=$?
check "a missing NVIDIA driver is explained, not installed" \
  '((code == 1)) && grep -q "driver is not working" "$work/new.log" && ! grep -q "toolkit" "$LOG"'
bare; card; put uname '[[ $1 == -s ]] && echo Linux || echo 6.6.0-microsoft-standard-WSL2'; fresh_install --yes --nvidia; code=$?
check "in WSL the driver comes from Windows" \
  '((code == 1)) && grep -q "comes from Windows" "$work/new.log" && ! grep -q ubuntu-drivers "$work/new.log"'
bare; card 0x1002; VOICE_WINDOWS=1 fresh_install --yes; code=$?
check "the Windows installer says the last words itself" '((code == 0)) && ! grep -q "Ready:" "$work/new.log"'
bare; card 0x1002; echo 'ID=ubuntu' >"$sys/etc/os-release"; rm "$fresh/pacman"; fresh_install --yes; code=$?
check "Ubuntu gets Docker from Docker's script" '((code == 0)) && grep -q "sudo sh " "$LOG"'
bare; card 0x1002; echo 'ID=other' >"$sys/etc/os-release"; rm "$fresh/pacman"; fresh_install --yes; code=$?
check "an unknown system is sent to Docker's page" \
  '((code == 1)) && ! grep -q sudo "$LOG" && grep -q "docs.docker.com/engine/install" "$work/new.log"'
bare; card 0x1002; put ss '[[ $* != *:7860* ]] || echo LISTEN'; fresh_install --yes; code=$?
check "a port in use is replaced by the next free one" '((code == 0)) && env_has PORT=7861'
bare; card 0x1002; fresh_install --yes --llm-url https://models.example/v1 --llm-model m; code=$?
check "with another model server Ollama is not added" \
  '((code == 0)) && ! grep -q "ollama pull" "$LOG" && ! grep -q COMPOSE_PROFILES "$work/new/.env"'
bare; card 0x1002; fresh_install --yes; : >"$LOG"; echo COMPOSE_PROFILES= >>"$work/new/.env"
put docker 'echo "docker $*" >>"$LOG"; [[ $1 != ps ]] || echo abc; [[ $* != *Config.Image* ]] || echo x-rocm; exit 0'
fresh_install --yes; code=$?
check "an update does not add Ollama to an install without it" \
  '((code == 0)) && ! grep -q "ollama pull" "$LOG" && grep -q " pull" "$LOG"'

exit $failed
