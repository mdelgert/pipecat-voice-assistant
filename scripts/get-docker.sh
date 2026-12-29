#!/usr/bin/env bash
# One-shot Docker install from the published image; nothing is built here.
#   bash -c "$(curl -fsSL https://raw.githubusercontent.com/mdelgert/pipecat-voice-assistant/master/scripts/get-docker.sh)"
# Safe to re-run: it updates the image and keeps .env and the volumes (settings,
# keys, sign-in, chats, speech models). See docs/DOCKER.md.
set -euo pipefail

IMAGE="${VOICE_REGISTRY_IMAGE:-ghcr.io/mdelgert/pipecat-voice-assistant}"
RAW="${VOICE_RAW:-https://raw.githubusercontent.com/mdelgert/pipecat-voice-assistant}"
WAIT="${VOICE_WAIT:-1200}" # seconds; the first start downloads the speech models

usage() {
  cat <<USAGE
Options, after a -- on the one-line command:
  --port N         the port to serve (default 7860), saved in .env
  --tag TAG        an image version such as 2.1.0 (default latest)
  --ollama         also run Ollama in a container and download the default model
  --amd            the AMD (ROCm) image; needs --llm-url and --llm-model once
  --llm-url URL    an OpenAI-compatible model server, saved in .env
  --llm-model NAME its model, saved in .env
  --no-pull        use the image already on this computer
VOICE_DOCKER_DIR chooses the folder (default ~/pipecat-voice-assistant-docker);
VOICE_PROJECT the Compose project name (default pipecat-voice-assistant).
USAGE
}

die() { printf '%s\n' "$*" >&2; exit 1; }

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
  local port="" tag="" flavor="" ollama=0 llm_url="" llm_model="" pull=1
  while (($#)); do
    case $1 in
      --port) port="${2:?--port needs a number}"; shift ;;
      --tag) tag="${2:?--tag needs a version}"; shift ;;
      --amd) flavor=amd ;;
      --ollama) ollama=1 ;;
      --llm-url) llm_url="${2:?--llm-url needs an address}"; shift ;;
      --llm-model) llm_model="${2:?--llm-model needs a name}"; shift ;;
      --no-pull) pull=0 ;;
      -h | --help) usage; return 0 ;;
      *) usage; return 2 ;;
    esac
    shift
  done
  [[ -z $port || $port =~ ^[0-9]{2,5}$ ]] || die "--port must be a number"

  [[ $(uname -s) == Linux ]] || die "Linux is required: the voice needs host networking."
  command -v curl >/dev/null || die "curl is missing."
  command -v docker >/dev/null || die "Docker is missing: https://docs.docker.com/engine/install/"
  docker compose version >/dev/null 2>&1 || die "Docker Compose v2 is missing."
  docker info >/dev/null 2>&1 || die "Docker is not reachable. Start it, and check your user may use it."

  local dir="${VOICE_DOCKER_DIR:-$HOME/pipecat-voice-assistant-docker}"
  [[ ! -e $dir/.git ]] || die "$dir is a source checkout; use docker compose there, or set VOICE_DOCKER_DIR."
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

  local image
  image=$(saved VOICE_IMAGE)
  if [[ -z $flavor ]]; then
    [[ $image == *rocm* || $old_image == *rocm* ]] && flavor=amd || flavor=nvidia
  fi
  local suffix="" file=compose.yaml
  [[ $flavor != amd ]] || { suffix=-rocm file=compose.amd.yaml; }
  # A version chosen earlier stays, unless another one or another GPU is asked for.
  if [[ -n $tag || -z $image ]] || { [[ $flavor == amd ]] && [[ $image != *rocm* ]]; }; then
    image="$IMAGE:${tag:-latest}$suffix"
  fi

  [[ -z $llm_url ]] || llm_url_checked "$llm_url"
  if [[ $flavor == amd ]]; then
    ((!ollama)) || die "--ollama is for NVIDIA only; give --llm-url instead."
    [[ -e /dev/kfd && -d /dev/dri ]] || die "No AMD GPU devices (/dev/kfd, /dev/dri)."
    [[ -n $llm_url || -n $(saved LLM_BASE_URL) ]] ||
      die "The AMD image needs a model server: add --llm-url http://127.0.0.1:PORT/v1 --llm-model NAME"
  elif ! docker info 2>/dev/null | grep -q 'nvidia\.com/gpu'; then
    die "Docker does not offer the NVIDIA GPU. Install the NVIDIA Container Toolkit, then:
  sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml
For an AMD GPU, use --amd."
  fi

  # Compose lets the shell win over .env, so what was asked for goes into both.
  [[ -z $port ]] || export PORT=$port
  [[ -z $llm_url ]] || export LLM_BASE_URL=$llm_url
  [[ -z $llm_model ]] || export LLM_MODEL=$llm_model
  export VOICE_IMAGE=$image
  local use_port="${PORT:-$(saved PORT)}"
  use_port=${use_port:-7860}
  if [[ -z $old || $(docker inspect -f '{{.State.Running}}' "$old") != true ]] &&
    ss -Hltn "sport = :$use_port" 2>/dev/null | grep -q .; then
    die "Port $use_port is in use. Choose another: add -- --port 7870"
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
  ((!ollama)) || save COMPOSE_PROFILES ollama
  if [[ $flavor == amd ]]; then
    local group gid
    for group in render video; do
      gid=$(getent group "$group" | cut -d: -f3 || true)
      [[ -z $gid || -n $(saved "${group^^}_GID") ]] || save "${group^^}_GID" "$gid"
    done
  fi

  local compose=(docker compose -p "$project")
  if ((pull)); then
    "${compose[@]}" pull || die "Could not pull $image.
Check that the version exists: https://github.com/mdelgert/pipecat-voice-assistant/pkgs/container/pipecat-voice-assistant"
  fi
  "${compose[@]}" up -d --no-build

  if ((ollama)); then
    echo "Downloading the language model into the Ollama container…"
    "${compose[@]}" exec -T ollama ollama pull "${llm_model:-qwen3.5:4b}"
  elif [[ $flavor == nvidia && -z $(saved LLM_BASE_URL) && $(saved COMPOSE_PROFILES) != *ollama* ]] &&
    ! curl -s -m 3 -o /dev/null http://127.0.0.1:11434/api/version; then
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
  echo "Running $image"
  echo "Open http://localhost:$use_port/client/ in Chrome."
  echo "Folder: $dir (docker compose stop | up -d | logs -f voice). Re-run the installer to update."
}

llm_url_checked() {
  [[ $1 =~ ^(https://|http://(127\.0\.0\.1|localhost|\[::1\])([:/]|$)) && ! $1 =~ [[:space:]] ]] ||
    die "--llm-url must use https, or point at this computer."
}

main "$@"
