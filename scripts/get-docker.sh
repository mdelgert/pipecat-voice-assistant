#!/usr/bin/env bash
# The one-command install: finds the graphics card, offers to install what is
# missing (Docker, NVIDIA's toolkit, a language model), starts the published image
# and opens the page. Nothing is built here, and it asks before using sudo.
#   bash -c "$(curl -fsSL https://raw.githubusercontent.com/mdelgert/pipecat-voice-assistant/master/scripts/get-docker.sh)"
# Safe to re-run: it updates the image and keeps .env and the volumes (settings,
# keys, sign-in, chats, speech models). See docs/DOCKER.md.
set -euo pipefail

IMAGE="${VOICE_REGISTRY_IMAGE:-ghcr.io/mdelgert/pipecat-voice-assistant}"
RAW="${VOICE_RAW:-https://raw.githubusercontent.com/mdelgert/pipecat-voice-assistant}"
WAIT="${VOICE_WAIT:-1200}" # seconds; the first start downloads the speech models
SYSTEM="${VOICE_SYSTEM:-}" # another root for /sys, /dev and /etc, for the tests
OLLAMA=http://127.0.0.1:11434
yes=0 browser=1 via_group=0

usage() {
  cat <<USAGE
Options, after a -- on the one-line command:
  --yes            answer yes to every question
  --port N         the port to serve (default 7860, or the next free one)
  --amd, --nvidia  the graphics card to use, instead of the one found
  --ollama         run Ollama, the language model server, in a container
  --no-ollama      do not set up a language model; add one in Settings
  --llm-url URL    use this OpenAI-compatible model server instead
  --llm-model NAME its model, or another Ollama model
  --tag TAG        an image version such as 2.2.0 (default latest)
  --no-pull        use the image already on this computer
  --no-open        do not open the page at the end
VOICE_DOCKER_DIR chooses the folder (default ~/pipecat-voice-assistant-docker);
VOICE_PROJECT the Compose project name (default pipecat-voice-assistant).
USAGE
}

die() { printf '%s\n' "$*" >&2; exit 1; }
have() { type -P "$1" >/dev/null; }

confirm() {
  ((!yes)) || return 0
  [[ -t 0 ]] || return 1
  local reply
  read -rp "$1 [Y/n] " reply || return 1
  [[ -z $reply || $reply == [yY]* ]]
}

# Say what is run as root, then run it.
as_root() {
  local sudo=(sudo)
  ((EUID)) || sudo=()
  echo "  \$ ${sudo[*]} $*"
  "${sudo[@]}" "$@"
}

open_page() {
  ((browser && EUID)) && [[ -n ${DISPLAY:-}${WAYLAND_DISPLAY:-} ]] || return 0
  local app
  # The page is tested in Chrome only, so that comes before the default browser.
  for app in ${2:+google-chrome-stable google-chrome chromium chromium-browser} xdg-open; do
    have "$app" || continue
    (setsid "$app" "$1" >/dev/null 2>&1 &)
    return 0
  done
}

# Something only the person can do: open its instructions and stop.
guide() {
  open_page "$2"
  die "$1
  $2
Then run this installer again."
}

# Until the next login a new member of the docker group needs sg to act as one.
docker() {
  if ((via_group)); then sg docker -c "$(printf '%q ' docker "$@")"; else command docker "$@"; fi
}

distro() { sed -n 's/^ID="\{0,1\}\([^"]*\)"\{0,1\}$/\1/p' "$SYSTEM/etc/os-release" 2>/dev/null || true; }

# A computer with both usually has AMD graphics inside its processor.
find_card() {
  local device vendors=""
  for device in "$SYSTEM"/sys/bus/pci/devices/*; do
    [[ -r $device/class && $(<"$device/class") == 0x03* ]] || continue
    vendors+=" $(<"$device/vendor")"
  done
  if [[ $vendors == *0x10de* ]] || nvidia-smi -L >/dev/null 2>&1; then
    echo nvidia
  elif [[ $vendors == *0x1002* ]]; then
    echo amd
  fi
}

install_docker() {
  local page=https://docs.docker.com/engine/install/ script
  if have pacman; then
    confirm "Docker is not installed. Install it now?" || guide "Install Docker:" "$page"
    as_root pacman -S --needed --noconfirm docker docker-compose || guide "Docker did not install. See:" "$page"
    return
  fi
  case $(distro) in
    ubuntu | debian | raspbian | fedora | centos | rhel) ;;
    *) guide "Docker is not installed. Install it, with Compose, by following:" "$page" ;;
  esac
  confirm "Docker is not installed. Install it now with Docker's own script (get.docker.com)?" ||
    guide "Install Docker:" "$page"
  script=$(mktemp)
  curl -fsSL https://get.docker.com -o "$script" && as_root sh "$script" ||
    { rm -f -- "$script"; guide "Docker did not install. See:" "$page"; }
  rm -f -- "$script"
}

ensure_docker() {
  have docker || install_docker
  if ! docker compose version >/dev/null 2>&1; then
    local page=https://docs.docker.com/compose/install/linux/
    have pacman && confirm "Docker Compose is not installed. Install it now?" &&
      as_root pacman -S --needed --noconfirm docker-compose || guide "Install Docker Compose v2:" "$page"
  fi
  if ! docker info >/dev/null 2>&1 && have systemctl && ! systemctl is-active --quiet docker; then
    confirm "Docker is not running. Start it now, and whenever this computer starts?" ||
      die "Docker is not running: sudo systemctl enable --now docker"
    as_root systemctl enable --now docker || die "Docker did not start. See: systemctl status docker"
  fi
  if ! docker info >/dev/null 2>&1; then
    local me
    me=$(id -un)
    if ((EUID)) && [[ " $(id -nG "$me") " != *" docker "* ]]; then
      confirm "Let $me use Docker? This adds $me to the docker group, which is as powerful as sudo." ||
        die "Your user may not use Docker: sudo usermod -aG docker $me"
      as_root usermod -aG docker "$me" || die "Could not add $me to the docker group."
    fi
    if have sg; then via_group=1; fi
    docker info >/dev/null 2>&1 ||
      die "Docker does not answer. Restart this computer, then run this installer again."
  fi
  [[ $(docker info -f '{{.OperatingSystem}}' 2>/dev/null) != *"Docker Desktop"* ]] ||
    guide "Docker Desktop cannot give this app the graphics card and network it needs. Install Docker Engine:" \
      https://docs.docker.com/engine/install/
}

offers_nvidia() { grep -q 'nvidia\.com/gpu' <<<"$(docker info 2>/dev/null)"; }

install_toolkit() {
  local key=/usr/share/keyrings/nvidia-container-toolkit-keyring.asc new
  local repo=https://nvidia.github.io/libnvidia-container
  if have pacman; then
    as_root pacman -S --needed --noconfirm nvidia-container-toolkit
    return
  fi
  new=$(mktemp -d)
  if have apt-get; then
    curl -fsSL "$repo/gpgkey" -o "$new/key" &&
      curl -fsSL "$repo/stable/deb/nvidia-container-toolkit.list" |
      sed "s#deb https://#deb [signed-by=$key] https://#" >"$new/list" &&
      as_root install -D -m 644 "$new/key" "$key" &&
      as_root install -m 644 "$new/list" /etc/apt/sources.list.d/nvidia-container-toolkit.list &&
      as_root apt-get update && as_root apt-get install -y nvidia-container-toolkit
  elif have dnf; then
    curl -fsSL "$repo/stable/rpm/nvidia-container-toolkit.repo" -o "$new/repo" &&
      as_root install -m 644 "$new/repo" /etc/yum.repos.d/nvidia-container-toolkit.repo &&
      as_root dnf install -y nvidia-container-toolkit
  else
    false
  fi
  local status=$?
  rm -rf -- "${new:?}"
  return $status
}

# Docker hands an NVIDIA card to a container through the toolkit's CDI file.
ensure_nvidia() {
  offers_nvidia && return
  local page=https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html
  if ! nvidia-smi -L >/dev/null 2>&1; then
    [[ $(uname -r) != *[mM]icrosoft* ]] ||
      die "The NVIDIA driver is not working. In WSL it comes from Windows: install or update it there, run
wsl --shutdown, then run this installer again. Do not install a Linux driver."
    [[ $(distro) != ubuntu ]] ||
      die "The NVIDIA driver is not working. Run this, restart, then run this installer again:
  sudo ubuntu-drivers install"
    guide "The NVIDIA driver is not working. Install it, then restart:" \
      https://docs.nvidia.com/datacenter/tesla/driver-installation-guide/
  fi
  if ! have nvidia-ctk; then
    confirm "Docker needs the NVIDIA Container Toolkit to use the graphics card. Install it now?" ||
      guide "Install the NVIDIA Container Toolkit:" "$page"
    install_toolkit || guide "The NVIDIA Container Toolkit did not install. See:" "$page"
  fi
  offers_nvidia && return
  confirm "Tell Docker about the graphics card now?" ||
    die "Docker does not offer the NVIDIA GPU: sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml"
  as_root nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml || true
  offers_nvidia ||
    die "Docker still does not offer the NVIDIA GPU. It needs Docker 28.3 or newer; this is $(docker version \
      -f '{{.Server.Version}}' 2>/dev/null). Update Docker or restart this computer, then run this installer again."
}

# Before the first download. These are warnings: other sizes are untested.
check_room() {
  local flavor=$1 local_model=$2 memory="" need=2000 disk=10 free file short=""
  if [[ $flavor == nvidia ]]; then
    memory=$(nvidia-smi --query-gpu=memory.total --format=csv,noheader,nounits 2>/dev/null | sort -n | tail -1) || true
    ((!local_model)) || need=7000 disk=20
  else
    need=3000 disk=20
    for file in "$SYSTEM"/sys/class/drm/card*/device/mem_info_vram_total; do
      [[ -r $file ]] || continue
      free=$(($(<"$file") / 1048576))
      ((free <= ${memory:-0})) || memory=$free
    done
    ((!local_model)) || need=8000 disk=35
  fi
  memory=${memory%%[!0-9]*}
  [[ -z $memory ]] || ((memory >= need)) ||
    short="The graphics card has $memory MiB of memory; about $need MiB is needed. "
  free=$(df --output=avail -k "$(docker info -f '{{.DockerRootDir}}' 2>/dev/null)" 2>/dev/null | tail -1) || true
  free=${free// /}
  [[ ! $free =~ ^[0-9]+$ ]] || ((free / 1048576 >= disk)) ||
    short+="Docker's disk has $((free / 1048576)) GB free; about $disk GB is needed. "
  [[ -n $short ]] || return 0
  echo "Warning: $short"
  [[ ! -t 0 ]] || confirm "Continue anyway?" || exit 1
}

ollama_answers() { curl -s -m 3 -o /dev/null "$OLLAMA/api/version"; }

# Ollama already on this computer: start it if needed.
use_own_ollama() {
  ! ollama_answers || return 0
  have ollama && have systemctl && confirm "Ollama is installed but not running. Start it now, and at boot?" || return 1
  as_root systemctl enable --now ollama || return 1
  local _
  for _ in {1..30}; do ! ollama_answers || return 0; sleep 1; done
  return 1
}

# Never stops the install: a model can also be added in Settings.
fetch_own_model() {
  local model=$1
  ! grep -qF "\"$model\"" <<<"$(curl -s -m 5 "$OLLAMA/api/tags")" || return 0
  if confirm "Download the $model language model (about 3.4 GB for the default)?"; then
    echo "Downloading $model…"
    if have ollama; then ollama pull "$model" && return 0
    else curl -fsS -o /dev/null -d "{\"model\":\"$model\",\"stream\":false}" "$OLLAMA/api/pull" && return 0; fi
  fi
  echo "Note: the $model model is not here yet: ollama pull $model"
}

busy_port() { [[ -n $(ss -Hltn "sport = :$1" 2>/dev/null) ]]; }

# The last value of a key in .env, read as data.
saved() { [[ ! -f .env ]] || sed -n "s/^$1=//p" .env | tail -1; }

save() {
  local key=$1 value=$2 line kept=()
  if [[ -f .env ]]; then
    while IFS= read -r line || [[ -n $line ]]; do
      [[ $line == "$key="* ]] || kept+=("$line")
    done <.env
  fi
  printf '%s\n' "${kept[@]}" "$key=$value" | sed '/./,$!d' >.env
  chmod 600 .env
}

main() {
  local port="" tag="" flavor="" ollama="" llm_url="" llm_model="" pull=1
  while (($#)); do
    case $1 in
      --port) port="${2:?--port needs a number}"; shift ;;
      --tag) tag="${2:?--tag needs a version}"; shift ;;
      --amd) flavor=amd ;;
      --nvidia) flavor=nvidia ;;
      --ollama) ollama=1 ;;
      --no-ollama) ollama=0 ;;
      --yes) yes=1 ;;
      --no-open) browser=0 ;;
      --llm-url) llm_url="${2:?--llm-url needs an address}"; shift ;;
      --llm-model) llm_model="${2:?--llm-model needs a name}"; shift ;;
      --no-pull) pull=0 ;;
      -h | --help) usage; return 0 ;;
      *) usage; return 2 ;;
    esac
    shift
  done
  [[ -z $port || $port =~ ^[0-9]{2,5}$ ]] || die "--port must be a number"

  [[ -z $llm_url ]] || llm_url_checked "$llm_url"

  [[ $(uname -s) == Linux ]] || die "This needs a Linux computer with an NVIDIA or AMD graphics card."
  [[ $(uname -r) != *[mM]icrosoft* ]] || [[ -n ${VOICE_WINDOWS:-} ]] ||
    echo "Note: on Windows, scripts/get-windows.ps1 sets all of this up. See docs/WINDOWS.md."
  have curl || die "curl is missing. Install it with your package manager, then run this again."
  local dir="${VOICE_DOCKER_DIR:-$HOME/pipecat-voice-assistant-docker}"
  [[ ! -e $dir/.git ]] || die "$dir is a source checkout; use docker compose there, or set VOICE_DOCKER_DIR."
  local card
  card=$(find_card)
  [[ -n $card || -n $flavor || -f $dir/.env ]] ||
    die "No NVIDIA or AMD graphics card was found. Speech recognition needs one."
  ensure_docker

  (umask 077 && mkdir -p "$dir")
  cd "$dir"

  local project old="" old_env="" old_image=""
  project="${VOICE_PROJECT:-$(saved COMPOSE_PROJECT_NAME)}"
  project="${project:-pipecat-voice-assistant}"
  old=$(docker ps -aq --filter "label=com.docker.compose.project=$project" \
    --filter label=com.docker.compose.service=voice | head -1)
  if [[ -n $old ]]; then
    old_image=$(docker inspect -f '{{.Config.Image}}' "$old")
    old_env=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.environment_file"}}' "$old")
    [[ -n $old_env ]] ||
      old_env="$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' "$old")/.env"
  fi
  # An install made from a clone keeps its settings.
  if [[ ! -f .env && -n $old_env && -f $old_env ]]; then
    (umask 077 && cp "$old_env" .env)
    echo "Kept the settings of the existing install (copied from $old_env)."
  fi

  # An install that is already here keeps its card and its choice of model server.
  local image first=0
  image=$(saved VOICE_IMAGE)
  [[ -n $old ]] || first=1
  if [[ -z $image && -z $old_image ]]; then
    flavor=${flavor:-${card:-nvidia}}
    echo "Graphics card: ${flavor^^} (--amd or --nvidia chooses another)"
  elif [[ -z $flavor ]]; then
    [[ $image == *rocm* || $old_image == *rocm* ]] && flavor=amd || flavor=nvidia
  fi
  local suffix="" file=compose.yaml
  [[ $flavor != amd ]] || { suffix=-rocm file=compose.amd.yaml; }
  # A version chosen earlier stays, unless another one or another GPU is asked for.
  if [[ -n $tag || -z $image ]] || { [[ $flavor == amd ]] && [[ $image != *rocm* ]]; } ||
    { [[ $flavor == nvidia ]] && [[ $image == *rocm* ]]; }; then
    image="$IMAGE:${tag:-latest}$suffix"
  fi

  if [[ $flavor == amd ]]; then
    [[ -e $SYSTEM/dev/kfd && -d $SYSTEM/dev/dri ]] ||
      die "No AMD GPU devices (/dev/kfd, /dev/dri). The amdgpu kernel driver provides them."
  else
    ensure_nvidia
  fi

  # The language model: Ollama on this computer, or else in a container.
  local own=0 model=${llm_model:-${LLM_MODEL:-$(saved LLM_MODEL)}}
  model=${model:-qwen3.5:4b}
  if [[ $(saved COMPOSE_PROFILES) == *ollama* ]]; then
    [[ $ollama == 0 ]] || ollama=1
  elif [[ $ollama == 1 ]] && ollama_answers; then
    echo "Ollama is already running on this computer; using that one."
    ollama=0 own=1
  elif [[ -z $ollama && $first == 1 && -z $llm_url${LLM_BASE_URL:-}$(saved LLM_BASE_URL) ]]; then
    if use_own_ollama; then
      own=1
    else
      echo "The language model will run in a container of its own (Ollama)."
      ollama=1
    fi
  fi
  ollama=${ollama:-0}
  ((!first)) || check_room "$flavor" $((ollama || own))

  # Compose lets the shell win over .env, so what was asked for goes into both.
  [[ -z $port ]] || export PORT=$port
  [[ -z $llm_url ]] || export LLM_BASE_URL=$llm_url
  [[ -z $llm_model ]] || export LLM_MODEL=$llm_model
  export VOICE_IMAGE=$image
  local use_port="${PORT:-$(saved PORT)}"
  use_port=${use_port:-7860}
  if [[ -z $old || $(docker inspect -f '{{.State.Running}}' "$old") != true ]] && busy_port "$use_port"; then
    [[ -z ${PORT:-}$(saved PORT) ]] || die "Port $use_port is in use. Choose another: add -- --port 7870"
    for port in {7861..7880} ""; do busy_port "$port" || break; done
    [[ -n $port ]] || die "Ports 7860 to 7880 are in use. Choose another: add -- --port 8000"
    echo "Port $use_port is in use; using $port."
    export PORT=$port
    use_port=$port
  fi

  local ref="${VOICE_REF:-master}" new
  new=$(mktemp "$dir/.compose.XXXXXX")
  curl -fsSL "$RAW/$ref/$file" -o "$new" || { rm -f -- "$new"; die "Could not download $file."; }
  grep -q 'VOICE_IMAGE' "$new" || { rm -f -- "$new"; die "$file at $ref cannot use a published image."; }
  if [[ -f compose.yaml ]] && ! cmp -s "$new" compose.yaml; then cp compose.yaml compose.yaml.bak; fi
  mv "$new" compose.yaml

  save COMPOSE_PROJECT_NAME "$project"
  save VOICE_IMAGE "$image"
  [[ -z $port ]] || save PORT "$port"
  [[ -z $llm_url ]] || save LLM_BASE_URL "$llm_url"
  [[ -z $llm_model ]] || save LLM_MODEL "$llm_model"
  if ((ollama)); then save COMPOSE_PROFILES ollama
  elif [[ -n $(saved COMPOSE_PROFILES) ]]; then save COMPOSE_PROFILES ""; fi
  local zone
  zone=$(timedatectl show -p Timezone --value 2>/dev/null || true)
  [[ -z $zone || -n $(saved TZ) ]] || save TZ "$zone" # for the clock
  if [[ $flavor == amd ]]; then
    local group gid
    for group in render video; do
      gid=$(getent group "$group" | cut -d: -f3 || true)
      [[ -n $gid || $group == video ]] || gid=$(stat -c %g "$SYSTEM/dev/kfd")
      [[ -z $gid || -n $(saved "${group^^}_GID") ]] || save "${group^^}_GID" "$gid"
    done
  fi

  local compose=(docker compose -p "$project")
  if ((pull)); then
    echo "Downloading the app. The first time takes several minutes…"
    "${compose[@]}" pull || die "Could not pull $image.
Check that the version exists: https://github.com/mdelgert/pipecat-voice-assistant/pkgs/container/pipecat-voice-assistant"
  fi
  "${compose[@]}" up -d --no-build

  if ((ollama)); then
    echo "Downloading the $model language model…"
    local _ tty=(-T)
    [[ ! -t 0 || ! -t 1 ]] || tty=()
    for _ in {1..30}; do "${compose[@]}" exec -T ollama ollama list >/dev/null 2>&1 && break; sleep 1; done
    "${compose[@]}" exec "${tty[@]}" ollama ollama pull "$model" ||
      echo "Note: that download failed. Run this installer again to retry, or add a model in Settings."
  elif ((own)); then
    fetch_own_model "$model"
  elif [[ -z $(saved LLM_BASE_URL) ]] && ! ollama_answers; then
    echo "Note: no Ollama answers on this computer. Re-run with -- --ollama, or add a model in Settings."
  fi

  echo "Waiting for the page. The first start downloads 1.9 GB of speech models…"
  local deadline=$((SECONDS + WAIT))
  until curl -s -m 3 -o /dev/null "http://localhost:$use_port/client/"; do
    local id restarts=0
    id=$("${compose[@]}" ps -q voice 2>/dev/null || true)
    [[ -z $id ]] || restarts=$(docker inspect -f '{{.RestartCount}}' "$id" 2>/dev/null || echo 0)
    ((SECONDS < deadline && ${restarts:-0} < 3)) ||
      die "It did not come up. See: cd $dir && docker compose logs -f voice"
    sleep 3
  done
  echo
  local url="http://localhost:$use_port/client/"
  [[ -z ${VOICE_WINDOWS:-} ]] || return 0 # get-windows.ps1 has its own last words
  echo "Ready: $url"
  echo "Click the waveform button to talk, or just type. Chrome works best; a headset avoids echo."
  echo
  echo "  Update   run this installer again; chats and settings stay"
  echo "  Stop     cd $dir && docker compose stop"
  echo "  Start    cd $dir && docker compose up -d"
  echo "  Log      cd $dir && docker compose logs -f voice"
  ((!via_group)) || echo "Log out and back in before using those docker commands."
  open_page "$url" chrome
}

llm_url_checked() {
  [[ $1 =~ ^(https://|http://(127\.0\.0\.1|localhost|\[::1\])([:/]|$)) && ! $1 =~ [[:space:]] ]] ||
    die "--llm-url must use https, or point at this computer."
}

main "$@"
