# bagpipe

Splits scans and photos of pipe music into one PDF per tune, then lets you search
them across books.

## Setup

    brew install uv
    cd backend
    uv sync
    ant auth login   # or: export ANTHROPIC_API_KEY=...
    docker compose -f ../docker-compose.yml up -d --wait   # the library database

## Use

    uv run bagpipe extract ~/Scans/book.pdf ~/Photos/pages/ --out work/run1

| Option | Meaning |
|---|---|
| `--hint auto\|book\|pages\|loose` | What the sources are (default `auto`) |
| `--book-title T` | Put every page in this book |
| `--budget 10` | Stop before spending more than this many USD |
| `--yes` | Skip the cost confirmation |

Sources may be PDF, JPEG, PNG or HEIC files, or folders of them. Page images are
sent to the Claude API to be read.

Output goes to `Books/<title>/tunes/`, `Loose Sheets/tunes/` or `Unknown/tunes/`,
and `index.json` is the record of what was found. Results are cached in
`<out>/.work`, so rerunning the same command only reads pages not yet read. A rerun
replaces the tune PDFs that the previous run listed in `index.json`; other files in
the folder are left alone.

Exit codes: 0 success, 1 declined, 2 could not run or budget reached, 3 some pages
failed.

The output contains copyrighted music. Keep it on your machine; never commit it.

## Library

    uv run bagpipe load work/run1     # add (or update) an extract output folder
    uv run bagpipe serve              # API on http://127.0.0.1:8000

Try it in a browser at `http://127.0.0.1:8000/docs`, or:

    curl 'http://127.0.0.1:8000/api/search?q=foxhunter'
    curl 'http://127.0.0.1:8000/api/search?tune_type=reel&time_signature=2/2'
    curl -X PATCH http://127.0.0.1:8000/api/tunes/1 \
         -H 'content-type: application/json' -d '{"parts": 4}'

Search accepts `q`, `composer`, `tune_type`, `time_signature`, `parts`, `book_id`,
`source` (`book`, `loose`, `unknown`), `reviewed`, `limit` and `offset`. The same
tune from several sources is one result. `/api/facets` and `/api/books` list what
can be filtered on; `/api/tunes/{id}/pdf` returns the sheet music.

- The library holds metadata only and reads files from the output folder, so keep
  the folder where it was when you loaded it. If you move it, load it again.
- Loading again never overwrites what you changed. A tune you edited or reviewed
  that is no longer found is kept and flagged `missing_from_reload`.
- If a folder no longer holds files it was loaded with, `load` stops; `--replace`
  removes their tunes. Folders made by earlier versions must be extracted again.
- There is no sign-in yet, so the API only listens on this machine.
- `BAGPIPE_DATABASE_URL` selects another database.

## Develop

Tests need the database running; each run creates and drops its own.


    uv run ruff check && uv run ruff format --check && uv run mypy src eval && uv run pytest -q
