# bagpipe

Splits scans and photos of pipe music into one PDF per tune, with a JSON index.

## Setup

    brew install uv
    cd backend
    uv sync
    ant auth login   # or: export ANTHROPIC_API_KEY=...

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

## Develop

    uv run ruff check && uv run ruff format --check && uv run mypy src eval && uv run pytest -q
