#!/usr/bin/env bash
# Browser tests (need the GPU, the local model and Google Chrome). Each run starts
# its own bot on port 7862 with empty settings and history in a temporary folder.
#   tests/run.sh        end-to-end voice test, with timings
#   tests/run.sh chat   typing, talking, history, models, tools and reconnects
#   tests/run.sh ui     controls, voice setting and permission fallbacks
#   tests/run.sh tools  a spoken delete needs a click
#   tests/run.sh mic    microphone off unless clicked, idle, lock
#   tests/run.sh settings closing safely, offered models, MCP sign-in, instructions
#   tests/run.sh access sign-in set from the page; strangers kept out without one
#   tests/run.sh offline voice and typing with no network, and a cable that comes and goes
#   tests/run.sh remote sign-in and voice from a phone-sized page over an HTTPS proxy
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
if [[ ${1:-} == offline && -z ${2:-} ]]; then
  # Each part has a network namespace with only 127.0.0.1. Two run at once: every one
  # loads Whisper, 1.1 GB of GPU memory.
  cd "$ROOT" && mkdir -p logs
  [[ -f logs/mic.wav ]] || server/.venv/bin/python tests/make_audio.py logs/mic.wav >/dev/null
  uvx --with playwright==1.66.1 python -c '' # so that both are in uv's cache
  uvx "$(grep -o 'mcp-server-time==[0-9.]*' mcp.example.json)" --help >/dev/null
  part() { unshare -Urnm --fork --kill-child tests/run.sh offline "$1" >"logs/offline-$1.log" 2>&1; }
  failed=0
  part talk & talking=$!
  part alone || failed=1
  part cut || failed=1
  wait $talking || failed=1
  cat logs/offline-{alone,talk,cut}.log
  exit $failed
fi
work="$(mktemp -d)"
export PORT="${TEST_PORT:-7862}" VOICE_CONFIG=/dev/null
export VOICE_CONFIG_DIR="$work/config" VOICE_DATA_DIR="$work/data"
unset LLM_BASE_URL LLM_MODEL LLM_API_KEY MCP_CONFIG VOICE_HOST VOICE_HOSTS
source "$ROOT/env.sh"
export HF_HUB_OFFLINE=1 PYTHONUNBUFFERED=1
cd "$ROOT"
# No MCP servers, not even the default clock: each suite adds its own.
mkdir -p -m 700 "$VOICE_CONFIG_DIR" && echo '{"mcpServers": {}}' >"$VOICE_CONFIG_DIR/mcp.json"
mkdir -p logs/e2e logs/fake-bin
# A locked screen switches the microphone off, so no suite may see the real one.
cp tests/bin_hyprctl logs/fake-bin/hyprctl && chmod +x logs/fake-bin/hyprctl
export PATH="$ROOT/logs/fake-bin:$PATH"
url="http://localhost:$PORT/client/"
if [[ -f logs/bot.pid ]] && kill -0 "$(cat logs/bot.pid)" 2>/dev/null; then
  echo "A bot from this folder is running; stop it first (./stop.sh)"; exit 1
fi
vram=
proxy=
model=
finish() {
  [[ -z $model ]] || kill "$model" 2>/dev/null || true
  [[ -z $vram ]] || kill "$vram" 2>/dev/null || true
  [[ -z $proxy ]] || kill "$proxy" 2>/dev/null || true
  [[ -z ${PROXY:-} ]] || docker rm -f voice-test-proxy >/dev/null 2>&1 || true
  ./stop.sh >/dev/null || true
  rm -rf -- "${work:?}"
}
trap finish EXIT
# wav NAME [timeline]: make the fake microphone's speech once.
wav() { [[ -f logs/$1 ]] || server/.venv/bin/python tests/make_audio.py "logs/$1" ${2:+"$2"} >/dev/null; }
browser() { uvx --with playwright==1.66.1 --with numpy python "$@"; }

case ${1:-} in
  chat)  # starts and restarts its own bot, to test reconnecting
    wav ui-mic.wav ui
    timeout 600 uvx --with playwright==1.66.1 python tests/chat_ui.py logs/ui-mic.wav "$url" ;;
  tools)
    wav tools-mic.wav tools
    timeout 700 uvx --with playwright==1.66.1 python tests/tools_ui.py logs/tools-mic.wav "$url" ;;
  mic)
    export FAKE_LOCK="$ROOT/logs/fake-lock" VOICE_IDLE_SECONDS=15
    ./start.sh >/dev/null
    timeout 700 uvx --with playwright==1.66.1 python tests/mic_lifecycle.py "$url" ;;
  ui)
    wav ui-mic.wav ui
    ./start.sh >/dev/null
    timeout 240 uvx --with playwright==1.66.1 --with numpy python tests/ui.py \
      logs/ui-mic.wav logs/bot.log "$url" ;;
  settings)
    wav ui-mic.wav ui
    ./start.sh >/dev/null
    timeout 500 uvx --with playwright==1.66.1 python tests/settings_ui.py logs/ui-mic.wav "$url" ;;
  access)
    export VOICE_HOST=0.0.0.0 # it tries the computer's own network address
    ./start.sh >/dev/null
    timeout 500 uvx --with playwright==1.66.1 python tests/access_ui.py "$url" "$PORT" ;;
  offline)
    ip link set lo up
    # Its own process numbers and logs; the speech was made before.
    mkdir "$work/logs" && cp logs/mic.wav "$work/logs/" && cp -r logs/fake-bin "$work/logs/"
    mount --bind "$work/logs" logs
    # Names are looked up at 127.0.0.53, where the test listens.
    resolv=$(readlink -f /etc/resolv.conf)
    echo 'nameserver 127.0.0.53' >"$work/resolv.conf"
    [[ ! -d /run/systemd/resolve ]] || mount -t tmpfs none /run/systemd/resolve
    [[ -e $resolv ]] || touch "$resolv"
    mount --bind "$work/resolv.conf" "$resolv"
    wav mic.wav
    server/.venv/bin/python tests/fake_llm.py 8999 &
    model=$!
    export LLM_BASE_URL=http://127.0.0.1:8999/v1 LLM_MODEL=fake-small LLM_API_KEY=test-key
    ./start.sh >/dev/null || { tail -20 logs/bot.log; exit 1; }
    timeout 400 uvx --offline --with playwright==1.66.1 python tests/offline_ui.py \
      "$2" logs/mic.wav "$url" "$VOICE_CONFIG_DIR/mcp.json" ;;
  remote)
    wav ui-mic.wav ui
    export VOICE_HOSTS=voice.test
    proxy_port=$((PORT + 100))
    printf 'tester\na long test password\n' | scripts/password.sh set --stdin >/dev/null
    openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=voice.test \
      -addext subjectAltName=DNS:voice.test -keyout "$work/key.pem" -out "$work/cert.pem" 2>/dev/null
    # PROXY=nginx or caddy uses the real thing (Docker), configured as the docs say.
    chmod 755 "$work"
    chmod 644 "$work/key.pem" # a throwaway key, for a proxy running as another user
    case ${PROXY:-} in
      nginx)
        cat >"$work/nginx.conf" <<CONF
events {}
http { server {
  listen 127.0.0.1:$proxy_port ssl;
  ssl_certificate /w/cert.pem; ssl_certificate_key /w/key.pem;
  location / {
    proxy_pass http://127.0.0.1:$PORT;
    proxy_set_header Host \$http_host;
    proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto \$scheme;
  }
} }
CONF
        docker run -d --rm --name voice-test-proxy --network host -v "$work:/w:ro" \
          -v "$work/nginx.conf:/etc/nginx/nginx.conf:ro" nginx:alpine >/dev/null ;;
      caddy)
        cat >"$work/Caddyfile" <<CONF
{
  admin off
  auto_https disable_redirects
}
https://voice.test:$proxy_port {
  bind 127.0.0.1
  tls /w/cert.pem /w/key.pem
  reverse_proxy 127.0.0.1:$PORT
}
CONF
        docker run -d --rm --name voice-test-proxy --network host -v "$work:/w:ro" \
          caddy:alpine caddy run --config /w/Caddyfile --adapter caddyfile >/dev/null ;;
      *)
        python3 tests/tls_proxy.py "$proxy_port" "$PORT" "$work/cert.pem" "$work/key.pem" &
        proxy=$! ;;
    esac
    ./start.sh >/dev/null
    timeout 400 uvx --with playwright==1.66.1 python tests/remote_ui.py \
      logs/ui-mic.wav "$url" "$proxy_port" "$work/cert.pem" "$work/key.pem" ;;
  "")
    wav mic.wav
    ./start.sh >/dev/null
    : >logs/metrics.jsonl
    nvidia-smi --query-gpu=timestamp,memory.used --format=csv,noheader,nounits -lms 200 >logs/vram.csv &
    vram=$!
    timeout 180 uvx --with playwright==1.66.1 python tests/e2e.py logs/mic.wav logs/e2e "$url" >/dev/null
    server/.venv/bin/python tests/report.py ;;
  *) echo "Unknown test: $1"; exit 1 ;;
esac
