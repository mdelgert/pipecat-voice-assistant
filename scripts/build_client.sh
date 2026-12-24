#!/usr/bin/env bash
# Build the web client from the versions locked in client/package-lock.json.
set -euo pipefail
cd "$(dirname "$0")/../client"
npm ci --no-audit --no-fund
npm run build
