#!/bin/sh
# Rebuild the web app and run it. Options go to `bagpipe serve`, e.g. ./run.sh --lan
set -eu
root=$(cd "$(dirname "$0")" && pwd)

if ! docker info >/dev/null 2>&1; then
    echo "Docker is not running. Start it, then run this again." >&2
    exit 1
fi
docker compose -f "$root/docker-compose.yml" up -d --wait

cd "$root/frontend"
npm ci --no-audit --no-fund
npm run build

cd "$root/backend"
exec uv run bagpipe serve "$@"
