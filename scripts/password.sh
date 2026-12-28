#!/usr/bin/env bash
# The sign-in for the page. Needed before it can be reached from another device.
#   scripts/password.sh set [--stdin]     username and password (--stdin: one per line)
#   scripts/password.sh remove | status
source "$(dirname "$0")/../env.sh"
py="$ROOT/server/.venv/bin/python"
[[ -x $py ]] || { echo "Not installed; run $ROOT/install.sh" >&2; exit 1; }
exec "$py" "$ROOT/server/auth.py" "$@"
