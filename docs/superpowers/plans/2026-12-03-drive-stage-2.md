# Drive Stage 2: Add From Drive and Read Again - Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add music by picking files in Drive, read it in the background, flag what is wrong, and read pages again with accept or discard.

**Architecture:** All job state lives in our own tables; one idempotent function, `jobs.advance(job_id)`, moves a job one step. Procrastinate only decides when to call it. Claude sits behind a `Reader` protocol so every path is tested with a fake. Adding reuses `run_pipeline`'s stages, `write_outputs`, `load_output` and `push`.

**Tech Stack:** existing, plus Procrastinate (Postgres queue). Claude Message Batches via `anthropic` 2.17.

**Spec:** `docs/superpowers/specs/2026-12-03-drive-stage-2-design.md` (extends `2026-12-03-google-drive-design.md`)

## Global Constraints

- Drive scope `drive.file`; never change, move or delete anything in Drive the app did not create. Picked files are only read.
- Nothing is spent without a confirmation that showed an estimate and a limit. Default limit $10 per confirmation. Batch mode above 20 pages in the confirmation.
- The limit is checked before each call or batch against spend so far plus the estimate (batch: estimate x 1.5).
- Never pay twice for (source sha256, source page, reading version). Paid results are rows in the database, never only files.
- A re-read changes nothing until accepted. A person's edited fields are never overwritten; an edited or reviewed tune is removed only when they choose it.
- Starting, spending, resuming, accepting and discarding: computer only (loopback client and host). Flagging: any signed-in device.
- Every state-changing route refuses a request whose `Origin` is present and is not the request's own host.
- No CORS; unexpected `Host` refused; the passcode covers every new route; every query scoped by user.
- `extract`, `load`, `drive push` and `restore` keep working; old backups still restore.
- Tests never call Google or Claude. No scans or anything derived from them in the repository.
- Models and prices stay as in `extraction/cost.py`. The Batches API takes no `fallbacks` or `betas`; batch cost is half.
- Work on `main`, commit per task, do not push until asked. Conventional Commits, subject <= 50, ASCII.
- Checks: backend `uv run ruff check && uv run ruff format --check && uv run mypy src eval && uv run pytest -q`; frontend `npm run lint && npm run typecheck && npm test && npm run build && npm run e2e`.

## Review Focus

1. `serve` killed or the Mac asleep at any step: restart finishes the job; no page paid twice, no duplicate tunes, pages or Drive files. (Task 3)
2. Death between sending a batch and recording its id: the job pauses and says so; it never resends by itself. (Task 4)
3. Drive sign-in lapses (weekly in Testing) while a job or accept is half done: paused with "reconnect", resumes after, nothing half recorded. (Tasks 3, 10)
4. The same file picked twice, in one selection or while its job is unfinished: read once. (Task 6)
5. The user edits or deletes things between a re-read finishing and accepting it: accept uses the library as it is then. (Task 10)

---

### Task 1: Reading in steps

**Files:** Modify `extraction/analyze.py`, `extraction/pipeline.py`, `extraction/normalize.py`, `extraction/cost.py`; Create `extraction/reader.py`; Test `tests/test_analyze.py`, `tests/test_pipeline.py`, `tests/test_reader.py`

**Interfaces (Produces):**

- `analyze.Attempt(analysis: PageAnalysis | None, cost_usd: float, problem: str | None)` (public `_Attempt`, with `.doubtful`)
- `PageAnalyzer.params(image: Path, model: str) -> dict[str, Any]` (no `betas`/`fallbacks`); `PageAnalyzer.parse(model: str, message: Any, image: Path, *, batch: bool) -> Attempt`
- `analyze.combine(first: Attempt, second: Attempt | None) -> tuple[PageAnalysis, float]`, raising `AnalysisError`; `analyze()` uses all three
- `normalize.PREPARATION = "1"`
- `reader.reading_version(fingerprint: str) -> str`: first 12 hex of sha256 of `PREPARATION` + fingerprint
- `reader.Reader` protocol: `version: str`; `check() -> None`; `read(image: Path) -> tuple[PageAnalysis, float]`; `submit(items: list[tuple[str, Path, str]]) -> str` (custom_id, image, model); `ended(batch_id) -> bool`; `results(batch_id, images: dict[str, Path]) -> dict[str, Attempt]`; `cancel(batch_id) -> None`
- `reader.ClaudeReader(client)`: `check` is `client.models.retrieve(FIRST_PASS_MODEL)` (free); `results` keys by custom_id; errored, canceled and expired become an `Attempt` with no analysis and cost 0
- `reader.Unavailable(Exception)`: raised for missing credentials and connection, rate and server errors
- `pipeline.prepare(sources: list[Path], work_dir: Path) -> list[Page]`; `pipeline.build_index(pages, analyses: dict[int, PageAnalysis | str], hint, book_title, cost_usd) -> Index` (str = error), keyed by seq
- `cost.BATCH_AT = 20`, `cost.estimate(pages: int) -> tuple[float, bool]` (halved and True when pages > 20)

- [ ] **Step 1:** Tests: `test_batch_params_omit_beta_fields`, `test_batch_cost_is_half`, `test_combine_prefers_second_and_flags_doubt`, `test_expired_result_is_a_free_failed_attempt`, `test_version_changes_with_preparation_and_instructions`, `test_build_index_matches_run_pipeline` (same fake analyses, equal `Index`), `test_estimate_halves_above_twenty` (`estimate(20)[1] is False`, `estimate(21)[1] is True`). Run: `uv run pytest tests/test_reader.py -q`. Expected: FAIL.
- [ ] **Step 2:** Implement; `fingerprint` stays byte-identical so the CLI cache survives (assert in `test_analyze.py`).
- [ ] **Step 3:** Backend checks. Expected: PASS. Commit `refactor(extract): split reading into steps`.

### Task 2: Tables for runs, jobs and paid results

**Files:** Modify `library/models.py`, `library/backup.py`, `library/load.py`; Create `migrations/versions/0005_jobs.py`; Test `tests/library/test_schema.py`, `tests/library/test_backup.py`

**Interfaces (Produces):**

- `Run(id, user_id, limit_usd: float, batch: bool, created_at)`
- `Job(id, user_id, run_id, kind: "add"|"reread", name, drive_file_id: str|None, source_sha256, hint, book_title, pages: list[int] (source pages), state: "waiting"|"reading"|"sending"|"batch"|"done"|"failed"|"paused"|"stopped", reason: str|None, batch_id: str|None, tunes: int, created_at)`; list columns use `ARRAY(Integer)`
- `Reading(id, user_id, source_sha256, source_page, version, analysis: JSONB|None, error: str|None, draft: JSONB|None, cost_usd, run_id: FK SET NULL, created_at)`, unique `(user_id, source_sha256, source_page, version)`. Finished when `analysis` or `error` is set; `draft` holds a first batch pass awaiting its second.
- `Page.reading_version: str | None`

- [ ] **Step 1:** Tests: `test_readings_are_backed_up_and_restored` (run_id restores as null), `test_a_backup_without_readings_restores`, schema table count. Expected: FAIL.
- [ ] **Step 2:** Implement. `backup` includes `readings`; `restore` uses `data.get("readings", [])` and counts readings as not making a library non-empty. `load_output` leaves `reading_version` untouched.
- [ ] **Step 3:** Backend checks. Commit `feat(library): store jobs and paid readings`.

### Task 3: Add a file, read immediately

**Files:** Create `jobs/__init__.py`, `jobs/work.py`, `jobs/add.py`, `jobs/advance.py`, `tests/jobs/{conftest.py (FakeReader),test_add.py}`; Modify `storage/push.py`

**Interfaces:**

- Consumes: Task 1, Task 2.
- Produces: `work.work_dir() -> Path` (`BAGPIPE_WORK_DIR`, default `~/.local/share/bagpipe/work`, mode 0700; set it in the autouse test fixture); `work.job_dir(job_id)`, `work.staged(sha256, suffix) -> Path`
- `push(..., import_id: int | None = None)`: limit to one import's pages and tunes
- `advance.Context(sessions: Callable[[], Session], user_id, storage: Callable[[Session], Storage], reader: Reader)`
- `advance.advance(context, job_id) -> float | None`: do one step; return seconds until the next, or None when there is nothing to do
- `advance.stop(context, job_id)`, `advance.resume(context, job_id, limit_usd: float | None)`, `advance.retry_failed(context, job_id)`

Steps of an add job, each safe to repeat: source present (staged file, else download `drive_file_id` and check sha256) -> copy in `Sources/` with a `SourceFile` row (adopt by name and md5, as `push._put` does) -> `prepare` -> one page per call, committing its `Reading` at once -> `build_index`, `write_outputs`, `load_output`, set `reading_version`, `push(import_id=...)` -> `state="done"`, delete the job folder. The job folder is `load_output`'s root, so a rerun updates the same import. `Reading` rows already finished for the version are used as they are, at no cost.

Pauses: `reason` is one of `limit`, `reconnect` (`AuthLapsed`), `offline`, `full`, `claude` (`Unavailable`), with `state="paused"`. `IngestError` or `SourceGone` give `state="failed"` with the message. A page's `AnalysisError` is stored as its `Reading.error` with its cost and the rest continue. `retry_failed` deletes the error readings, first lowering `Run.limit_usd` by their cost so that money already spent still counts, and reruns; `load_output` keeps edits.

- [ ] **Step 1:** Tests: `test_add_reads_loads_and_stores` (tunes searchable, `Sources/` has one copy, job folder gone), `test_repeating_any_step_pays_once` (call `advance` after injecting a crash at each boundary; `reader.reads` per page == 1; one Page and Drive file each), `test_limit_pauses_before_the_page_that_would_pass_it`, `test_resume_with_higher_limit_continues`, `test_lapsed_signin_pauses_and_resumes`, `test_failed_page_listed_and_retried_alone_keeping_edits`, `test_stop_keeps_what_was_paid`, `test_known_reading_is_free`. Expected: FAIL.
- [ ] **Step 2:** Implement.
- [ ] **Step 3:** Backend checks. Commit `feat(jobs): add a file from Drive`.

### Task 4: Batch mode

**Files:** Create `jobs/batch.py`; Modify `jobs/advance.py`; Test `tests/jobs/test_batch.py`

**Interfaces:** Consumes Task 3. Produces `batch.step(context, job, pages) -> float | None`, used when `Run.batch`; poll interval 60 s; at most 100 pages per batch; custom_id `p{source_page}-{1|2}`.

Flow: set `state="sending"` and commit -> `reader.submit` -> record `batch_id`, `state="batch"`. Finding `sending` on entry pauses with reason `unsure` ("a batch may already have been sent; resuming sends it again"). First-pass results: sure ones become finished readings; doubtful ones keep `draft`, then go in a second batch on the escalation model and are `combine`d. `stop` calls `reader.cancel`, then collects what finished once the batch has ended.

- [ ] **Step 1:** Tests: `test_batch_two_passes_then_loads`, `test_death_while_sending_never_resends_by_itself`, `test_limit_blocks_the_send`, `test_expired_pages_are_failed_not_charged`, `test_stop_cancels_and_keeps_finished_pages`, `test_results_in_any_order`. Expected: FAIL.
- [ ] **Step 2:** Implement.
- [ ] **Step 3:** Backend checks. Commit `feat(jobs): read large adds in batches`.

### Task 5: Run jobs inside serve

**Files:** Create `jobs/queue.py`; Modify `pyproject.toml` (`uv add procrastinate`), `library/db.py`, `api/app.py`, `cli.py`; Test `tests/jobs/test_queue.py`, `tests/library/test_schema.py`

**Interfaces:** Produces `queue.Queue(url: str, context: Context)` with `async start()`, `async close()`, `wake(job_id: int)` (callable from sync request threads); `create_app(..., reader: Reader | None = None)`.

Procrastinate's schema arrives through its own Alembic revisions (`version_locations` with `procrastinate.contrib.alembic:versions`, upgrade `heads`); if the installed release lacks them, ledger a ruling and apply `SchemaManager.get_schema()` in a migration of ours. Check Procrastinate's current docs before writing. One task, `advance_job(job_id)`, with `lock` and `queueing_lock` `job-{id}`, concurrency 1; it calls `advance` in a thread and defers itself with the returned delay. `start` first retries stalled jobs, then wakes every job whose state is waiting, reading, sending or batch: our tables, not the queue, say what is unfinished.

- [ ] **Step 1:** Tests (real throwaway Postgres): `test_woken_job_runs_to_done`, `test_start_picks_up_unfinished_jobs`, `test_a_stalled_queue_job_does_not_block_its_lock`, `test_migrate_from_stage_1_database_keeps_data`. Expected: FAIL.
- [ ] **Step 2:** Implement; lifespan starts and closes the queue only when the app was given or can build a reader.
- [ ] **Step 3:** Backend checks, no warnings. Commit `feat(jobs): run the queue inside serve`.

### Task 6: API for adding

**Files:** Create `api/local.py` (move `_here` from `api/drive.py`; add `require_here`, origin guard), `api/adds.py`, `tests/api/test_adds.py`; Modify `api/app.py`, `api/drive.py`, `api/schemas.py`

**Interfaces (Produces):**

- `GET /api/drive/picker` -> `{token, api_key, app_id}` (computer only, `Cache-Control: no-store`)
- `POST /api/adds/inspect {file_ids: list[str] (1..50)}` -> `{files: [{file_id, name, sha256, pages, already: bool, problem: str|None}], can_read: bool}`; downloads into staging
- `POST /api/runs {limit_usd (0 < x <= 1000), files: [{file_id, sha256, hint: "book"|"auto"|"loose", book_title?}]}` -> `{run_id}`; 409 without Claude credentials or Drive
- `POST /api/estimate {pages}` -> `{cost_usd, batch}`
- `GET /api/jobs` -> `[{id, name, kind, state, reason, done_pages, total_pages, tunes, failed: [source_page], spent_usd, limit_usd}]` newest first
- `POST /api/jobs/{id}/stop|resume|retry` (resume takes `{limit_usd?}`)

- [ ] **Step 1:** Tests: `test_inspect_counts_pages_and_spots_added_files`, `test_same_file_twice_in_one_run_is_one_job`, `test_file_with_unfinished_job_is_already`, `test_unreadable_file_reports_problem_not_500`, `test_run_without_credentials_refused`, parametrised `test_spending_routes_refuse_lan_clients_and_foreign_origins`, passcode coverage. Expected: FAIL.
- [ ] **Step 2:** Implement.
- [ ] **Step 3:** Backend checks. Commit `feat(api): add music from Drive`.

### Task 7: Add music screen

**Files:** Create `frontend/src/add/{AddScreen.tsx,picker.ts,Confirm.tsx,Jobs.tsx,useJobs.ts,AddScreen.test.tsx}`, `frontend/e2e/add.spec.ts`; Modify `search/params.ts` (`view?: "add"`), `search/SearchScreen.tsx`, `api/types.ts`, `styles.css`, `backend/tests/ui_server.py` (`--drive` gets a FakeReader)

**Interfaces:** Consumes Task 6. Produces `picker.pickFiles(settings) -> Promise<string[]>` (multi-select, PDF/JPEG/PNG/HEIC/HEIF; rejects with a message if Google's script cannot load; do not name the loader `open`).

Screen: "Add music" link at the foot of the list on the computer only -> choose -> table of name, pages, kind (select), "already added" -> total cost, "now" or "as a batch (may take hours)", limit field -> Add. Below, jobs polled every 3 s while any is unfinished, with state, reason in words, Stop, Resume, Retry failed pages. Phones show jobs read-only.

- [ ] **Step 1:** Tests: nothing is posted to `/api/runs` before Add; already-added files excluded from the total; each pause reason has its sentence; e2e with a stubbed Google script: pick, confirm, see done, find the tune, at desktop and no sideways scroll at 390. Expected: FAIL.
- [ ] **Step 2:** Implement.
- [ ] **Step 3:** Look at each state at 1280, 820 and 390 wide, light and dark; screenshots to the scratchpad only.
- [ ] **Step 4:** Frontend checks. Commit `feat(web): add music screen`.

### Task 8: "This is wrong"

**Files:** Create `migrations/versions/0006_flags.py`, `library/flags.py`, `api/flags.py`, `frontend/src/tune/Flag.tsx`, `frontend/src/flags/FlaggedScreen.tsx` and tests; Modify models, backup, `api/app.py`, `TunePane.tsx`, `params.ts` (`view: "flagged"`)

**Interfaces (Produces):** `Flag(id, user_id, tune_id FK CASCADE unique, note: str, created_at)`; `PUT/DELETE /api/tunes/{id}/flag {note: str <= 500}`; `GET /api/flags` -> `[{page_id, source_name, source_page, rereadable: bool, tunes: [{id, title, note}]}]`; `TuneDetail.flag: str | None`.

- [ ] **Step 1:** Tests: flag, change, remove; multi-page tune lists each page; backed up and restored (old backups still restore); allowed from a signed-in LAN client; UI keeps the typed note if saving fails. Expected: FAIL.
- [ ] **Step 2:** Implement.
- [ ] **Step 3:** Both check suites. Commit `feat: flag tunes that were read wrongly`.

### Task 9: Read pages again

**Files:** Create `migrations/versions/0007_proposals.py`, `jobs/reread.py`, `library/compare.py`, `tests/jobs/test_reread.py`; Modify models, backup, `jobs/advance.py`, `library/load.py` (public `pair_tunes`), `api/adds.py`

**Interfaces:**

- Consumes: Tasks 1-5, `Flag`.
- Produces: `Proposal(id, user_id, job_id, page_ids: list[int], version, state: "pending"|"accepted"|"discarded", created_at)`
- `reread.groups(session, user_id, page_ids) -> list[list[int]]`: closed over shared tunes
- `POST /api/rereads/plan {page_ids? | flagged? | book_id? | job_id? | older?}` -> `{pages, to_pay, cost_usd, batch, no_source: [name]}`; `POST /api/rereads {same selection, limit_usd}` (one job per source file)
- `compare.compare(session, user_id, page_ids, new: list[types.Tune]) -> Comparison(added, removed, changed, kept_by_person)`

A reread job fetches the source from `Sources/`, prepares only its pages, reads them as in Tasks 3-4. If a new reading says a tune continues onto an adjoining page outside the group, that page joins the group and is read too. `compare` pairs with `pair_tunes`; "changed" means a read field differs or box overlap < 0.9. No differences: set `reading_version` and clear those flags, no proposal. A page keeps its book and attribution. Pages with a pending proposal are left out of new selections.

- [ ] **Step 1:** Tests: `test_groups_follow_shared_tunes`, `test_reread_changes_nothing_in_search`, `test_current_version_pages_cost_nothing`, `test_no_difference_marks_read_without_asking`, `test_continuation_pulls_in_the_neighbour`, `test_missing_source_is_named`, `test_one_pending_proposal_per_page`. Expected: FAIL.
- [ ] **Step 2:** Implement.
- [ ] **Step 3:** Backend checks. Commit `feat(jobs): read pages again for comparison`.

### Task 10: Accept or discard

**Files:** Create `jobs/accept.py`, `api/proposals.py`, `tests/jobs/test_accept.py`

**Interfaces:**

- Consumes: Task 9.
- Produces: `GET /api/proposals`; `GET /api/proposals/{id}` -> `{pages: [{page_id, old_boxes, new_boxes, new_image: bool}], comparison}`; `GET /api/proposals/{id}/pages/{page_id}/image` (the newly prepared page); `POST /api/proposals/{id}/accept {remove_tune_ids: list[int]}`; `POST /api/proposals/{id}/discard`

Accept recompares against the library as it is now. Order: make all new page images and tune PDFs locally -> upload (replacing the app's own files by id) -> one database transaction: update paired tunes (never `edited_fields` or reviewed values), add new, delete unmatched untouched ones, keep unmatched edited or reviewed ones flagged `missing_from_reload` unless listed, relink identities unless locked, set `reading_version`, clear flags, mark accepted. A failure before the transaction leaves the database unchanged and the proposal pending; mark replaced files' `md5` null first and commit, so that a half upload is never served as current. Discard only changes the state.

- [ ] **Step 1:** Tests: `test_accept_applies_and_keeps_edits`, `test_edited_tune_missing_is_kept_unless_listed`, `test_edit_made_after_reading_survives_accept`, `test_drive_failure_mid_accept_is_retryable`, `test_new_page_image_and_pdfs_replace_the_old`, `test_discard_changes_nothing_and_remembers_the_result`, computer-only. Expected: FAIL.
- [ ] **Step 2:** Implement.
- [ ] **Step 3:** Backend checks. Commit `feat: accept or discard a new reading`.

### Task 11: Review screen, docs and real checks

**Files:** Create `frontend/src/review/{ReviewList.tsx,ReviewScreen.tsx}` and tests, `frontend/e2e/reread.spec.ts`; Modify `FlaggedScreen.tsx` (select pages, "Read again"), `Jobs.tsx`, `params.ts` (`view: "review"`, `proposal?`), `backend/README.md`

- [ ] **Step 1:** Tests: cost shown before anything is posted; old and new boxes shown with differences in words; "keep" is the default for edited tunes; accept updates search; e2e flag -> read again -> accept at desktop and 390. Expected: FAIL.
- [ ] **Step 2:** Implement; look at the states as in Task 7.
- [ ] **Step 3:** README: Claude credentials for `serve`, adding, costs and batch, the awake requirement, flagging, reading again, work folder.
- [ ] **Step 4:** Both check suites. Commit `feat(web): review new readings`.
- [ ] **Step 5:** ASK before spending. With approval: add one small file for real (immediate), and one of more than 20 pages (batch); note actual against estimated cost and correct the estimate if it is off by more than a quarter. Record the result in the spec.
