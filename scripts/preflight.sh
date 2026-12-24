#!/usr/bin/env bash
# Check that this computer can run the assistant. Changes nothing.
#   scripts/preflight.sh [--mode t3|local]
# Exits 1 if something must be fixed by hand. Missing packages are only warnings,
# because install.sh offers to install them.
source "$(dirname "$0")/../env.sh"
TESTED_T3=0.1.17
mode="${VOICE_MODE:-t3}"
[[ ${1:-} == --mode ]] && mode="${2:-}"
[[ $mode == t3 || $mode == local ]] || { echo "--mode must be t3 or local"; exit 2; }

failed=0
ok() { echo "  ok    $1"; }
warn() { echo "  warn  $1"; }
fail() { echo "  FAIL  $1"; failed=1; }
have() { command -v "$1" >/dev/null 2>&1; }

echo "Preflight ($mode mode)"
if have pacman; then ok "Omarchy/Arch"; else fail "only Omarchy/Arch is supported (no pacman)"; fi

if gpu=$(nvidia-smi --query-gpu=memory.total,memory.free,name --format=csv,noheader,nounits 2>/dev/null) && [[ -n $gpu ]]; then
  IFS=',' read -r total free name <<<"$(head -1 <<<"$gpu")"
  total=${total// /} free=${free// /}
  need=2000
  [[ $mode != local ]] || need=7000
  ok "NVIDIA GPU:${name}, ${total} MiB"
  ((total >= need)) || warn "less than ${need} MiB of GPU memory; untested"
  ((free >= need)) || warn "only ${free} MiB of GPU memory free now"
else
  fail "no working NVIDIA driver (nvidia-smi failed)"
fi

if [[ -d $ROOT/server/.venv && -d $ROOT/models/hf ]]; then
  ok "already downloaded"
else
  need=8
  [[ $mode != local ]] || need=14
  avail=$(($(df --output=avail -k "$ROOT" | tail -1) / 1024 / 1024))
  if ((avail >= need)); then ok "${avail} GB free disk"; else fail "${avail} GB free disk; need about ${need} GB"; fi
fi

for tool in uv curl git npm; do
  if have "$tool"; then ok "$tool"; else warn "$tool is missing; install.sh will offer to install it"; fi
done

if [[ $mode == local ]]; then
  if have ollama; then ok "ollama"; else warn "ollama is missing; install.sh will offer to install it"; fi
else
  if have t3; then
    version=$(t3 --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1)
    if [[ $version == "$TESTED_T3" ]]; then
      ok "T3 Code $version"
    elif [[ ${VOICE_ALLOW_UNTESTED_T3:-} == 1 ]]; then
      warn "T3 Code ${version:-unknown} is untested (tested: $TESTED_T3)"
    else
      fail "T3 Code ${version:-unknown}; tested with $TESTED_T3 (set VOICE_ALLOW_UNTESTED_T3=1 to try anyway)"
    fi
  else
    fail "the t3 command is not on PATH; install T3 Code $TESTED_T3"
  fi
  if curl -sf -m 3 "${T3_URL:-http://127.0.0.1:3773}/.well-known/t3/environment" >/dev/null 2>&1; then
    ok "T3 Code is running"
  else
    fail "T3 Code is not running at ${T3_URL:-http://127.0.0.1:3773}"
  fi
  if have claude && claude auth status >/dev/null 2>&1; then
    ok "Claude is signed in"
  else
    warn "could not confirm a signed-in Claude provider; check T3 Code's provider settings"
  fi
  if compgen -G "${T3_HOME:-$HOME/.t3}/scratch/*" >/dev/null; then
    ok 'a "No project" thread has been used'
  else
    warn 'start one "No project" thread in T3 Code first; the voice thread needs that project'
  fi
  if have hyprctl; then ok "Hyprland"; else warn "no hyprctl: Follow T3 and screen-lock detection will not work"; fi
fi

have google-chrome-stable || have chromium || warn "no Chrome or Chromium found; the page is only tested in Chrome"
exit $failed
