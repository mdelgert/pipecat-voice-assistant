#!/usr/bin/env bash
# Deploy one commit of origin/master to both copies on this computer:
# C1 (native, a user service) and C2 (Docker Compose). See AGENTS.md.
#
#   scripts/deploy.sh [--ref COMMIT] [--force]   back up, update, verify; roll back on failure
#   scripts/deploy.sh verify [--ref COMMIT]      check both copies; changes nothing
#   scripts/deploy.sh rollback BACKUP_FOLDER     put the earlier code and image back
#
# Settings, credentials and data are backed up and otherwise left alone. It waits
# while a voice session is in progress; --force skips that. Nothing is printed
# from the .env file or the settings.
set -euo pipefail

C1_DIR="${C1_DIR:-$HOME/.local/share/pipecat-c1}"
C1_PORT="${C1_PORT:-7861}"
C1_URL="${C1_URL:-https://c1.vessea.com}"
C2_PORT="${C2_PORT:-7862}"
C2_URL="${C2_URL:-https://c2.vessea.com}"
C2_PROJECT="${C2_PROJECT:-mcp-voice}"
C2_CONTAINER="${C2_CONTAINER:-$C2_PROJECT-voice-1}"
BACKUPS="${BACKUPS:-$HOME/.local/share/pipecat-backups}"
IMAGE=pipecat-voice-assistant
UNIT=pipecat-voice-assistant.service
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/pipecat-voice-assistant"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}/pipecat-voice-assistant"
WAIT="${DEPLOY_WAIT:-900}" # seconds to wait for a copy to come up, or a session to end

say() { printf '== %s\n' "$*"; }
die() { printf 'deploy: %s\n' "$*" >&2; exit 1; }

# The first of these that exists: C2's settings file, never read or printed here.
env_file() {
  local file
  for file in "${C2_ENV:-}" "${XDG_CONFIG_HOME:-$HOME/.config}/pipecat-voice-assistant-c2/.env" \
    "$HOME/.t3/worktrees/pipecat-voice-assistant/mcp-voice/.env"; do
    [[ -n $file && -f $file ]] && { echo "$file"; return; }
  done
  die "C2's .env was not found; set C2_ENV"
}

compose() {
  TZ="${TZ:-$(timedatectl show -p Timezone --value 2>/dev/null || true)}" docker compose -p "$C2_PROJECT" --env-file "$(env_file)" \
    --project-directory "$C1_DIR" -f "$C1_DIR/compose.yaml" "$@"
}

# A voice session is the only thing that gives the server UDP sockets (WebRTC).
# shellcheck disable=SC2016
UDP_COUNT='count=0
for inode in $(ls -l /proc/$1/fd 2>/dev/null | sed -n "s/.*socket:\[\([0-9]*\)\].*/\1/p"); do
  awk -v i="$inode" "\$10 == i {found = 1} END {exit !found}" /proc/net/udp /proc/net/udp6 &&
    count=$((count + 1))
done
echo $count'

busy() {
  local pid count
  pid=$(systemctl --user show -p MainPID --value "$UNIT")
  if [[ $pid != 0 && -n $pid ]]; then
    count=$(bash -c "$UDP_COUNT" _ "$pid")
    ((count == 0)) || { echo C1; return 0; }
  fi
  if [[ $(docker inspect -f '{{.State.Running}}' "$C2_CONTAINER" 2>/dev/null) == true ]]; then
    count=$(docker exec "$C2_CONTAINER" bash -c "$UDP_COUNT" _ 1) || die "could not look inside C2"
    ((count == 0)) || { echo C2; return 0; }
  fi
  return 1
}

wait_until_idle() {
  local who deadline=$((SECONDS + WAIT))
  while who=$(busy); do
    ((SECONDS < deadline)) || die "a voice session is still in progress on $who"
    say "A voice session is in progress on $who; waiting"
    sleep 15
  done
}

code_of() { curl -s -o /dev/null -m 10 -w '%{http_code}' "$@" || true; }
signed_out() { [[ $(code_of "$@") =~ ^(303|401)$ ]]; }

# Keep asking until it answers as a signed-out stranger should be answered.
wait_for() {
  local url=$1 deadline=$((SECONDS + WAIT))
  until signed_out "$url"; do
    ((SECONDS < deadline)) || { echo "FAIL  no answer from $url (HTTP $(code_of "$url"))"; return 1; }
    sleep 3
  done
}

wait_healthy() {
  local state deadline=$((SECONDS + WAIT))
  until state=$(docker inspect -f '{{.State.Health.Status}}' "$C2_CONTAINER" 2>/dev/null) && [[ $state == healthy ]]; do
    ((SECONDS < deadline)) || { echo "FAIL  the C2 container is ${state:-missing}"; return 1; }
    sleep 3
  done
}

check() {
  local name=$1
  shift
  if "$@"; then echo "PASS  $name"; else echo "FAIL  $name"; failed=1; fi
}

same_files() { # the container against the commit
  local commit=$1 file
  while read -r file; do
    cmp -s <(git -C "$C1_DIR" show "$commit:$file") <(docker exec "$C2_CONTAINER" cat "/app/$file") ||
      { echo "      differs: $file"; return 1; }
  done < <(git -C "$C1_DIR" ls-tree -r --name-only "$commit" -- env.sh VERSION scripts server |
    grep -E '^(env\.sh|VERSION|scripts/.*|server/[^/]*\.py)$')
}

verify() {
  local commit=$1 failed=0 name port url path
  wait_for "http://localhost:$C1_PORT/client/" || failed=1
  wait_healthy || failed=1
  wait_for "http://localhost:$C2_PORT/client/" || failed=1
  check "C1's service is active" systemctl --user is-active --quiet "$UNIT"
  check "C1's checkout is at ${commit:0:7}" test "$(git -C "$C1_DIR" rev-parse HEAD)" = "$commit"
  check "C2's image was built from ${commit:0:7}" test "$(docker inspect -f \
    '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$C2_CONTAINER")" = "$commit"
  check "C2's files match the commit" same_files "$commit"
  for name in C1 C2; do
    if [[ $name == C1 ]]; then port=$C1_PORT url=$C1_URL; else port=$C2_PORT url=$C2_URL; fi
    check "$name asks a stranger to sign in" signed_out "http://localhost:$port/client/"
    check "$name answers at $url" signed_out "$url/client/"
    for path in /docs /openapi.json /api/chats /api/providers; do
      check "$name refuses $path signed out" test "$(code_of "http://localhost:$port$path")" = 401
    done
    check "$name refuses a change signed out" test "$(code_of -X PUT -H 'content-type: application/json' \
      -d '{}' "http://localhost:$port/api/instructions")" = 401
    check "$name listens for other devices" test -n "$(ss -Hltn "sport = :$port" | grep -F '0.0.0.0:')"
  done
  return $failed
}

back_up() {
  local target=$1 folder previous image
  previous=$(git -C "$C1_DIR" rev-parse HEAD)
  image=$(docker inspect -f '{{.Image}}' "$C2_CONTAINER")
  folder="$BACKUPS/$(date +%Y%m%d-%H%M%S)-before-${target:0:7}"
  (umask 077 && mkdir -p "$folder")
  chmod 700 "$folder"
  (
    umask 077
    tar -cf "$folder/c1-config.tar" -C "$CONFIG" .
    tar -cf "$folder/c1-data.tar" -C "$DATA" .
    docker run --rm --network none --entrypoint tar -v "${C2_PROJECT}_data:/data:ro" "$image" \
      -cf - -C /data . >"$folder/c2-data.tar"
    echo "$previous" >"$folder/commit"
    echo "$IMAGE:before-${target:0:7}" >"$folder/image"
  )
  local archive
  for archive in "$folder"/*.tar; do tar -tf "$archive" >/dev/null || die "unreadable backup: $archive"; done
  docker tag "$image" "$IMAGE:before-${target:0:7}"
  BACKUP=$folder
  say "Backed up to $folder (C1 was at ${previous:0:7})"
}

install_c1() {
  (cd "$C1_DIR" && ./install.sh --yes </dev/null)
  systemctl --user restart "$UNIT"
}

update() {
  local target=$1
  say "Updating C1"
  git -C "$C1_DIR" switch -q master
  git -C "$C1_DIR" merge -q --ff-only "$target"
  [[ $(git -C "$C1_DIR" rev-parse HEAD) == "$target" ]] || die "C1's master is not ${target:0:7}"
  install_c1
  say "Updating C2"
  VOICE_COMMIT=$target compose up -d --build
  docker tag "$IMAGE" "$IMAGE:${target:0:7}"
}

roll_back() {
  local folder=$1 previous image
  [[ -f $folder/commit && -f $folder/image ]] || die "not a backup folder: $folder"
  previous=$(<"$folder/commit") image=$(<"$folder/image")
  say "Rolling back C1 to ${previous:0:7}"
  git -C "$C1_DIR" switch -q --detach "$previous"
  install_c1
  say "Rolling back C2 to $image"
  docker tag "$image" "$IMAGE"
  VOICE_COMMIT=$previous compose up -d --no-build
  wait_for "http://localhost:$C1_PORT/client/"
  wait_healthy
  wait_for "http://localhost:$C2_PORT/client/"
  say "Rolled back. Data was left as it is; the copies from before are in $folder"
}

main() {
  local action=deploy ref=origin/master force=0 folder="" target status
  case ${1:-} in
    verify) action=verify; shift ;;
    rollback) action=rollback folder=${2:?rollback needs a backup folder}; shift 2 ;;
  esac
  while (($#)); do
    case $1 in
      --ref) ref=${2:?--ref needs a commit}; shift ;;
      --force) force=1 ;;
      -h | --help) sed -n '2,11s/^# \{0,1\}//p' "${BASH_SOURCE[0]}"; return ;;
      *) die "unknown option: $1 (see --help)" ;;
    esac
    shift
  done
  [[ -d $C1_DIR/.git || -f $C1_DIR/.git ]] || die "no checkout at $C1_DIR"
  env_file >/dev/null
  if [[ $action == rollback ]]; then
    ((force)) || wait_until_idle
    roll_back "$folder"
    return
  fi
  [[ $action == verify ]] || git -C "$C1_DIR" fetch -q origin
  target=$(git -C "$C1_DIR" rev-parse --verify -q "$ref^{commit}") || die "no such commit: $ref"
  if [[ $action == verify ]]; then
    verify "$target"
    return
  fi
  git -C "$C1_DIR" merge-base --is-ancestor "$target" origin/master || die "$ref is not on origin/master"
  [[ -z $(git -C "$C1_DIR" status --porcelain) ]] || die "local changes in $C1_DIR"
  ((force)) || wait_until_idle
  back_up "$target"
  ((force)) || wait_until_idle # a build or a backup takes a while; look again

  set +e # in a subshell of its own, so that a failure anywhere inside stops it
  (set -e; update "$target"; verify "$target")
  status=$?
  set -e
  if ((status)); then
    say "The deployment failed; rolling back"
    roll_back "$BACKUP"
    die "not deployed: ${target:0:7}"
  fi
  say "Deployed $(git -C "$C1_DIR" show "$target:VERSION") (${target:0:7}) to C1 and C2"
  say "Rollback, if needed: scripts/deploy.sh rollback $BACKUP"
}

main "$@"
exit
