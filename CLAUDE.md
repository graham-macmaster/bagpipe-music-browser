# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A personal library for bagpipe sheet music. Scans and photos are split into one PDF per tune by reading pages with the Claude API, loaded into a Postgres library, and browsed/searched/played through a React web app served by the same Python process. Google Drive holds the music files; the database holds metadata only. `backend/README.md` is the user-facing manual (setup, Drive, adding music, LAN use) - read it for behaviour details.

Design history lives in `docs/superpowers/specs/` and `docs/superpowers/plans/` (one spec + plan per feature, dated).

## Commands

Backend (run from `backend/`, Python 3.13, `uv`). Tests need Postgres up: `docker compose -f ../docker-compose.yml up -d --wait` (port 5433). Each test run creates and drops its own throwaway database.

    uv sync
    uv run ruff check && uv run ruff format --check && uv run mypy src eval && uv run pytest -q   # what CI runs
    uv run pytest tests/library/test_lists.py -q            # one file
    uv run pytest tests/api/test_api.py -q -k name          # one test

Frontend (run from `frontend/`):

    npm run lint && npm run typecheck && npm test           # eslint (0 warnings), tsc, vitest
    npx vitest run src/lists/List.test.tsx                  # one unit test file
    npm run build && npm run e2e                            # Playwright; build first; first time: npx playwright install
    npx playwright test e2e/lists.spec.ts --project=desktop # one e2e spec, one device

Run the app with `./dev.sh` from the top (`--lan` for other devices). It starts the DB, Vite with hot reload (open :5173; it proxies `/api` to :8000), `vite build --watch` (keeps the web app that :8000 serves current) and `bagpipe serve` under `watchfiles`, which restarts it when Python changes. The DB container has `restart: unless-stopped`. Stop `dev.sh` before `npm run build` or `npm run e2e`: they share the build folder, which the watch build empties on every rebuild.

Git hooks use `pre-commit` (`.pre-commit-config.yaml`). Install once with `uvx pre-commit install`. On commit: whitespace/line endings, JSON/TOML/YAML, prettier (Markdown prose stays on one line) and markdownlint, shellcheck, actionlint, gitleaks, a block on committing scans/`test_data/`, ruff and eslint. On push: mypy and tsc. Run everything with `uvx pre-commit run --all-files`.

CLI entry point is `bagpipe` (`backend/src/bagpipe/cli.py`): `extract`, `load`, `serve`, `passcode`, `drive check|push|backup`, `restore`.

## Architecture

Pipeline, in order: **extraction -> library -> api -> frontend**, with **storage** and **jobs** cutting across.

- `bagpipe.extraction` - pure pipeline from source files (PDF/JPEG/PNG/HEIC) to tune PDFs plus `index.json`: ingest/render pages, `analyze` (Claude vision, behind the `Analyzer`/`Reader` protocols so tests inject fakes), `normalize`, `assemble` tunes across pages, `books` attribution, `split` into PDFs. Per-page results are cached by analyzer `fingerprint`, so changing the reading method invalidates the cache and enables "re-read with newer method". `cost` estimates before any spend; budgets are enforced before each page/batch.
- `bagpipe.library` - SQLAlchemy 2 models (`models.py`) and Alembic migrations (`migrations/versions/`, numbered `000N_*.py`; schema changes need a new migration). `load` ingests an extract folder idempotently without overwriting user edits (edited/reviewed tunes missing from a reload are flagged `missing_from_reload`). Also search, edit, identity (the same tune from several sources is one result), flags, lists, shelf/books, access (passcode), backup.
- `bagpipe.storage` - `Storage` protocol (`base.py`) with Google Drive implementation (`google.py`, OAuth in `oauth.py`, encrypted token in `vault.py`) and an in-memory `fake.py` for tests. The library records file _names_ and content hashes, not locations, so files can be moved/renamed in Drive. `cache.py` is a local page cache, `rebuild.py` regenerates missing derived files from sources, `autobackup.py` backs up the DB to Drive after changes, `push.py` uploads an existing library.
- `bagpipe.jobs` - "Add music" and re-read workflows. Uses `procrastinate` on Postgres for scheduling only; durable job state lives in our own tables (`Job`, `Run`, `Reading`), and `advance.py` moves a job one step at a time so it survives restarts. A Postgres advisory lock (`queue.py`) ensures only one `serve` works the queue. Large adds go via the Claude batch API; re-reads produce proposals that the user must accept (`accept.py`).
- `bagpipe.api` - FastAPI app assembled in `app.py` by `add_*` functions per area (adds, auth, drive, flags, lists, proposals, local origin guard). `add_web` must be registered last: it serves the built SPA and answers any GET not claimed by an API route. Schemas in `schemas.py`. The server is local-only unless `--lan`, which requires a passcode.
- `frontend/` - React 19 + TanStack Router/Query + Vite, one folder per feature under `src/` (`search`, `tune`, `books`, `lists`, `add`, `review`, `drive`, `auth`, ...), API client/types in `src/api/`. `vite build` outputs into `backend/src/bagpipe/web/` (gitignored), which is what Python serves, so rebuild the frontend before running `serve` against UI changes.

## Testing notes

- Backend `tests/conftest.py` points config/cache/work dirs at temp dirs so tests never see the machine's Drive settings. Shared migrated DB fixtures are in `tests/conftest_db.py`; `tests/builders.py` and per-package `outputs.py`/`support.py` build fixtures. Storage and Claude are always faked in tests.
- Playwright e2e (`frontend/e2e/`) runs desktop, tablet (iPad) and phone (iPhone 14) projects against three servers started by `backend/tests/ui_server.py` (ports 8765 open, 8766 passcode-locked, 8767 with fake Drive + fake Claude), seeded with made-up tunes. Run it by hand with `uv run python -m tests.ui_server --port 8765` to poke at the UI.
- `pytest` treats warnings as errors; mypy is `strict`; ruff line length is 100.
- `backend/eval/` scores extraction accuracy against hand-labelled golden cases (gitignored, copyrighted, costs API money - do not run without asking).

## Constraints

- Scans, extracted output, and `test_data/` are copyrighted music: never commit them (they are gitignored), and don't upload them anywhere.
- Page reading calls the Claude API with real cost; code paths that read pages must show the estimate and respect the spending limit.
- `main` is protected by a ruleset: work on a `graham/{topic}` branch and open a pull request (squash merge, CI checks `backend`, `frontend`, `browser` must pass). Only the owner merges; never push to `main`.
