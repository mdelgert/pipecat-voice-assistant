#!/usr/bin/env bash
# Everything that needs no GPU, T3 Code or browser. CI runs exactly this.
set -euo pipefail
cd "$(dirname "$0")/.."
echo "--- shell"
for file in env.sh ./*.sh scripts/*.sh tests/*.sh tests/bin_hyprctl; do bash -n "$file"; done
uvx --from shellcheck-py==0.11.0.1 shellcheck -S warning -e SC1091 ./*.sh scripts/*.sh tests/bin_hyprctl
echo "--- install scripts"
tests/test_install.sh
echo "--- python"
ruff=$(awk '/^name = "ruff"$/{getline; gsub(/version = |"/, ""); print}' server/uv.lock)
(cd server && uvx "ruff@$ruff" check . ../tests/test_units.py ../tests/mic_lifecycle.py)
uv run --no-project --with httpx --with websockets --with loguru python tests/test_units.py
echo "--- client"
scripts/build_client.sh >/dev/null
node --test tests/media.test.mjs
echo "All checks passed."
