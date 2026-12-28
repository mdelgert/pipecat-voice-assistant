#!/usr/bin/env bash
# Look up the locked dependencies in the public advisory databases. CI runs exactly
# this; it needs the network, uv and npm, and installs nothing into the project.
set -euo pipefail
cd "$(dirname "$0")/.."
work=$(mktemp -d)
trap 'rm -rf -- "${work:?}"' EXIT

# Accepted advisories. Each needs a reason, and a check that the reason still holds.
# GHSA-rr9w-vmjp-9cg9 (CVE-2026-137940), Pillow 13.0.0: ImageMath divide and modulo
# can crash the process. No fixed release on 2026-12-28. Nothing here or in Pipecat
# imports ImageMath. Remove this once Pillow is upgraded past 13.0.0.
ignored=(--ignore-vuln GHSA-rr9w-vmjp-9cg9)

echo "--- python"
(cd server && uv export --frozen --no-emit-project -q) >"$work/requirements.txt"
uvx pip-audit==2.10.1 --disable-pip -r "$work/requirements.txt" "${ignored[@]}"

echo "--- ImageMath stays unused"
pipecat=$(awk '/^name = "pipecat-ai"$/{getline; gsub(/version = |"/, ""); print}' server/uv.lock)
uv pip install -q --no-deps --target "$work/pipecat" "pipecat-ai==$pipecat"
if grep -rn --include='*.py' ImageMath server/*.py "$work/pipecat/pipecat"; then
  echo "ImageMath is used now, so GHSA-rr9w-vmjp-9cg9 can no longer be ignored." >&2
  exit 1
fi

echo "--- client"
(cd client && npm audit --package-lock-only)
echo "No unaccepted advisories."
