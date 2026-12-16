# Phase 2: Library Database and Search API Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Load extraction output into a database, group the same tune across sources, and search and correct the library over a local HTTP API.

**Architecture:** `bagpipe.library` holds SQLAlchemy models and plain functions (load, link, search, edit) that take a `Session` and a `user_id`. `bagpipe.api` is a thin FastAPI layer over them. `bagpipe load OUT_DIR` imports a Phase 1 output folder; reloading never overwrites what a person changed.

**Tech Stack:** Postgres 17 with `pg_trgm` (Docker Compose), SQLAlchemy 2, Alembic, psycopg 3, FastAPI, uvicorn, httpx (tests).

**Spec:** `docs/superpowers/specs/2026-12-03-bagpipe-music-browser-design.md`

## Global Constraints

- All code under `backend/`; run commands from `backend/`. Python 3.13.
- Branch `gmacmast/phase-2-search-api`, cut from `gmacmast/phase-1-extraction-core`.
- Every library table carries `user_id`; every query filters by it. No function reads another user's rows.
- No sign-in until Phase 3: the API acts as one local user and `bagpipe serve` binds `127.0.0.1` only.
- Number of parts is entered by a person. A person's value is never overwritten by reloading.
- Unreviewed tunes are searchable, marked `reviewed: false`, and can be filtered out.
- The database stores metadata and relative file paths only, never page images or PDFs.
- Database URL: env `BAGPIPE_DATABASE_URL`, default `postgresql+psycopg://bagpipe:bagpipe@127.0.0.1:5433/bagpipe`.
- Tests run against real Postgres in a throwaway database; no SQLite, no mocked database.
- Automated tests never call the live API. Never commit scans or anything derived from them.
- Conventional Commits, subject at most 50 chars, no attribution lines. ASCII only in text (non-ASCII allowed in test data).

## Decisions made here

- Fuzzy title search uses `pg_trgm` over a normalized `search_text` column (accents and punctuation removed in Python). The spec also names `tsvector`; word stemming does not help with tune titles, so it is left out.
- Auto-grouping is conservative: only equal normalized titles with compatible composer and type link automatically. Everything similar becomes a suggestion.
- Deferred: `storage_connections`, Drive ids and job progress (Phase 3); cross-checking printed index pages (no sample index pages yet).

## Review Focus

1. Reloading a folder after editing a tune: edits, parts and manual grouping survive (Task 4).
2. Apostrophe and accent variants (`Màiri's`, curly apostrophe, `Mairis`): found by search and grouped (Tasks 3, 6).
3. Same title by different composers: kept apart, offered as a suggestion (Task 5).
4. Search text containing `%`, `_`, `'` or only spaces: no error, no match-everything surprise (Task 6).
5. A missing, corrupt or half-written output folder: clear error and nothing half-loaded (Task 4).

## File Structure

```text
docker-compose.yml                 # postgres 17 on 127.0.0.1:5433
backend/
  alembic.ini
  migrations/                      # env.py, versions/0001_library.py
  src/bagpipe/library/
    db.py        # engine, session, migrate()
    models.py    # tables
    matching.py  # pure title and composer comparison
    load.py      # output folder -> rows, reload rules
    identity.py  # grouping and suggestions
    search.py    # grouped search and facets
    edit.py      # person's changes
  src/bagpipe/api/
    app.py       # create_app, dependencies, routes
    schemas.py   # response and request models
  tests/library/ , tests/api/
```

---

### Task 1: Record alternate titles and source identity

**Files:** Modify `extraction/types.py`, `extraction/analyze.py`, `extraction/assemble.py`, `extraction/ingest.py`; tests `test_analyze.py`, `test_assemble.py`, `test_ingest.py`

**Interfaces:**

- Produces: `TuneRegion.alt_titles: list[str] = []`, `Tune.alt_titles: list[str] = []`, `Page.source_sha256: str = ""` (hex digest of the source file's bytes). Defaults keep old `index.json` files readable. The wire schema requires `alt_titles`.

- [ ] **Step 1: Write the failing tests**

```python
def test_pages_record_which_file_they_came_from(two_page_pdf, tmp_path):
    pages = ingest([two_page_pdf], tmp_path / "out")
    digest = hashlib.sha256(two_page_pdf.read_bytes()).hexdigest()
    assert [p.source_sha256 for p in pages] == [digest, digest]

def test_alternate_titles_are_kept_once():       # assemble: two segments repeat a subtitle
    assert tune.alt_titles == ["Lament for Roderick MacDonald"]

def test_schema_asks_for_alternate_titles(page_jpeg):
    # "alt_titles" appears in the request schema and in INSTRUCTIONS
```

- [ ] **Step 2:** Run `uv run pytest -q`. Expected: FAIL.
- [ ] **Step 3:** Implement. Instruction text: `alt_titles: other titles printed for the same tune, such as a translation or subtitle in brackets under the title. Not dedications, notes or section headings.`
- [ ] **Step 4:** Run the suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat(extraction): keep alternate titles`

---

### Task 2: Database schema

**Files:** Create `docker-compose.yml`, `backend/alembic.ini`, `backend/migrations/`, `library/db.py`, `library/models.py`, `tests/library/conftest.py`; modify `pyproject.toml`, `.github/workflows/ci.yml`; test `tests/library/test_schema.py`

**Interfaces:**

- `db.database_url() -> str`, `db.make_engine(url: str | None = None) -> Engine`, `db.migrate(url: str) -> None` (Alembic upgrade to head, also creates `pg_trgm`)
- Fixture `session` (a migrated throwaway database, rolled back after each test) and `user_id: int`
- `models`: `User(id, email unique)`; `Import(id, user_id, root_path, cost_usd, created_at)` unique `(user_id, root_path)`; `Book(id, user_id, key, title, editor, volume, is_partial, partial_by_hint)` unique `(user_id, key)`; `Page(id, user_id, import_id, book_id?, source_name, source_sha256, source_page, seq, printed_page_number, kind?, attribution, image_path, error?)` unique `(user_id, source_sha256, source_page)`; `TuneIdentity(id, user_id, title, search_title, composer?, tune_type?)`; `Tune(id, user_id, identity_id, book_id?, title, alt_titles text[], composer?, arranger?, tune_type?, time_signature?, parts?, confidence, flags text[], attribution, printed_page_number?, file_path?, search_text, reviewed bool, edited_fields text[], identity_locked bool)`; `Segment(id, user_id, tune_id, page_id, position, x0, y0, x1, y1)`; `IdentitySuggestion(id, user_id, tune_id, identity_id, score, dismissed)` unique `(tune_id, identity_id)`
- Foreign keys cascade from tune to segments and suggestions. GIN trigram index on `tunes.search_text`.

- [ ] **Step 1:** Add `docker-compose.yml` (image `postgres:17`, port `127.0.0.1:5433:5432`, named volume, healthcheck, user/password/db `bagpipe`). Run `docker compose up -d --wait`. Expected: healthy.
- [ ] **Step 2: Write the failing tests**

```python
def test_migration_matches_models(engine):
    with engine.connect() as c:
        assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []

def test_every_table_is_scoped_by_user():
    assert all("user_id" in t.c for t in Base.metadata.tables.values() if t.name != "users")
```

- [ ] **Step 3:** Run them. Expected: FAIL.
- [ ] **Step 4:** Implement models and migration `0001_library`. CI gets a `postgres:17` service on port 5433 with the same credentials.
- [ ] **Step 5:** Run the suite. Expected: PASS.
- [ ] **Step 6: Commit** `feat(library): add database schema`

---

### Task 3: Title and composer matching

**Files:** Create `library/matching.py`; test `tests/library/test_matching.py`

**Interfaces:**

- `title_key(title: str) -> str`: `extraction.text.normalized`, apostrophes (straight and curly) removed first, leading `the` dropped
- `composers_compatible(a: str | None, b: str | None) -> bool`
- `types_compatible(a: str | None, b: str | None) -> bool` (None matches anything)
- `search_text(title: str, alt_titles: list[str]) -> str`: the title keys joined by a space

Composer rule: None, empty, `Traditional`, `Trad`, `Trad.`, `Unknown` match anything. Otherwise drop rank prefixes (`pipe major`, `p/m`, `pm`, `capt`, `dr`), compare surnames; surnames must be equal, and if both give a first initial those must be equal.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("a,b", [("Màiri's Wedding", "MAIRIS WEDDING"),
    ("Màiri’s Wedding", "Mairi's Wedding"), ("The Foxhunter", "FOXHUNTER")])
def test_same_tune_same_key(a, b): assert title_key(a) == title_key(b)

def test_a_title_that_is_only_the_is_kept(): assert title_key("The") == "the"

@pytest.mark.parametrize("a,b,same", [
    ("G.S. McLennan", "Pipe Major George S. McLennan", True),
    ("Traditional", "Ann Gray", True), (None, "Ann Gray", True),
    ("M. MacFarlane", "MacFarlane", True), ("N. MacLean", "M. MacLean", False),
    ("Ann Gray", "Michael Grey", False)])
def test_composers(a, b, same): assert composers_compatible(a, b) is same
```

- [ ] **Step 2:** Run. Expected: FAIL. - [ ] **Step 3:** Implement. - [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(library): compare titles and composers`

---

### Task 4: Load an output folder

**Files:** Create `library/load.py`; modify `cli.py`, `extraction/books.py` (make `is_partial(printed_numbers: list[str | None]) -> bool` public), `extraction/pipeline.py`/`split.py` only if a path needed is missing; test `tests/library/test_load.py`

**Interfaces:**

- `class LoadError(Exception)`
- `@dataclass class LoadReport: added: int; updated: int; kept: int; removed: int`
- `load_output(session: Session, user_id: int, out_dir: Path) -> LoadReport` (caller commits)
- CLI `bagpipe load OUT_DIR`: migrates, loads in one transaction, prints the report; exit 2 with one line on `LoadError` or an unreachable database
- Consumes `matching.search_text`; Task 5 adds `identity.link_tune(session, tune)` which `load_output` calls for each unlocked tune. Until then each new tune gets its own identity.

Rules:

- Pages are matched by `(source_sha256, source_page)`. An index without `source_sha256` is a `LoadError` telling the user to rerun `extract`.
- `Import.root_path` is the resolved folder; paths stored relative to it.
- A reloaded tune matches an existing one when both start on the same page and (box IoU >= 0.5 or equal `title_key`).
- On match, overwrite only fields not in `edited_fields`; a `reviewed` tune keeps every metadata field. File path and segments always update. `parts` is never taken from the index.
- An existing tune on a reloaded page with no match: delete it, unless it is reviewed or edited, in which case keep it with flag `missing_from_reload`. Tunes on pages whose reading failed this time are left alone.
- Books are matched per user by `Book.key`; `is_partial` is recomputed from all the book's pages (or stays true if `partial_by_hint`).

- [ ] **Step 1: Write the failing tests** (helper `make_output(tmp_path, tunes, ...)` writes a real `index.json` using `write_outputs`)

```python
def test_load_creates_books_pages_and_tunes(): ...       # report.added == 2; paths relative
def test_loading_twice_changes_nothing(): ...            # counts and ids identical
def test_reload_keeps_what_a_person_changed():
    tune.title, tune.parts, tune.edited_fields = "Corrected", 6, ["title", "parts"]
    load_output(session, user_id, reread_folder)         # same page, new composer
    assert (tune.title, tune.parts, tune.composer) == ("Corrected", 6, "New Reading")
def test_reviewed_tune_that_vanishes_is_kept_and_flagged(): ...
def test_failed_page_keeps_its_earlier_tunes(): ...
def test_more_pages_of_a_book_join_it_and_update_partial(): ...
def test_two_users_do_not_share_rows(): ...
@pytest.mark.parametrize("damage", ["no_index", "bad_json", "missing_pdf", "no_sha"])
def test_damaged_folder_loads_nothing(damage): ...       # LoadError; zero rows
```

- [ ] **Step 2:** Run. Expected: FAIL. - [ ] **Step 3:** Implement, validating the whole folder before writing any row. - [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(library): load extraction output`

---

### Task 5: Group the same tune across sources

**Files:** Create `library/identity.py`; modify `library/load.py`; test `tests/library/test_identity.py`

**Interfaces:**

- `link_tune(session: Session, tune: Tune) -> None`
- `set_identity(session: Session, user_id: int, tune_id: int, identity_id: int | None) -> Tune` (None = split into a new identity; sets `identity_locked`; deletes identities left empty)
- `dismiss_suggestion(session: Session, user_id: int, suggestion_id: int) -> None`

Rules: link to an identity with equal `title_key`, compatible composer and type. Equal key but incompatible, or trigram `similarity >= 0.6`: own identity plus a suggestion (never repeat a dismissed one). Titles starting `Untitled (page` are never grouped or suggested. An identity takes the first non-empty composer and type of its tunes.

- [ ] **Step 1: Write the failing tests**

```python
def test_same_tune_in_two_books_is_one_identity(): ...
def test_same_title_other_composer_is_only_suggested():
    assert first.identity_id != second.identity_id
    assert [s.identity_id for s in suggestions(second)] == [first.identity_id]
def test_near_spelling_is_suggested(): ...      # "Pitnacree Ferryman" / "Pitnacree Ferrymen"
def test_untitled_tunes_are_never_grouped(): ...
def test_split_survives_reload(): ...
def test_dismissed_suggestion_stays_dismissed(): ...
def test_cannot_join_another_users_identity(): ...   # LookupError
```

- [ ] **Step 2-4:** Fail, implement, pass.
- [ ] **Step 5: Commit** `feat(library): group tunes across sources`

---

### Task 6: Search and editing

**Files:** Create `library/search.py`, `library/edit.py`; tests `tests/library/test_search.py`, `test_edit.py`

**Interfaces:**

- `@dataclass class Query: q: str = ""; composer: str | None; tune_type: str | None; time_signature: str | None; parts: int | None; book_id: int | None; source: str | None  # "book" | "loose" | "unknown"; reviewed: bool | None; limit: int = 50; offset: int = 0` (all optional default None)
- `@dataclass class Group: identity: TuneIdentity; settings: list[Tune]; setting_count: int`
- `search(session, user_id, query: Query) -> tuple[int, list[Group]]`
- `facets(session, user_id) -> dict[str, list]` with `composers`, `tune_types`, `time_signatures`, `parts`
- `update_tune(session, user_id, tune_id: int, changes: dict[str, object]) -> Tune`: allowed keys `title, alt_titles, composer, arranger, tune_type, time_signature, parts, reviewed`; every key except `reviewed` is added to `edited_fields`; updates `search_text`; a title, composer or type change relinks unless `identity_locked`.

Search rules: filters apply to settings; a group appears if any setting passes all filters and lists only those, while `setting_count` counts all. `q` is run through `title_key`; a setting matches if `search_text` contains it (LIKE with wildcards escaped) or `word_similarity >= 0.45`. A `q` that normalizes to empty while the raw text is not blank matches nothing; blank `q` matches all. Order: best similarity, then title. `composer` is a case-insensitive substring, wildcards escaped.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("q", ["mairi", "Màiri’s weding", "Lament for Roderick"])
def test_fuzzy_and_alternate_titles(q): ...       # finds the expected identity
def test_one_result_per_identity_with_count(): ...
@pytest.mark.parametrize("q,total", [("%", 0), ("_", 0), ("'", 0), ("   ", 3), ("100%", 0)])
def test_awkward_search_text(q, total): ...
def test_filters_combine_on_a_single_setting(): ...   # type of one setting + time of another: no hit
def test_paging_counts_groups_not_settings(): ...
def test_edit_marks_fields_and_updates_search(): ...
@pytest.mark.parametrize("changes", [{"parts": 0}, {"parts": 99}, {"title": "  "},
    {"tune_type": "polonaise"}, {"identity_id": 1}])
def test_bad_edits_are_refused(changes): ...          # ValueError; row unchanged
```

`parts` must be 1 to 40 or None.

- [ ] **Step 2-4:** Fail, implement, pass.
- [ ] **Step 5: Commit** `feat(library): search and correct tunes`

---

### Task 7: HTTP API

**Files:** Create `api/app.py`, `api/schemas.py`; modify `cli.py`; test `tests/api/test_api.py`

**Interfaces:** `create_app(engine: Engine) -> FastAPI`; CLI `bagpipe serve [--port 8000]`.

| Method and path | Does |
| --- | --- |
| `GET /api/search` | `Query` fields as query parameters; `{total, results: [{identity_id, title, composer, tune_type, setting_count, settings: [Setting]}]}` |
| `GET /api/facets`, `GET /api/books` | filter values; books with `is_partial` and printed page numbers held |
| `GET /api/tunes/{id}` | `Setting` plus segments `[{page_id, box}]` and suggestions |
| `PATCH /api/tunes/{id}` | `update_tune`; only fields present in the body |
| `PUT /api/tunes/{id}/identity` | `{identity_id: int \| null}` |
| `DELETE /api/suggestions/{id}` | dismiss |
| `GET /api/tunes/{id}/pdf`, `GET /api/pages/{id}/image` | files, `Cache-Control: private` |

`Setting`: `id, title, alt_titles, composer, arranger, tune_type, time_signature, parts, reviewed, flags, source` where `source` is `Book, p. N`, `Book, p. N (partial copy)`, `Loose sheet` or `Unknown source - <file name>`.

Errors: 404 unknown or other user's id, or file gone; 422 bad values (including `limit` outside 1..200). Files are served only if they resolve inside the import's `root_path`. Requests whose `Host` is not `localhost`/`127.0.0.1` are refused (`TrustedHostMiddleware`), so web pages cannot reach the API by DNS rebinding. No CORS headers.

- [ ] **Step 1: Write the failing tests** with `TestClient`: one per table row, plus `test_path_outside_the_folder_is_not_served` (set `file_path = "../secret.pdf"`, expect 404), `test_other_users_tune_is_404`, `test_foreign_host_header_is_refused`.
- [ ] **Step 2-4:** Fail, implement, pass.
- [ ] **Step 5: Commit** `feat(api): serve search, edits and files`

---

### Task 8: End to end on real output

**Files:** Modify `backend/README.md`

- [ ] **Step 1:** README: `docker compose up -d`, `bagpipe load`, `bagpipe serve`, example searches, the API has no sign-in and is local only.
- [ ] **Step 2:** Run `bagpipe extract ../test_data --out work/library` (costs about $0.30; ask Graham first), then `bagpipe load work/library` twice. Expected: second run adds 0.
- [ ] **Step 3:** With the server running, search by title fragment, misspelling, composer, type and time signature; PATCH parts on one tune, reload, confirm it survives; open a PDF and a page image. Fix anything wrong with a regression test.
- [ ] **Step 4:** Run ruff, mypy (`src eval`), pytest. Expected: all pass.
- [ ] **Step 5: Commit** `docs: describe the library and search API`
