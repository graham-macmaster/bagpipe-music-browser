# Dev Experience Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `./dev.sh` brings up the DB, Vite with HMR and an auto-restarting backend with one command.

**Architecture:** A shell script orchestrates Docker Compose, Vite and the `watchfiles` CLI wrapped around the unchanged `bagpipe serve`. No app or CLI code changes.

**Tech Stack:** POSIX sh, Docker Compose, Vite, `watchfiles` (dev dependency), uv.

**Spec:** `docs/superpowers/specs/2026-12-16-dev-experience-design.md`

## Global Constraints

- `cli.py` and `app.py` are not modified.
- `run.sh` is not modified.
- `watchfiles` goes in the `dev` dependency group only.
- Work directly on `main` (project override); Conventional Commits.

## Review Focus

- Ctrl-C leaves no orphan vite, watchfiles or bagpipe processes.
- Docker not running: clear message, non-zero exit (same as run.sh).
- Port 8000 or 5173 already in use: the failure is visible, not silent.
- A syntax error in a .py file: the watcher keeps running and recovers on the next save.
- Backend restart releases the queue advisory lock so the new process takes over.

---

### Task 1: dev.sh, compose restart policy, dependency

**Files:**

- Create: `dev.sh` (executable)
- Modify: `docker-compose.yml` (db service), `backend/pyproject.toml` (dev group), `backend/uv.lock`

- [ ] **Step 1:** Add `restart: unless-stopped` to the `db` service; add `watchfiles` to the `dev` group and run `uv sync` from `backend/`.
- [ ] **Step 2:** Write `dev.sh` (`set -eu`): same Docker check as `run.sh`; `docker compose up -d --wait`; in `frontend/`, `npm ci --no-audit --no-fund` only when `node_modules` is missing or `package-lock.json` is newer; start `npm run dev` in the background; `trap` on INT/TERM/EXIT to kill the process group of the background job; run in the foreground from `backend/`: `uv run watchfiles "bagpipe serve $*" src` (args pass through, e.g. `--lan`). Print `Open http://localhost:5173` first.
- [ ] **Step 3:** Verify: run `./dev.sh`; `curl -s localhost:5173` returns HTML and `curl -s localhost:5173/api/<an existing GET route>` returns JSON via the proxy.
- [ ] **Step 4:** Verify reload: touch a `.tsx` file (HMR log in vite output); add and then revert a trivial change in a `.py` file under `backend/src` and see the backend restart in the output. Introduce a syntax error, confirm the watcher survives, then fix it.
- [ ] **Step 5:** Verify the Review Focus items: Ctrl-C then `pgrep -fl "vite|watchfiles|bagpipe serve"` is empty; stop Docker and confirm the message; occupy port 8000 and confirm the error shows.
- [ ] **Step 6:** Commit `feat: add dev.sh with live reload`.

### Task 2: Docs

**Files:**

- Modify: `README.md` (For developers), `backend/README.md` (line ~200 dev note), `CLAUDE.md` (Commands)

- [ ] **Step 1:** Replace the two-terminal `npm run dev` + `serve` instructions with `./dev.sh` (and note `./run.sh` is build-once-and-serve); mention the DB restarts with Docker.
- [ ] **Step 2:** Run `git diff` to confirm only docs changed; commit `docs: document dev.sh`.
