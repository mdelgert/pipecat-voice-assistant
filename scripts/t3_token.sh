#!/usr/bin/env bash
# Sign this assistant in to T3 Code's MCP server, or out again.
#   scripts/t3_token.sh issue [--write] [--ttl 30d]   read-only unless --write
#   scripts/t3_token.sh revoke
# The token goes only into a file that only you can read. With --write it can
# send messages to threads, which on some installs means running commands.
set -euo pipefail
source "$(dirname "$0")/../env.sh"
dir="${XDG_STATE_HOME:-$HOME/.local/state}/pipecat-voice-assistant"
token="$dir/t3-mcp.token" session="$dir/t3-mcp.session"
command -v t3 >/dev/null || { echo "The t3 command is not on PATH"; exit 1; }

revoke() {
  [[ -f $session ]] || return 0
  t3 auth session revoke "$(cat "$session")" >/dev/null || { echo "Could not revoke $(cat "$session")"; return 1; }
  rm -f -- "${token:?}" "${session:?}"
  echo "Revoked."
}

case ${1:-} in
  issue)
    shift
    scopes=(--scope orchestration:read) ttl=30d
    while (($#)); do
      case $1 in
        --write) scopes+=(--scope orchestration:operate) ;;
        --ttl) ttl="${2:?--ttl needs a duration}"; shift ;;
        *) echo "Unknown option $1"; exit 2 ;;
      esac
      shift
    done
    revoke
    umask 077
    mkdir -p "$dir"
    # T3's MCP server accepts only sessions for the "mcp-client" subject.
    t3 auth session issue --subject mcp-client "${scopes[@]}" --ttl "$ttl" \
      --label pipecat-voice-mcp --json |
      python3 -I -c '
import json, sys
text = sys.stdin.read()
data = json.loads(text[text.index("{"):])
open(sys.argv[1], "w").write(data["token"])
open(sys.argv[2], "w").write(data["sessionId"])
' "$token" "$session"
    echo "Signed in for $ttl (${scopes[*]//--scope /})."
    ;;
  revoke) revoke ;;
  *) echo "Usage: $0 issue [--write] [--ttl 30d] | revoke"; exit 2 ;;
esac
