#!/usr/bin/env bash
# Look for secrets and personal details in the commits about to be pushed.
#   tests/check_push.sh [BASE]   default: the upstream branch, else origin/master
# A match stops the push; read it, and remove it from history if it is real.
set -euo pipefail
cd "$(dirname "$0")/.."
base="${1:-$(git rev-parse -q --abbrev-ref '@{upstream}' 2>/dev/null || echo origin/master)}"
echo "Checking $base..HEAD"
secrets='sk-(ant-|proj-)?[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}'
secrets+='|AKIA[0-9A-Z]{16}|BEGIN [A-Z ]*PRIVATE KEY|eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}'
# Home folders, and email addresses other than examples.
personal="/home/$(id -un)/|[A-Za-z0-9._%+-]+@(gmail|yahoo|outlook|hotmail|icloud)\.com"
found=0
if git log -p --no-color "$base..HEAD" | grep -nE "^\+.*($secrets|$personal)"; then found=1; fi
if git diff --name-only "$base..HEAD" |
  grep -nE '(^|/)(\.env|secrets\.json|providers\.json|.*\.db|.*\.token|.*\.pem|.*\.key)$'; then found=1; fi
((found == 0)) || { echo "Found something that should not be published."; exit 1; }
echo "Nothing found."
