#!/usr/bin/env bash
# Check that this computer can run the assistant. Changes nothing.
#   scripts/preflight.sh
# Exits 1 if something must be fixed by hand. Missing packages are only warnings,
# because install.sh offers to install them.
source "$(dirname "$0")/../env.sh"
failed=0
ok() { echo "  ok    $1"; }
warn() { echo "  warn  $1"; }
fail() { echo "  FAIL  $1"; failed=1; }
have() { command -v "$1" >/dev/null 2>&1; }

echo "Preflight"
if have pacman; then ok "Omarchy/Arch"; else fail "only Omarchy/Arch is supported (no pacman)"; fi

if gpu=$(nvidia-smi --query-gpu=memory.total,memory.free,name --format=csv,noheader,nounits 2>/dev/null) && [[ -n $gpu ]]; then
  IFS=',' read -r total free name <<<"$(head -1 <<<"$gpu")"
  total=${total// /} free=${free// /}
  need=7000
  [[ -z ${LLM_BASE_URL:-} ]] || need=2000
  ok "NVIDIA GPU:${name}, ${total} MiB"
  ((total >= need)) || warn "less than ${need} MiB of GPU memory; untested"
  ((free >= need)) || warn "only ${free} MiB of GPU memory free now"
else
  fail "no working NVIDIA driver (nvidia-smi failed); with an AMD GPU, use scripts/get-docker.sh"
fi

if [[ -d $ROOT/server/.venv && -d $ROOT/models/hf ]]; then
  ok "already downloaded"
else
  need=14
  avail=$(($(df --output=avail -k "$ROOT" | tail -1) / 1024 / 1024))
  if ((avail >= need)); then ok "${avail} GB free disk"; else fail "${avail} GB free disk; need about ${need} GB"; fi
fi

for tool in uv curl git npm; do
  if have "$tool"; then ok "$tool"; else warn "$tool is missing; install.sh will offer to install it"; fi
done

if [[ -n ${LLM_BASE_URL:-} ]]; then
  ok "language model server: $LLM_BASE_URL"
elif have ollama; then
  ok "ollama"
else
  warn "ollama is missing; install.sh will offer to install it"
fi
have hyprctl || warn "no hyprctl: screen-lock detection will not work"

have google-chrome-stable || have chromium || warn "no Chrome or Chromium found; the page is only tested in Chrome"
exit $failed
