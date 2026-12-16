# Local development experience

## Intent

One command brings up the database, the frontend with hot reload, and the
backend with auto-restart, so day-to-day work needs no manual rebuilds or
extra terminals.

## Goals

- `./dev.sh` starts the DB, Vite (HMR) and the backend, and stops what it
  started on Ctrl-C.
- Editing a `.tsx` or `.py` file shows up without a manual step.
- The DB comes back whenever Docker is running.

## Non-goals and anti-goals

- No reload logic in the app or CLI: `bagpipe serve` is unchanged, since it
  will be hosted elsewhere.
- No login-time autostart of the app (no launchd agent).
- `run.sh` (build once and serve) stays as it is.

## Approaches

- A. External watcher around the unchanged CLI (chosen): `watchfiles`
  (dev dependency only) restarts `bagpipe serve` when `backend/src` changes.
- B. Backend in Docker with Compose `develop.watch`: awkward for Drive
  OAuth, the local cache and LAN address detection. Rejected.
- C. Process manager (overmind/honcho/mprocs): extra tool per machine and
  still needs A underneath. Possible cosmetic layer later.
- D. Dev-only uvicorn app factory: duplicates `_serve` wiring. Rejected.

## Design

- `dev.sh`: check Docker, `docker compose up -d --wait`, `npm ci` only when
  `package-lock.json` is newer than `node_modules`, run `vite` and
  `uv run watchfiles "bagpipe serve" src` together, trap to stop both.
- `docker-compose.yml`: `restart: unless-stopped` on `db`.
- `backend/pyproject.toml`: add `watchfiles` to the dev group.
- Update the developer sections of `README.md`, `backend/README.md` and
  `CLAUDE.md`.

## Left to the builder

Port clash handling, whether to open the browser (default: no), exact
shutdown mechanics. Verify by editing a `.tsx` and a `.py` file while
`dev.sh` runs, and confirm the job queue's advisory lock is released across
restarts.
