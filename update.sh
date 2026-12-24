#!/usr/bin/env bash
# Update this checkout and its locked dependencies.
#   ./update.sh               the newest commit of the current branch
#   ./update.sh --ref v1.0.0  a particular version
#   --yes                     answer yes to the installer's questions
# It does not upgrade packages past uv.lock; see the README for that.
set -euo pipefail

main() {
  source "$(dirname "$0")/env.sh"
  cd "$ROOT"
  local ref="" extra=()
  while (($#)); do
    case $1 in
      --ref) ref="${2:?--ref needs a tag, branch or commit}"; shift ;;
      --yes) extra+=(--yes) ;;
      *) echo "Usage: $0 [--ref REF] [--yes]"; exit 2 ;;
    esac
    shift
  done
  if [[ -n $ref ]]; then
    extra+=(--ref "$ref")
  elif git symbolic-ref -q HEAD >/dev/null; then
    git pull --ff-only
  else
    echo "This checkout is pinned to a version. Use: $0 --ref <newer tag>"; exit 1
  fi
  local running=""
  if our_service && systemctl --user is-active --quiet "$UNIT"; then
    running=service
  elif [[ -f logs/bot.pid ]] && kill -0 "$(cat logs/bot.pid)" 2>/dev/null; then
    running=background
  fi
  [[ -z $running ]] || ./stop.sh
  ./install.sh "${extra[@]}"
  case $running in
    service) systemctl --user start "$UNIT" ;;
    background) ./start.sh ;;
  esac
}

main "$@"
exit
