# Bagpipe Music Browser

A personal library for bagpipe sheet music. Point it at your scanned books and
phone photos of loose sheets, and it splits them into one PDF per tune, then
lets you search, sort into lists, and play from them on a laptop, tablet or
phone.

If you have ever hunted through five books and a folder of photos for "that
2/2 march in A", this is for that.

> **Status:** a personal project that I use myself, not a product. It runs on
> your own computer, with your own database and your own API key. There is no
> hosted version and no release schedule.

## What it does

- **Splits scans into tunes.** Feed it a PDF of a whole book, a folder of
  photos, or a mix. It reads each page with Claude's vision model and works out
  where every tune starts and ends, even when a tune runs across pages or a
  page holds several. You get one PDF per tune.
- **Finds tunes by what they are.** Search by title, composer, tune type (reel,
  jig, 6/8 march, strathspey, and so on), time signature, or number of parts.
  The same tune that appears in three books is one result, not three.
- **Browses books page by page.** Open a book and leaf through it as printed,
  jump to a page number, or take a random page. Tap a tune to open it, and jump
  from a tune back to its page in the book.
- **Builds ordered lists.** Collect tunes into named lists, such as a
  competition MSR or medley, in the order you will play them. A tune can be in
  any number of lists, and Favorites is just a list with a one-tap star.
- **Works as a music stand.** A full-screen view for tablets and phones. Turn
  pages by swiping, tapping the edges, or with a Bluetooth page-turn pedal.
- **Lets you correct it.** Fix a title or tune type, mark a tune as reviewed,
  or flag a bad reading. A flagged page can be read again with a newer method.
  You see the before and after and decide whether to accept it. Your own edits
  are never silently overwritten.
- **Keeps your music in Google Drive.** The database holds only metadata. The
  PDFs and original scans live in a Drive folder you own, with a local cache for
  offline use and automatic backups of the library's details.

## How it works

```
 scans / photos          Claude reads            Postgres             React app
 PDF, JPEG, PNG, HEIC -> each page, finds   ->  metadata for     ->  search, books,
                         the tunes, splits       every tune           lists, music stand
                         one PDF per tune
                              |
                         Google Drive holds the PDFs and your originals
```

One Python process does the extraction, runs the API, and serves the web app.
The pipeline has four stages: **extraction**, **library**, **api**, and
**frontend**. Storage (Drive) and background jobs cut across them.

- `backend/` is Python 3.13 with FastAPI, SQLAlchemy 2 and Alembic on Postgres.
  Page reading uses the Claude API. Large "Add music" jobs go through Claude's
  batch API at about half price, and their state is kept in the database so they
  survive restarts.
- `frontend/` is React 19 with TanStack Router and Query, built with Vite.
- `docs/superpowers/` holds a design spec and an implementation plan for each
  feature, dated, if you want to see why things are the way they are.

### Things I care about in the design

- **Cost is never a surprise.** Reading pages costs real money. Every path that
  reads a page shows an estimate first, and enforces a spending limit (default
  $10) before each page or batch. Results are cached per page, so running the
  same thing twice costs nothing the second time.
- **Your edits win.** Reloading a library never overwrites what you changed. A
  tune you edited that a re-read no longer finds is kept and flagged, not
  deleted.
- **Files can move.** The library records file names and content hashes, not
  Drive locations, so you can rename and reorganise folders in Drive freely.
- **Local by default.** The server listens only on your own computer. Serving
  other devices on your network is opt-in and requires a passcode.
- **Everything external is faked in tests.** Claude and Drive sit behind small
  interfaces, so the whole suite runs without network access or spending money.

## Getting started

You need macOS or Linux, [uv](https://docs.astral.sh/uv/), Node.js, Docker (for
Postgres), and an Anthropic API key or an `ant auth login` session.

```sh
git clone https://github.com/graham-macmaster/bagpipe-music-browser.git
cd bagpipe-music-browser

cd backend
uv sync
docker compose -f ../docker-compose.yml up -d --wait   # the database

# turn a book into tunes (shows a cost estimate and asks first)
uv run bagpipe extract ~/Scans/book.pdf --out work/run1
uv run bagpipe load work/run1

# start the database, the web app and the server
cd ..
./dev.sh
```

Then open <http://localhost:5173>. To reach it from a tablet or phone on your
home network, set a passcode first with `uv run bagpipe passcode`, build the
web app once (`cd frontend && npm ci && npm run build`), run `./dev.sh --lan`,
and open the address it prints (port 8000).

[`backend/README.md`](backend/README.md) is the full manual. It covers
extraction options, connecting Google Drive, adding music from the web app,
re-reading pages, backups and restore, and using it on other devices.

## For developers

`./dev.sh` starts the database, the web app with hot reload, and the backend,
which restarts when Python files change. Open http://localhost:5173. Ctrl-C
stops it all.

```sh
# backend (needs Postgres: docker compose up -d --wait)
cd backend
uv run ruff check && uv run ruff format --check && uv run mypy src eval && uv run pytest -q

# frontend
cd frontend
npm run lint && npm run typecheck && npm test
npm run build && npm run e2e    # Playwright on desktop, iPad and iPhone profiles
```

The backend is strictly typed (mypy `strict`), and tests treat warnings as
errors. The browser tests drive the real app against made-up tunes, on three
device sizes. CI runs all of it.

## A note on copyright

Published bagpipe music is under copyright. This repository contains no music:
scans, extracted tunes and test data are all gitignored, and the app is meant
for your own copies of books you own. Please keep it that way, and do not
upload your library anywhere public.

## Contact

Questions or ideas are welcome. Open an issue at
<https://github.com/graham-macmaster/bagpipe-music-browser/issues>.
