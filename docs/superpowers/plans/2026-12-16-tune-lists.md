# Tune Lists Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Named, ordered lists of tunes (a tune can be in several), a Lists screen like Books, and a Favorites star.

**Architecture:** Two new tables (`lists`, `list_tunes`) holding a dense `position` per list, managed by one library module and a small FastAPI router in the style of `api/flags.py`. The frontend adds `view=lists` (with `list=<id>` for one list) to the existing address-driven screen, and two controls in the tune pane. Favorites is an ordinary list named "Favorites", found by name server-side.

**Tech Stack:** As now: FastAPI, SQLAlchemy 2, Alembic, Postgres 17; React 19, TanStack Router and Query, Vitest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-16-tune-lists-design.md`

## Global Constraints

- Every list is ordered; no ordered/unordered flag, no second kind of list.
- A tune appears at most once in a list; a tune may be in any number of lists.
- List name: trimmed, 1 to 100 characters, no NUL, unique per user (compare exactly, after trimming).
- New tune goes at the end of a list. `position` is dense, from 0, with no gaps after any change.
- Deleting a tune or a list leaves no stray `list_tunes` rows (foreign keys cascade).
- Every table has `user_id` (`tests/library/test_schema.py` enforces it); every row is checked against the signed-in user.
- Lists survive backup and restore; old backups without lists still restore.
- New routes are listed in `backend/tests/api/test_auth.py` ROUTES.
- Mutations call `changed()` (auto-backup) like the other routers.
- Text uses plain ASCII: `...` not an ellipsis, `"` not curly quotes, `-` not em dashes.
- Not in scope: sharing, export, printing a list as one PDF, shuffle, repeats of a tune in one list.
- Work on `main`; Conventional Commits; push only when asked. Never commit `.claude/`, `test_data/`, or screenshots of real music.
- `npm run build` and `npm run e2e` replace the screens the user's server may be serving; tell them to restart with `./run.sh` when done.

## Review Focus

- Moving a tune to the first, the last, or its own position, or past the end: positions stay dense and in the right order (clamp, never error).
- Two lists with the same name differing only by outer spaces ("Reels " vs "Reels"): refused as a duplicate, not stored with trailing spaces.
- Adding a tune already in the list: a no-op that keeps its place, not an error or a duplicate.
- Another user's list or tune id: 404, and nothing changes.
- Deleting a list while it is open (`list=<id>` in the address), or opening an address for one that no longer exists: a clear "no such list" with a way back, not a blank screen.
- Starring when "Favorites" was renamed or deleted: makes a new "Favorites" rather than failing or adding to the renamed one.

---

### Task 1: Tables, migration, and backup

**Files:**

- Modify: `backend/src/bagpipe/library/models.py` (add after `Flag`)
- Create: `backend/src/bagpipe/library/migrations/versions/0011_lists.py`
- Modify: `backend/src/bagpipe/library/backup.py:12-47`
- Modify: `backend/tests/library/test_schema.py:22` (table count 18 to 20)
- Modify: `backend/tests/library/test_backup.py` (export key list near line 118; new test)

**Interfaces:**

- Produces: `TuneList(id, user_id, name, created_at)` on table `lists`, unique `(user_id, name)`; `ListTune(id, user_id, list_id, tune_id, position)` on table `list_tunes`, unique `(list_id, tune_id)`, `list_id` and `tune_id` foreign keys `ondelete="CASCADE"`, indexed on `list_id`. `ListTune` has its own `id` primary key because `backup.export` orders by `id`.

- [ ] **Step 1: Write the failing tests.** In `test_schema.py` change the count to 20. In `test_backup.py` add `"list_tunes"` and `"lists"` to the sorted export keys in `test_export_has_no_secrets`, and add `test_lists_are_backed_up_and_old_backups_restore`, modeled on `test_flags_are_backed_up_and_old_backups_restore`: a list "Set" holding two tunes in a chosen order restores with the same name and order (tune ids remapped, check by title); the same data with `lists` and `list_tunes` removed restores with no lists.
- [ ] **Step 2: Run** `cd backend && uv run pytest tests/library/test_schema.py tests/library/test_backup.py -q`. Expected: FAIL (count is 18; no `lists` key).
- [ ] **Step 3: Add the two models** to `models.py` using the `_user()` helper and the style of `Flag`. Write migration `0011` (`down_revision = "0010"`) creating both tables, the unique constraints and indexes, so that `test_migration_matches_models` passes.
- [ ] **Step 4: Register in backup.** Add `("lists", TuneList, {})` and `("list_tunes", ListTune, {"list_id": "lists", "tune_id": "tunes"})` after `book_names` in `_TABLES`, and both names to `_LATER`.
- [ ] **Step 5: Run** `cd backend && uv run pytest tests/library -q`. Expected: PASS.
- [ ] **Step 6: Commit** `feat(library): store tune lists`.

### Task 2: List operations

**Files:**

- Create: `backend/src/bagpipe/library/lists.py`
- Test: `backend/tests/library/test_lists.py` (use the fixtures `test_backup.py` and `test_edit.py` use for a library with tunes)

**Interfaces:**

- Consumes: `TuneList`, `ListTune` (Task 1); `own_tune(session, user_id, tune_id) -> Tune` from `bagpipe.library.identity`.
- Produces, all in `bagpipe.library.lists`, none committing (callers commit); a missing or foreign list or tune raises `LookupError`; a bad or duplicate name raises `ValueError`:
  - `@dataclass(frozen=True) class ListOut: id: int; name: str; tunes: int`
  - `@dataclass(frozen=True) class ListedTune: id: int; title: str; composer: str | None; tune_type: str | None`
  - `@dataclass(frozen=True) class ListDetail: id: int; name: str; tunes: list[ListedTune]`
  - `@dataclass(frozen=True) class Membership: id: int; name: str; member: bool`
  - `FAVORITES = "Favorites"`
  - `all_lists(session, user_id) -> list[ListOut]` (by name, case-insensitive, then id)
  - `create(session, user_id, name: str) -> ListOut`
  - `rename(session, user_id, list_id: int, name: str) -> None` (renaming to its own current name is fine)
  - `delete(session, user_id, list_id: int) -> None`
  - `detail(session, user_id, list_id: int) -> ListDetail` (tunes in position order)
  - `put_tune(session, user_id, list_id: int, tune_id: int, position: int | None) -> None`: absent and `None` appends; absent with a position inserts there; present and `None` does nothing; present with a position moves it. Positions clamp to `0..len` and the rest stay dense.
  - `remove_tune(session, user_id, list_id: int, tune_id: int) -> None` (not being in the list is fine; closes the gap)
  - `memberships(session, user_id, tune_id: int) -> list[Membership]` (every list, same order as `all_lists`)
  - `set_favorite(session, user_id, tune_id: int, on: bool) -> None`: `on` finds the list named `FAVORITES`, creating it if missing, and appends; off removes from it if it exists.

- [ ] **Step 1: Write the failing tests** in `test_lists.py`, each with the assertions named:
  - `test_a_tune_can_be_in_several_lists`: two lists, one tune in both; `memberships` is `member=True` for both.
  - `test_new_tunes_go_at_the_end_and_move_keeps_positions_dense`: add A, B, C; move C to 0 gives `[C, A, B]`; move C to 99 gives `[A, B, C]`; move to its own place changes nothing; after each, `ListTune.position` values are exactly `0..n-1`.
  - `test_adding_a_tune_twice_keeps_its_place`: add A, B, add A again with `None`: order `[A, B]`, one row for A.
  - `test_remove_closes_the_gap_and_missing_is_fine`.
  - `test_names_are_trimmed_unique_and_limited`: `"  Reels "` stored as `"Reels"`; `"Reels"` again raises `ValueError`; `""`, `"   "`, `"x"*101`, `"a\x00"` raise `ValueError`; renaming to its own name works; renaming to another list's name raises.
  - `test_other_users_lists_and_tunes_are_not_found`: a second `User` with their own list; every function raises `LookupError` for the foreign list id, and `put_tune` raises it for a foreign tune, with no rows changed.
  - `test_deleting_a_tune_or_a_list_leaves_no_rows`: delete the `Tune` (the list stays, one shorter, positions dense is not required for the stored rows but `detail` must list the rest in order); delete the list and `ListTune` is empty.
  - `test_favorites_is_made_on_first_use_and_again_after_it_is_renamed`: `set_favorite(on=True)` creates "Favorites"; rename it to "Best"; `set_favorite(on=True)` for another tune creates a new "Favorites", and "Best" is untouched; `on=False` with no "Favorites" does nothing.
- [ ] **Step 2: Run** `cd backend && uv run pytest tests/library/test_lists.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement the module** as specified above. Keep positions dense by rewriting positions for the affected list after each insert, move, or removal (lists are short; one helper that renumbers a list from its ordered rows is enough). Lock nothing special: one user, one request at a time per library is already how the app runs.
- [ ] **Step 4: Run** the same command. Expected: PASS. Then `uv run ruff check && uv run ruff format --check && uv run mypy src eval`. Expected: clean.
- [ ] **Step 5: Commit** `feat(library): add list operations`.

### Task 3: The API

**Files:**

- Create: `backend/src/bagpipe/api/lists.py`
- Modify: `backend/src/bagpipe/api/app.py` (import near line 25; call next to `add_flags` at line 163)
- Modify: `backend/tests/api/test_auth.py` (ROUTES)
- Test: `backend/tests/api/test_lists.py` (use the `api` fixture, as `test_flags.py` does)

**Interfaces:**

- Consumes: everything in `bagpipe.library.lists` (Task 2).
- Produces: `add_lists(app: FastAPI, engine: Engine, user_id: int, *, changed: Callable[[], None]) -> None`, with routes (ids use the `ge=1, le=schemas.MAX_ID` path type from `api/flags.py`; bodies extend `schemas.Request`):
  - `GET /api/lists` -> `list[ListOut]`
  - `POST /api/lists` body `{"name": str}` -> `ListOut`
  - `GET /api/lists/{list_id}` -> `ListDetail`
  - `PUT /api/lists/{list_id}/name` body `{"name": str}` -> `ListDetail`
  - `DELETE /api/lists/{list_id}` -> 204
  - `PUT /api/lists/{list_id}/tunes/{tune_id}` body `{"position": int | null}` (`ge=0`, `le=MAX_ID`; body may be omitted fields-wise as `{}`) -> `ListDetail`
  - `DELETE /api/lists/{list_id}/tunes/{tune_id}` -> `ListDetail`
  - `GET /api/tunes/{tune_id}/lists` -> `list[Membership]`
  - `PUT /api/tunes/{tune_id}/favorite` and `DELETE /api/tunes/{tune_id}/favorite` -> `list[Membership]`
  - Bad names are 422 and unknown ids 404 via the existing `ValueError`/`LookupError` handlers.

- [ ] **Step 1: Write the failing tests** in `tests/api/test_lists.py`:
  - `test_build_reorder_and_read_a_list`: POST "Medley", PUT two tunes, PUT the second with `{"position": 0}`, GET shows the new order with title/composer/tune_type; `GET /api/lists` shows `tunes == 2`.
  - `test_a_tune_knows_its_lists`: `GET /api/tunes/{id}/lists` shows `member` true only for lists holding it.
  - `test_favorite_star_toggles`: PUT favorite creates "Favorites" (member true in the answer), DELETE clears it (member false, list remains).
  - `test_rename_and_delete`: rename, then DELETE gives 204 and a later GET is 404.
  - `test_list_limits_and_unknown_ids`: names `""`, `" "`, `"x"*101`, `"a\x00"`, `{}` and a duplicate name are 422; extra body fields are 422; `GET /api/lists/999` and `PUT /api/lists/999/tunes/{tune}` are 404; `PUT` with an unknown tune id is 404; position `-1` is 422.
  - `test_list_goes_with_its_tune`: deleting the `Tune` row leaves the list with no rows for it (as `test_flag_goes_with_its_tune`).
  - In `test_auth.py` add one `ROUTES` entry per route above, with the right methods (the coverage test fails until they are added).
- [ ] **Step 2: Run** `cd backend && uv run pytest tests/api/test_lists.py tests/api/test_auth.py -q`. Expected: FAIL (404 on the new routes; uncovered routes).
- [ ] **Step 3: Implement `add_lists`**, one `Session(engine)` per request, commit then `changed()` on every mutation, as `add_flags` does. Register it in `app.py` beside `add_flags`.
- [ ] **Step 4: Run** the full backend check from CI: `cd backend && uv run ruff check && uv run ruff format --check && uv run mypy src eval && uv run pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat(api): add tune lists`.

### Task 4: The Lists screen

**Files:**

- Modify: `frontend/src/api/types.ts`; `frontend/src/search/params.ts` (+ `params.test.ts`); `frontend/src/search/SearchScreen.tsx`
- Create: `frontend/src/lists/useLists.ts`, `frontend/src/lists/ListsScreen.tsx`
- Test: `frontend/src/lists/Lists.test.tsx`

**Interfaces:**

- Produces in `types.ts`: `ListOut { id: number; name: string; tunes: number }`, `ListedTune { id: number; title: string; composer: string | null; tune_type: string | null }`, `ListDetail { id: number; name: string; tunes: ListedTune[] }`, `Membership { id: number; name: string; member: boolean }`.
- Produces in `useLists.ts`: `useLists()` (query key `["lists"]`, `GET /api/lists`), `useList(id: number)` (key `["list", id]`; do not retry a 404, as `useBook` does), `useMemberships(tuneId: number)` (key `["memberships", tuneId]`), and `refreshLists(queries: QueryClient)` invalidating `lists`, `list` and `memberships`.
- Produces: `AppSearch.view` gains `"lists"`; `AppSearch.list?: number`, parsed with `whole(raw.list, MAX_ID)`. `ListsScreen({ back, choose })` where `choose: (id: number) => void`.

- [ ] **Step 1: Write the failing tests.** `params.test.ts`: `parseSearch({view: "lists", list: 3})` keeps both; `list: "x"` and `list: 0` are dropped. `Lists.test.tsx` (use `stubLibrary`, `showApp`, `json` as `Books.test.tsx` does): at `/?view=lists`, the stubbed lists show as buttons with "N tunes" ("1 tune" singular); an empty answer shows "There are no lists yet"; typing a name in "New list" and submitting POSTs `{name}` and the new list appears after the refetch; a 422 answer shows its detail in an `alert`; the "Lists" button in the header opens the screen, and "Back to results" returns.
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/lists src/search/params.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement.** Types, params and hooks as above. `ListsScreen` follows `BookList`: `div.add`, back button, `h1` "Lists", `ul.shelf` of buttons, plus a one-field "New list" form (input labelled "New list", button "Create"). In `SearchScreen.tsx` add a "Lists" button beside "Books" (same `update({ view: "lists", tune: undefined, ...NO_BOOK })`), add `list: undefined` to `NO_BOOK` and render `ListsScreen` when `search.view === "lists"` and no `search.list` (choosing sets `{ list: id }` with `replace: false`).
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** `feat(web): add the lists screen`.

### Task 5: One list: read, reorder, rename, delete

**Files:**

- Create: `frontend/src/lists/ListScreen.tsx`
- Modify: `frontend/src/search/SearchScreen.tsx`, `frontend/src/tune/TunePane.tsx:67-81`
- Test: `frontend/src/lists/List.test.tsx`

**Interfaces:**

- Consumes: `useList`, `refreshLists` (Task 4).
- Produces: `ListScreen({ id, back, openTune })` with `back: () => void` and `openTune: (tune: number) => void`.

- [ ] **Step 1: Write the failing tests** (same helpers): at `/?view=lists&list=7` the tunes appear numbered in the order served ("1", "2", ...), each with title and, when present, composer and type; clicking a title calls through to the tune (address gains `tune=` and the tune pane shows "Back to the list", which returns to `view=lists&list=7`); "Move down" on the first tune PUTs `/api/lists/7/tunes/{id}` with `{position: 1}` and the screen shows the server's new order; the first tune has no enabled "Move up" and the last no enabled "Move down"; "Remove" DELETEs the tune and it disappears; "Rename" opens a field (Escape cancels, as `BookName` does), saving PUTs `/api/lists/7/name`; "Delete list" asks "Delete Medley? The tunes stay in the library." and only DELETEs after confirming, then returns to the lists; a 404 for the list shows "There is no such list." with a "Back to lists" button; an empty list says "No tunes in this list yet. Add them from a tune's page."
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/lists`. Expected: FAIL.
- [ ] **Step 3: Implement `ListScreen`** after `BookReader`/`BookName`: mutations call `refreshLists`, and use the response as the new `["list", id]` data. Reorder is by "Move up"/"Move down" buttons (accessible names include the title, for example "Move Foxhunter up"). Wire it in `SearchScreen` when `search.view === "lists" && search.list`: `back` clears `list`, `openTune` sets `{ tune, view: undefined }` with `replace: false` (keeping `list` in the address). In `TunePane`, extend the `back` choice so that when `search.list` is set it renders a "Back to the list" button, mirroring the "Back to the book" branch (to `{ view: "lists", tune: undefined, stand: undefined }`, using `backToResults()` when `history.location.state.toList` is set).
- [ ] **Step 4: Run** `cd frontend && npx vitest run && npm run lint && npm run typecheck`. Expected: all pass.
- [ ] **Step 5: Commit** `feat(web): open, reorder and edit a list`.

### Task 6: Star and "Add to list" in the tune pane

**Files:**

- Create: `frontend/src/tune/Lists.tsx` (component `TuneLists({ tune }: { tune: TuneDetail })`)
- Modify: `frontend/src/tune/TunePane.tsx` (render next to `<Flag .../>` at line 160)
- Test: `frontend/src/tune/TuneLists.test.tsx`

**Interfaces:**

- Consumes: `useMemberships`, `refreshLists` (Task 4); `Membership` type.

- [ ] **Step 1: Write the failing tests** (render the app at `/?tune=1` with a stubbed `GET /api/tunes/1/lists`): the star button is named "Add to Favorites" when no list called "Favorites" has `member: true` and "Remove from Favorites" when it does; clicking it sends `PUT` (or `DELETE`) `/api/tunes/1/favorite` and then shows the answer's state; "Add to list" opens a group of checkboxes, one per list, checked per `member`; ticking one sends `PUT /api/lists/{id}/tunes/1` with `{}`, unticking sends `DELETE`; "New list..." takes a name, POSTs `/api/lists`, then adds the tune to it; an error from any call shows in an `alert`; switching to another tune shows that tune's memberships (key the component by `tune.id`, as `Flag` is).
- [ ] **Step 2: Run** `cd frontend && npx vitest run src/tune`. Expected: FAIL.
- [ ] **Step 3: Implement `TuneLists`.** The star is read from the memberships by the name `"Favorites"`; mutations write the server's answer into `["memberships", tune.id]` and call `refreshLists`. Show it only when not editing, like `Flag`.
- [ ] **Step 4: Run** `cd frontend && npx vitest run && npm run lint && npm run typecheck`. Expected: all pass.
- [ ] **Step 5: Commit** `feat(web): star tunes and add them to lists`.

### Task 7: Browser test, polish, and the whole check

**Files:**

- Create: `frontend/e2e/lists.spec.ts`
- Modify: `frontend/src/styles.css` (only what the new screens need, reusing `.add`, `.shelf`, `.cards`, `.buttons`)

- [ ] **Step 1: Write the Playwright spec**, modeled on `books.spec.ts` (runs on desktop, tablet and phone): star a tune; open Lists and see "Favorites" with 1 tune; create "Medley", add two tunes from their panes, reorder with "Move down", reload, and see the order persisted; open a tune from the list, use "Back to the list"; delete the list and see it gone. Assert no horizontal overflow on `html, .list, .pane`, as the books spec does.
- [ ] **Step 2: Run** `cd frontend && npm run e2e -- lists.spec.ts`. Expected: PASS on all three projects.
- [ ] **Step 3: Look at it.** Take screenshots (to the scratchpad, never into the repo) of the lists screen, one list, and the tune pane controls at desktop and phone widths. Fix anything off-pixel: alignment with the Books screens, tap targets at least as large as other buttons, long names wrapping instead of overflowing.
- [ ] **Step 4: Run everything CI runs:** `cd backend && uv run ruff check && uv run ruff format --check && uv run mypy src eval && uv run pytest -q`, then `cd frontend && npm run lint && npm run typecheck && npm test && npm run build && npm run e2e`. Expected: all pass. Fix any failure you see, related or not.
- [ ] **Step 5: Commit** `test(web): browse and build lists in real browsers`, and tell the user to restart with `./run.sh`.
