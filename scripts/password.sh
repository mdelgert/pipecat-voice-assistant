#!/usr/bin/env bash
# The sign-in for the page. Needed before it can be reached from another device.
#   scripts/password.sh set [--stdin]     username and password (--stdin: one per line)
#   scripts/password.sh remove | status
source "$(dirname "$0")/../env.sh"
exec python3 "$ROOT/server/auth.py" "$@"
