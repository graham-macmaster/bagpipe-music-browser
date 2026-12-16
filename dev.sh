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
# trap can stop all, with their children. They read no input: a background
# group that touches the terminal (Vite's key shortcuts) would be stopped.
set -m
npm run dev -- --strictPort </dev/null &
vite=$!
npx vite build --watch </dev/null &
build=$!
(cd "$root/backend" && exec uv run watchfiles --filter python "bagpipe serve $*" src) </dev/null &
backend=$!
set +m
cleanup() {
    trap '' INT TERM HUP EXIT
    kill -TERM -- "-$vite" "-$build" "-$backend" 2>/dev/null || true
    wait 2>/dev/null || true
}
trap 'cleanup; exit 130' INT
trap 'cleanup; exit 143' TERM HUP
trap cleanup EXIT

echo "Open http://localhost:5173 (the backend is on :8000)"
# Exit, and so stop the rest, as soon as any one dies.
while :; do
    for job in vite build backend; do
        eval "pid=\$$job"
        # shellcheck disable=SC2154  # pid is set by the eval above
        if ! kill -0 "$pid" 2>/dev/null; then
            echo "dev.sh: $job stopped; stopping the rest" >&2
            exit 1
        fi
    done
    sleep 1
done
