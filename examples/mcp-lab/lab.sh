#!/usr/bin/env bash
# Start and stop the optional MCP test lab.
#   ./lab.sh start [research|bug-team|everything ...]   default: research
#   ./lab.sh status | logs [service] | token
#   ./lab.sh reset     fresh bug-team container, with the bug back in
#   ./lab.sh stop      remove the containers; keeps the downloaded model
#   ./lab.sh remove    remove the containers, the downloaded model and .env
set -euo pipefail
cd "$(dirname "$0")"
all=(--profile research --profile bug-team --profile everything --profile ollama)

if [[ ! -f .env ]]; then
  (umask 077 && sed "s/^LAB_TOKEN=.*/LAB_TOKEN=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')/" .env.example >.env)
fi
setting() { sed -n "s/^$1=//p" .env | tail -1; }

case ${1:-} in
  start)
    shift
    [[ $# -gt 0 ]] || set -- research
    profiles=() model=
    for target; do
      case $target in
        research | bug-team) model=yes ;;
        everything) ;;
        *) echo "Unknown target: $target"; exit 1 ;;
      esac
      profiles+=(--profile "$target")
    done
    if [[ $model && $(setting LAB_MODEL_SERVER) == ollama ]]; then
      docker compose --profile ollama up -d ollama
      until docker compose exec -T ollama ollama list >/dev/null 2>&1; do sleep 1; done
      docker compose exec -T ollama ollama pull "$(setting OLLAMA_MODEL)" # quick if it is there
    fi
    docker compose "${profiles[@]}" up -d --build
    "./$(basename "$0")" status ;;
  status)
    docker compose "${all[@]}" ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}' ;;
  logs) docker compose "${all[@]}" logs --tail 100 "${@:2}" ;;
  token) setting LAB_TOKEN ;;
  reset) docker compose --profile bug-team up -d --force-recreate --no-deps bug-team ;;
  stop) docker compose "${all[@]}" down ;;
  remove) docker compose "${all[@]}" down -v && rm -f .env ;;
  *) sed -n '2,8s/^# \{0,1\}//p' "$0"; exit 1 ;;
esac
