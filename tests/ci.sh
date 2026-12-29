#!/usr/bin/env bash
# Everything that needs no GPU, T3 Code or browser. CI runs exactly this.
set -euo pipefail
cd "$(dirname "$0")/.."
echo "--- shell"
for file in env.sh ./*.sh scripts/*.sh tests/*.sh tests/bin_hyprctl; do bash -n "$file"; done
uvx --from shellcheck-py==0.11.0.1 shellcheck -S warning -e SC1091 ./*.sh scripts/*.sh tests/bin_hyprctl
if docker compose version >/dev/null 2>&1; then
  docker compose config -q
  RENDER_GID=1 docker compose -f compose.amd.yaml config -q
fi
echo "--- install scripts"
tests/test_install.sh
tests/test_deploy.sh
echo "--- python"
ruff=$(awk '/^name = "ruff"$/{getline; gsub(/version = |"/, ""); print}' server/uv.lock)
(cd server && uvx "ruff@$ruff" check . ../tests)
python3 tests/test_units.py
echo "--- MCP, against a test server"
pipecat=$(awk '/^name = "pipecat-ai"$/{getline; gsub(/version = |"/, ""); print}' server/uv.lock)
mcp=$(awk '/^name = "mcp"$/{getline; gsub(/version = |"/, ""); print}' server/uv.lock)
uv run --no-project --with "pipecat-ai==$pipecat" --with "mcp==$mcp" python tests/mcp_integration.py
uv run --no-project --with "pipecat-ai==$pipecat" --with "mcp==$mcp" python tests/mcp_elicitation.py
echo "--- http and https addresses, by name"
anthropic=$(awk '/^name = "anthropic"$/{getline; gsub(/version = |"/, ""); print}' server/uv.lock)
uv run --no-project --with "pipecat-ai[anthropic]==$pipecat" --with "mcp==$mcp" python tests/addresses.py
echo "--- chats, settings and model services, against fake providers"
fastapi=$(awk '/^name = "fastapi"$/{getline; gsub(/version = |"/, ""); print}' server/uv.lock)
argon2=$(awk '/^name = "argon2-cffi"$/{getline; gsub(/version = |"/, ""); print}' server/uv.lock)
uv run --no-project --with "pipecat-ai[anthropic,runner,webrtc]==$pipecat" --with "mcp==$mcp" \
  --with "fastapi==$fastapi" --with httpx --with "argon2-cffi==$argon2" python tests/app_integration.py
echo "--- client"
scripts/build_client.sh >/dev/null
node --test tests/media.test.mjs tests/link.test.mjs
echo "All checks passed."
