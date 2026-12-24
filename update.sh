#!/usr/bin/env bash
# Update this checkout to the latest commit and its locked dependencies.
# It does not upgrade packages past uv.lock; see the README for that.
set -euo pipefail

main() {
  source "$(dirname "$0")/env.sh"
  cd "$ROOT"
  git pull --ff-only
  local running=0
  if [[ -f logs/bot.pid ]] && kill -0 "$(cat logs/bot.pid)" 2>/dev/null; then running=1; fi
  ((running)) && ./stop.sh
  (cd server && uv sync --frozen --no-dev)
  ./scripts/fetch_models.sh
  ./scripts/build_client.sh
  if ((running)); then ./start.sh; else echo "Updated. Run ./start.sh"; fi
}

main "$@"
exit
