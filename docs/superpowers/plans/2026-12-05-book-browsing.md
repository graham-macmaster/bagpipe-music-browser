# Book Browsing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Leaf through a book's printed pages, open tunes from them, rename books.

**Architecture:** A book is derived, not stored: the pages of one source PDF with 10 or more pages, identified by the file's SHA-256. Only a name the user types is stored. The old `books` rows stay untouched underneath, because they decide the Drive folder layout; they are no longer shown.

**Tech Stack:** As now: FastAPI, SQLAlchemy 2, Alembic, Postgres 17; React 19, TanStack Router and Query, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-05-book-browsing-design.md`

## Global Constraints

- A book is a PDF (`source_name` ends `.pdf`, any case) with `BOOK_PAGES = 10` pages or more.
- Page number is `Page.source_page`; every page of the file is shown, in that order.
- Nothing calls Claude, costs money, or writes to Drive. `books` rows, `storage/layout.py` and Drive folders do not change.
- A typed name survives re-read, backup and restore. Old backups still restore.
- New routes are listed in `tests/api/test_auth.py` ROUTES; renaming is allowed to any signed-in device.
- The user's server may be running from this folder: `npm run build` and `npm run e2e` replace the screens it serves. Tell them to restart with `./run.sh` when done.
- Never commit `test_data/`, `backend/work/`, screenshots of real music, or `.claude/`. Screenshots of fixtures go to the scratchpad.
- Work on `main`; Conventional Commits; push only when asked.

## Review Focus

- Renaming to blank or spaces: the suggested name returns, never an empty entry.
- A tune running from one page to the next: tappable on both; "open in book" goes to its first page.
- Swiping that starts on a tune turns the page and does not open the tune.
- An address with a page past the end, or a book that no longer exists: nearest page, or a plain "no such book" with a way back.
- One page image fails (Drive sign-in lapsed): says why; turning pages still works.

---

### Task 1: Books derived from files, and their names

**Files:**

- Create: `backend/src/bagpipe/library/shelf.py`, `backend/src/bagpipe/library/migrations/versions/0009_book_names.py`
- Modify: `library/models.py`, `library/backup.py`
- Test: `backend/tests/library/test_shelf.py`; update `test_backup.py`, `test_schema.py`

**Interfaces (produces):**

```python
BOOK_PAGES = 10
@dataclass(frozen=True)
class ShelfBook: id: str  # source sha256
                 name: str; pages: int; tunes: int
def shelf(session: Session, user_id: int) -> dict[str, ShelfBook]  # ordered by name, case ignored, then id
def rename(session: Session, user_id: int, book_id: str, name: str) -> None  # LookupError; blank removes
def pages_of(session: Session, user_id: int, book_id: str) -> list[Page]  # by source_page; LookupError
```

`models.BookName(user_id, source_sha256, name)`, table `book_names`, unique on the first two. A tune counts for a book when it has any segment on its pages. The suggested name is the most frequent `books.title` among the file's pages (tie: lowest `books.id`), else the file name without `.pdf`.

- [ ] **Step 1: Failing tests** in `test_shelf.py`, with a helper that adds an import, `n` pages of one sha and optional book rows: `test_a_pdf_of_ten_pages_is_a_book` (9 pages: absent; 10: present with `pages == 10`); `test_pictures_are_not_books`; `test_pages_come_in_file_order_including_unbooked_and_failed`; `test_name_is_the_commonest_title_else_the_file_name`; `test_a_typed_name_wins_and_blank_restores_the_suggestion` (`"  "` restores); `test_renaming_an_unknown_book_fails`; `test_another_users_pages_are_not_seen`.
- [ ] **Step 2:** `uv run pytest -q tests/library/test_shelf.py` - FAIL, no module `shelf`.
- [ ] **Step 3: Implement** model, migration (`revision = "0009"`, `down_revision = "0008"`) and `shelf.py` with grouped queries, not one per book.
- [ ] **Step 4:** Add `("book_names", BookName, {})` to backup `_TABLES` and `_LATER`; add to `test_backup.py` a round trip of a typed name and a restore of data without `book_names`; update the key list and table count.
- [ ] **Step 5:** `uv run pytest -q` - PASS. Commit `feat(library): treat each long PDF as a book`.

### Task 2: The API and every place a book is shown or chosen

**Files:**

- Modify: `api/app.py`, `api/schemas.py`, `library/search.py`, `jobs/reread.py`, `api/adds.py`
- Modify: `frontend/src/api/types.ts`, `search/params.ts`, `search/Filters.tsx`, `review/ChooseAgain.tsx`, `format.ts` (drop `bookName`), `test/tunes.ts`
- Test: `tests/api/test_api.py`, `test_auth.py`, `test_adds.py`, `tests/library/test_search.py`, `tests/jobs/test_reread.py`; frontend tests that stub books

**Interfaces (consumes Task 1; produces):**

```text
GET /api/books               [{id, name, pages, tunes}]
GET /api/books/{id}          {id, name, pages: [{page_id, number, printed: str|null,
                              tunes: [{id, title, box: [x0,y0,x1,y1]}]}]}
PUT /api/books/{id}/name     body {name: Text}; returns the same as GET; calls auto.changed()
```

- `{id}` matches `^[0-9a-f]{64}$`; unknown is 404.
- `Setting` gains `book: {id: str, page: int} | None`, from the tune's first segment (by `position`).
- `source`: `"<name>, p. <number>"`, plus `(printed <printed>)` when printed differs; otherwise `"Loose sheet"`.
- Search: `book_id: str | None` (same pattern) matches tunes with a segment in that file; `source` is `"book" | "loose"`, decided by the shelf, not `Tune.attribution`.
- Re-read selection: `book_id: str | None`.
- TS: `AppSearch.book?: string | "loose"`; `parseSearch` accepts only 64 hex characters or `"loose"`.

- [ ] **Step 1: Failing backend tests**, one per bullet above: list and detail shapes; a two-page tune appears on both pages; rename then blank; 404 for unknown and malformed ids; the label with and without a differing printed number; a short file's tune is `"Loose sheet"` with `book: null` and matches `source=loose`; the book filter finds a tune on a page with no `books` row; re-read by book selects every page of the file. Add the three routes to ROUTES.
- [ ] **Step 2:** Run them - FAIL.
- [ ] **Step 3: Implement.** `Setting.of(tune, shelf)`; compute `shelf()` once per request.
- [ ] **Step 4:** Change the frontend consumers: filter options are `[id, name]`; ChooseAgain's values are `book:<id>`. Update their tests first and watch them fail.
- [ ] **Step 5:** Both suites, lint, types - PASS. Commit `feat: show and choose books by file`.

### Task 3: Books list and page reader

**Files:**

- Create: `frontend/src/books/{BookList.tsx,BookReader.tsx,useBooks.ts,Books.test.tsx}`
- Modify: `search/params.ts`, `search/SearchScreen.tsx`, `styles.css`

**Interfaces (produces):**

- `AppSearch.view` gains `"books"`; new `open?: string` (book id) and `page?: number` (1-based). `onlyFilters` removes both.
- `<BookList back choose(id)>`; `<BookReader id page turn(n) openTune(tuneId) back>`.
- A "Books" button in the search bar beside Filters, so that it needs no scrolling.

- [ ] **Step 1: Failing tests:** the list shows name, "N pages", "N tunes"; opening shows page 1 and `"page 1 of 12"`; next, previous, ArrowRight and ArrowLeft turn and stop at the ends; the "Page" number field jumps and clamps; "Random page" goes to a page with tunes other than the current one, and is disabled if there is none; a tune region is a button named by the title and opens it; a drag over 50px starting on that button turns the page and opens nothing; `page=99` shows the last page; an unknown book says "There is no such book." with "Back to books"; an image error shows the server's `detail` and next still works.
- [ ] **Step 2:** `npx vitest run src/books` - FAIL.
- [ ] **Step 3: Implement.** The page is one whole image fitted to the pane, regions placed by percentage as `.outline` is in `SheetView`. Swipe thresholds as in `Stand.tsx` (move them to a shared module rather than copy). Page turns replace the history entry; opening a book or a tune pushes one. `<link rel="preload">` for the pages either side. On image error, fetch the URL to read `detail`.
- [ ] **Step 4:** Tests, lint, types, build - PASS. Commit `feat(web): browse books page by page`.

### Task 4: Rename, open in book, and the way back

**Files:**

- Modify: `books/BookReader.tsx`, `tune/TunePane.tsx`, `search/SearchScreen.tsx`
- Test: `books/Books.test.tsx`, `tune/TunePane.test.tsx`

- [ ] **Step 1: Failing tests:** "Rename" shows a field holding the name; Save sends the PUT and refreshes list, filter and labels (invalidate `books`, `search`, `tune`); Cancel and Escape send nothing; a tune with `book` offers "Open in book", going to `view=books&open=<id>&page=<n>`; a loose tune does not; a tune opened from a page shows "Back to the book" and returns to that page.
- [ ] **Step 2:** Run - FAIL. **Step 3:** Implement. **Step 4:** Suites - PASS. Commit `feat(web): rename books and open tunes in them`.

### Task 5: Real browsers, looks and docs

**Files:**

- Modify: `backend/tests/ui_server.py`, `frontend/e2e/browse.spec.ts` (and any spec naming the old labels), `backend/README.md`
- Create: `frontend/e2e/books.spec.ts`

- [ ] **Step 1:** Give the fixture library a 12-page `Example Collection.pdf` with tunes on pages 3, 4 and 7, one running over two pages.
- [ ] **Step 2:** `books.spec.ts` on desktop, tablet and phone: Books, open, whole page visible without scrolling, turn, tap a tune, back to the same page, reload keeps it, no sideways scroll.
- [ ] **Step 3:** Look at list, reader, rename and tune view at 1280, 820 and 390 wide, light and dark. Fix what is off.
- [ ] **Step 4:** README: Books, what counts as a book, renaming.
- [ ] **Step 5:** All checks. On the real library, read-only: `GET /api/books` after the user restarts should list 49; compare each book's `pages` with its highest page number.
- [ ] **Step 6:** Commit `test(web): browse books in real browsers`.
