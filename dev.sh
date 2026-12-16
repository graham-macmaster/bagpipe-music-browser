#!/bin/sh
# Develop with live reload: database, Vite (hot reload), a watching build of the
# web app (what the backend serves on :8000, e.g. for --lan) and the backend
# (restarts when Python changes). Options go to `bagpipe serve`, e.g. ./dev.sh --lan
# Open http://localhost:5173. Ctrl-C stops everything this script started.
set -eu
root=$(cd "$(dirname "$0")" && pwd)

if ! docker info >/dev/null 2>&1; then
    echo "Docker is not running. Start it, then run this again." >&2
    exit 1
fi
docker compose -f "$root/docker-compose.yml" up -d --wait

cd "$root/frontend"
if [ ! -d node_modules ] || [ package-lock.json -nt node_modules ]; then
    npm ci --no-audit --no-fund
    touch node_modules
fi

# Each process runs as a background job in its own process group, so one
# trap can stop all, with their children, whether it gets Ctrl-C or a TERM.
set -m
npm run dev -- --strictPort &
vite=$!
npx vite build --watch &
build=$!
(cd "$root/backend" && exec uv run watchfiles --filter python "bagpipe serve $*" src) &
backend=$!
set +m
cleanup() {
    trap '' INT TERM EXIT
    kill -TERM -- "-$vite" "-$build" "-$backend" 2>/dev/null || true
    wait 2>/dev/null || true
}
trap cleanup INT TERM EXIT

echo "Open http://localhost:5173 (the backend is on :8000)"
# Exit, and so stop the rest, as soon as either one dies.
while kill -0 "$vite" 2>/dev/null && kill -0 "$build" 2>/dev/null && kill -0 "$backend" 2>/dev/null; do
    sleep 1
done
