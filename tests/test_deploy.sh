#!/usr/bin/env bash
# scripts/deploy.sh against throwaway checkouts and stand-in docker, systemctl,
# curl and ss. Nothing real is touched.   tests/test_deploy.sh
set -uo pipefail
src="$(cd "$(dirname "$0")/.." && pwd)"
work="$(mktemp -d)"
trap 'rm -rf -- "${work:?}"' EXIT
failed=0
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; failed=1; fi; }

export HOME="$work/home" XDG_CONFIG_HOME="$work/config" XDG_DATA_HOME="$work/data"
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.com GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.com
export C1_DIR="$work/c1" BACKUPS="$work/backups" C2_ENV="$work/c2.env" DEPLOY_WAIT=1
export STATE="$work/state" LOG="$work/calls"
mkdir -p "$HOME" "$work/bin" "$STATE" "$XDG_CONFIG_HOME/pipecat-voice-assistant" \
  "$XDG_DATA_HOME/pipecat-voice-assistant"
echo secret >"$XDG_CONFIG_HOME/pipecat-voice-assistant/auth.json"
: >"$C2_ENV"

git init -q -b master "$work/origin"
(
  cd "$work/origin" || exit 1
  mkdir server scripts
  printf '#!/bin/sh\n' >install.sh
  chmod +x install.sh
  echo 1 >VERSION
  : >env.sh
  : >compose.yaml
  echo old >server/bot.py
  git add . && git commit -qm old
) || exit 1
git clone -q "$work/origin" "$C1_DIR"
old=$(git -C "$C1_DIR" rev-parse HEAD)
(cd "$work/origin" && echo new >server/bot.py && git commit -qam new)
new=$(git -C "$work/origin" rev-parse HEAD)
echo "$old" >"$STATE/revision"

stub() { printf '#!/usr/bin/env bash\n%s\n' "$2" >"$work/bin/$1"; chmod +x "$work/bin/$1"; }
# shellcheck disable=SC2016
stub docker 'echo "docker $*" >>"$LOG"
case $* in
  *".State.Running"*) echo true ;;
  *".State.Health.Status"*) echo healthy ;;
  *".Image}}"*) echo sha256:before ;;
  *org.opencontainers.image.revision*) cat "$STATE/revision" ;;
  "exec "*" cat /app/"*) git -C "$C1_DIR" show "$(cat "$STATE/revision"):${!#/\/app\//}" ;;
  "exec "*) cat "$STATE/udp" 2>/dev/null || echo 0 ;;
  "run "*) tar -cf - -C "$STATE" . ;;
  *" up -d"*) echo "$VOICE_COMMIT" >"$STATE/revision" ;;
esac'
stub systemctl 'echo "systemctl $*" >>"$LOG"; [[ $* == *MainPID* ]] && echo 0; exit 0'
# Signed out: 401 everywhere. BROKEN makes the new commit open its API to strangers.
# shellcheck disable=SC2016
stub curl 'url=${!#}
[[ $url == */api/chats && -n ${BROKEN:-} && $(cat "$STATE/revision") == "$BROKEN" ]] && { printf 200; exit; }
[[ $url == */client/ ]] && printf 303 || printf 401'
stub ss 'echo "LISTEN 0 2048 0.0.0.0:0 0.0.0.0:*"'
export PATH="$work/bin:$PATH"

deploy() { "$src/scripts/deploy.sh" "$@" >"$work/out" 2>&1; }

echo 3 >"$STATE/udp"
deploy
code=$?
check "it does not deploy during a voice session" \
  '((code != 0)) && grep -q "voice session is still in progress on C2" "$work/out" && [[ $(git -C "$C1_DIR" rev-parse HEAD) == "$old" ]]'
rm "$STATE/udp"

BROKEN=$new deploy
code=$?
check "a copy that fails its checks is rolled back" \
  '((code != 0)) && grep -q "rolling back" "$work/out" && [[ $(git -C "$C1_DIR" rev-parse HEAD) == "$old" && $(<"$STATE/revision") == "$old" ]]'

deploy
code=$?
((code == 0)) || cat "$work/out"
check "both copies are updated to origin/master" \
  '((code == 0)) && [[ $(git -C "$C1_DIR" rev-parse HEAD) == "$new" && $(<"$STATE/revision") == "$new" ]]'
backup=$(sed -n 's/.*deploy.sh rollback //p' "$work/out")
check "after a private backup of both" \
  '[[ $(stat -c %a "$backup") == 700 && -f $backup/c1-config.tar && -f $backup/c1-data.tar && -f $backup/c2-data.tar && $(<"$backup/commit") == "$old" ]]'
check "verify passes afterwards" 'deploy verify'
deploy rollback "$backup"
code=$?
check "rollback puts the earlier commit back" \
  '((code == 0)) && [[ $(git -C "$C1_DIR" rev-parse HEAD) == "$old" && $(<"$STATE/revision") == "$old" ]]'
check "settings were never removed" '[[ -f $XDG_CONFIG_HOME/pipecat-voice-assistant/auth.json ]]'
! grep -qE 'down|volume rm|system prune' "$LOG"
check "no volume or container is removed" "((! $?))"

exit $failed
