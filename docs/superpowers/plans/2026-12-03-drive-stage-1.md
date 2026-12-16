# Google Drive Stage 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Connect Google Drive, move the existing library into it, browse from it through a cache, rebuild missing files, and back up the library's details there.

**Architecture:** A small `storage` package with one provider interface (Google Drive over plain HTTPS, plus a directory-backed fake for tests). Pages and tunes gain optional storage file IDs; a file is read from storage when it has one and from its local folder otherwise. OAuth runs in the existing FastAPI app, only for the computer itself.

**Tech Stack:** Existing (Python 3.13, FastAPI, SQLAlchemy, Alembic, Postgres, React) plus `httpx` (now a runtime dependency) and `cryptography`. No Google client libraries.

**Spec:** `docs/superpowers/specs/2026-12-03-google-drive-design.md`

## Global Constraints

- Drive scope is exactly `https://www.googleapis.com/auth/drive.file`.
- The app never changes, moves or deletes anything in Drive that it did not create.
- The stored sign-in is encrypted at rest and never sent to the browser.
- Connect and disconnect work only from the computer (loopback client and a `localhost` Host).
- Unexpected `Host` refused; no CORS; with `--lan` the passcode covers every new route except the OAuth callback (see Task 2). Every query scoped by user.
- Local output folders from `extract` and `load` keep working without Drive.
- A value a person entered is never overwritten.
- No secrets, scans or derived files in the repository. Automated tests never call Google or Claude.
- Folder layout: `Bagpipe Music Browser/{Sources,Books/<title>/{pages,tunes},Loose Sheets/{pages,tunes},Unknown/{pages,tunes},Backups}`.
- Work on `main`; commit per task; do not push until Graham asks. Conventional Commits, subject <= 50 chars, ASCII only.
- Checks: in `backend/` `uv run ruff check && uv run ruff format --check && uv run mypy src eval && uv run pytest -q`; in `frontend/` `npm run lint && npm run typecheck && npm test && npm run build && npm run e2e`.

## Review Focus

1. Drive sign-in revoked or expired in the middle of a push or a page view: a clear "reconnect" message, nothing half-recorded, search still works.
2. `drive push` interrupted and run again: no duplicate files or folders, only the remainder uploaded.
3. Computer offline: cached pages show; others say Drive cannot be reached, not "file missing".
4. A file the user trashed in Drive: treated as missing (Drive still returns trashed files by ID), with rebuild offered.
5. `restore` run against a library that already has tunes: refuses, changes nothing.

---

### Task 1: Configuration, encrypted sign-in, tables

**Files:**

- Create: `backend/src/bagpipe/storage/__init__.py`, `storage/config.py`, `storage/vault.py`, `library/migrations/versions/0003_storage.py`
- Modify: `library/models.py`, `backend/pyproject.toml`
- Test: `backend/tests/storage/__init__.py`, `tests/storage/test_config.py`, `test_vault.py`, `tests/library/test_schema.py`

**Interfaces:**

- Produces: `config_dir() -> Path` (`BAGPIPE_CONFIG_DIR`, else `~/.config/bagpipe`); `google_client() -> GoogleClient | None` (`GoogleClient(client_id, client_secret, api_key: str | None, app_id: str | None)`), read from `<config_dir>/google.json` with those four keys; `ConfigError` for unreadable or incomplete files.
- Produces: `seal(text: str) -> bytes`, `unseal(data: bytes) -> str` (Fernet; key in `<config_dir>/key`, created mode 0600 on first use; `VaultError` if it cannot decrypt).
- Produces tables: `storage_connections(user_id PK, provider, refresh_token: bytes, connected_at)`; `storage_folders(user_id, path, file_id)` unique `(user_id, path)`; `source_files(user_id, sha256, name, file_id)` unique `(user_id, sha256)`; nullable `pages.image_file_id`, `pages.image_md5`, `tunes.pdf_file_id`, `tunes.pdf_md5`.
- Meaning, used by every later task: a page or tune is **stored** when both its file ID and md5 are set. A file ID with no md5 means the storage copy is out of date.

- [ ] **Step 1:** Tests: `test_no_config_file_means_not_configured`, `test_incomplete_config_names_the_missing_key`, `test_seal_round_trips_and_hides_the_text`, `test_key_file_is_private` (mode `0o600`), `test_other_key_cannot_unseal`; migration test that models and migrations agree (existing pattern).
- [ ] **Step 2:** Run `uv run pytest tests/storage tests/library/test_schema.py -q`. Expected: FAIL, module not found.
- [ ] **Step 3:** Implement; `uv add cryptography httpx`.
- [ ] **Step 4:** Same command. Expected: PASS.
- [ ] **Step 5:** Commit `feat(storage): add config and sign-in vault`.

### Task 2: Connect and disconnect

**Files:**

- Create: `storage/oauth.py`, `api/drive.py`
- Modify: `api/app.py`, `api/auth.py`
- Test: `tests/storage/test_oauth.py`, `tests/api/test_drive.py`, `tests/api/test_auth.py`

**Interfaces:**

- Consumes: Task 1.
- Produces: `oauth.authorization_url(client, redirect_uri, state, verifier) -> str` (`access_type=offline`, `prompt=consent`, PKCE S256); `oauth.exchange(http: httpx.Client, client, code, redirect_uri, verifier) -> str` (refresh token); `class Tokens(http, client, refresh_token)` with `access() -> str` (cached until 60s before expiry); `oauth.revoke(http, token)`; `AuthLapsed` on `invalid_grant`.
- Produces routes: `GET /api/drive` -> `{configured, connected, can_manage}`; `POST /api/drive/connect` -> `{url}`; `GET /api/drive/callback?code&state` -> 303 to `/?drive=connected` or `/?drive=failed`; `DELETE /api/drive` -> 204. `create_app(..., config_http: httpx.Client | None = None)` for tests.
- Rules: redirect URI is `http://localhost:<port>/api/drive/callback`; connect from `127.0.0.1` Host answers 409 telling the user to open the `localhost` address. The session cookie is `SameSite=Strict` and Google's redirect will not carry it, so the callback is exempt from the passcode and instead requires: loopback client, a single-use `state` under 10 minutes old, and the matching `SameSite=Lax` HttpOnly cookie `bagpipe_connect` set by `connect`. Connecting passes the passcode like any route.

- [ ] **Step 1:** Tests: `test_connect_stores_an_encrypted_token`, `test_callback_refuses_unknown_reused_or_expired_state`, `test_callback_refuses_without_the_connect_cookie`, `test_other_devices_cannot_connect_or_disconnect` (403, `can_manage` false), `test_disconnect_forgets_even_if_revoke_fails`, `test_google_refusal_redirects_to_failed`, and add the new routes to `ROUTES` in `test_auth.py` with the callback listed as the one exception.
- [ ] **Step 2:** Run `uv run pytest tests/storage tests/api -q`. Expected: FAIL.
- [ ] **Step 3:** Implement. Disconnect deletes only the connection row; folder and file IDs stay.
- [ ] **Step 4:** Same. Expected: PASS.
- [ ] **Step 5:** Commit `feat(api): connect Google Drive`.

### Task 3: Storage provider

**Files:**

- Create: `storage/base.py`, `storage/google.py`, `storage/fake.py`
- Test: `tests/storage/test_google.py`, `test_contract.py`

**Interfaces:**

- Consumes: `Tokens`.
- Produces:

```python
class Storage(Protocol):
    def create_folder(self, name: str, parent: str | None) -> str: ...
    def upload(self, path: Path, name: str, parent: str, file_id: str | None = None) -> Uploaded: ...
    def find(self, name: str, parent: str) -> list[Info]: ...
    def info(self, file_id: str) -> Info: ...          # Missing if gone or trashed
    def download(self, file_id: str, to: Path) -> None: ...
    def delete(self, file_id: str) -> None: ...
```

`Uploaded(file_id, md5)`, `Info(file_id, name, md5, modified)`. Errors, all `StorageError`: `Missing`, `AuthLapsed` (re-exported), `Full`, `Unreachable`. `FakeStorage(root: Path)` also has `trash(file_id)`, `fail_with: StorageError | None`.

- `upload` with a `file_id` replaces that file's content; if it is `Missing` it creates a new file. Uploads are resumable (sources are large). `download` writes to a temporary name and renames.

- [ ] **Step 1:** Contract tests run against `FakeStorage` and against `GoogleDrive` over an `httpx.MockTransport` that emulates the endpoints used: round trip, replace keeps the ID, trashed is `Missing`, names with quotes and backslashes are found. Google-only: `test_http_errors_map` (404 -> `Missing`; 401 after one token refresh -> `AuthLapsed`; 403 `storageQuotaExceeded` -> `Full`; connection error, 429 and 5xx -> `Unreachable`), `test_partial_download_leaves_no_file`.
- [ ] **Step 2:** Run `uv run pytest tests/storage -q`. Expected: FAIL.
- [ ] **Step 3:** Implement against Drive v3 REST.
- [ ] **Step 4:** Same. Expected: PASS.
- [ ] **Step 5:** Commit `feat(storage): add Google Drive provider`.

### Task 4: Prove the Google behaviours

**Files:**

- Create: `storage/check.py`
- Modify: `cli.py`, `backend/README.md`
- Test: `tests/storage/test_check.py`

**Interfaces:**

- Produces: `bagpipe drive check` (uploads a small generated file, waits while the user renames and moves it, reads it by ID, deletes it; prints PASS/FAIL and how many days ago the account was connected); `bagpipe drive check --picker` (serves a one-page Google Picker on `localhost`, then reads the picked file; needs `api_key` and `app_id`).
- README: Google Cloud project steps (enable Drive and Picker APIs; consent screen published "In production" with only `drive.file`; Web client with origin `http://localhost:8000` and redirect `http://localhost:8000/api/drive/callback`; API key; project number as `app_id`; `google.json`).

- [ ] **Step 1:** Tests with `FakeStorage`: reports PASS after a rename, FAIL when the file cannot be read, always deletes its own file; `--picker` page carries a short-lived access token only and is served on loopback only.
- [ ] **Step 2:** Run, expect FAIL; implement; run, expect PASS.
- [ ] **Step 3:** Commit `feat(storage): check Drive behaves as assumed`.
- [ ] **Step 4:** **Ask Graham** to follow the README, connect, and run both checks. Record results in the spec under "To prove early". Later tasks use only `FakeStorage` and may continue while waiting; a FAIL stops the plan. Weekly sign-in expiry can only be seen after 8 days: say so, and ask Graham to re-run `drive check` then.

### Task 5: Move the library into Drive

**Files:**

- Create: `storage/layout.py`, `storage/push.py`
- Modify: `cli.py`, `library/load.py`
- Test: `tests/storage/test_push.py`, `tests/library/test_load.py`

**Interfaces:**

- Consumes: `Storage`, `storage_folders`, `source_files`.
- Produces: `folder(session, user_id, storage, path: str) -> str` (cached ID; adopts an existing folder of that name; recreates if `Missing`); `connected_storage(session, user_id) -> Storage` (raises `NotConnected`); `push(session_factory, user_id, storage, sources: list[Path]) -> PushReport(uploaded, unchanged, missing_sources: list[str], failed: list[str])`; command `bagpipe drive push [--sources PATH ...]`.
- Rules: commit after each file, so a rerun resumes. Sources are matched by SHA-256 among the files under `--sources` (the library does not record their paths). Page images upload as `pages/<page id>.jpg`, tune PDFs as `tunes/<tune id> - <safe title>.pdf`. `load` sets a page's or tune's md5 to null when the local content differs from what was uploaded (the next push replaces the same Drive file) and leaves it alone otherwise.

- [ ] **Step 1:** Tests: `test_push_uploads_sources_pages_and_tunes_in_the_layout`, `test_second_push_uploads_nothing`, `test_interrupted_push_resumes_without_duplicates` (`fail_with=Unreachable` midway), `test_reports_missing_source_and_uploads_the_rest`, `test_edits_survive_push`, `test_reload_with_new_content_marks_out_of_date_and_push_replaces`.
- [ ] **Step 2:** Run `uv run pytest tests/storage/test_push.py tests/library -q`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Same. Expected: PASS.
- [ ] **Step 5:** Commit `feat(storage): move a library into Drive`.

### Task 6: View from Drive through a cache

**Files:**

- Create: `storage/cache.py`, `library/files.py`
- Modify: `api/app.py`, `api/schemas.py`
- Test: `tests/storage/test_cache.py`, `tests/api/test_files.py`

**Interfaces:**

- Produces: `Cache(directory, limit_bytes).get(file_id, md5, fetch: Callable[[Path], None]) -> Path`; least recently used removed first; `limit_bytes=0` keeps nothing after the response. Directory `BAGPIPE_CACHE_DIR` else `~/Library/Caches/bagpipe` (`~/.cache/bagpipe` off macOS); size `BAGPIPE_CACHE_MB`, default 2048.
- Produces: `page_image(session, page) -> Path`, `tune_pdf(session, tune) -> Path` (stored -> cache/storage; otherwise the local folder as now; raise `Missing`).
- HTTP: `Missing` 404 `{"detail", "reason": "missing"}`; `AuthLapsed`/`NotConnected` 503 `reason: "reconnect"` (not 401, which means passcode); `Unreachable` 503 `reason: "offline"`. `TuneDetail` gains `problem: "missing" | "reconnect" | "offline" | None` for its page images and is still returned with details when files are unavailable. `pdf_available` is true for a stored tune without downloading it.

- [ ] **Step 1:** Tests: cache hit does not fetch; eviction order; limit 0; failed fetch leaves nothing; two threads asking for one file; a stored tune is served after its local folder is deleted; each error maps to its reason; offline with a cached page still serves it; trashed file reports `missing`; search works with a lapsed sign-in.
- [ ] **Step 2:** Run `uv run pytest tests/storage/test_cache.py tests/api -q`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Same. Expected: PASS.
- [ ] **Step 5:** Commit `feat(api): serve sheet music from Drive`.

### Task 7: Rebuild missing files

**Files:**

- Create: `storage/rebuild.py`
- Modify: `extraction/ingest.py`, `extraction/split.py`, `api/app.py`
- Test: `tests/storage/test_rebuild.py`

**Interfaces:**

- Produces: `ingest.render_page(source: Path, source_page: int) -> Image.Image`; `split.tune_pdf(pieces: list[tuple[Path, Box]], target: Path)` (used by `write_outputs` too); `rebuild(session, user_id, tune_id, storage)`; `POST /api/tunes/{tune_id}/rebuild` -> `TuneDetail`, 409 naming the source file when its copy is gone.
- Rule: a page image is rebuilt by rendering the source page and applying the same normalisation the pipeline applies (call the pipeline's own function). Nothing is sent to Claude. Boxes are fractions, so they stay valid only if the rebuilt image matches: the test compares pixel size and content with the original.

- [ ] **Step 1:** Tests: `test_rebuilds_a_missing_page_identical_to_the_original` (PDF and rotated JPEG sources), `test_rebuilds_a_missing_tune_pdf`, `test_missing_source_is_named_and_nothing_changes`, `test_present_files_are_not_touched`.
- [ ] **Step 2:** Run, expect FAIL; implement; run, expect PASS.
- [ ] **Step 3:** Commit `feat(storage): rebuild missing files`.

### Task 8: Backup and restore

**Files:**

- Create: `library/backup.py`, `storage/autobackup.py`
- Modify: `cli.py`, `api/app.py`
- Test: `tests/library/test_backup.py`, `tests/storage/test_autobackup.py`

**Interfaces:**

- Produces: `export(session, user_id) -> dict` (version 1: imports, books, pages, identities, tunes, segments, suggestions, storage_folders, source_files; no access, connection or email); `restore(session, user_id, data)` (`ValueError` unless the library is empty, or on an unknown version); `save_backup(session, user_id, storage)` writes `Backups/library-<UTC timestamp>.json` and deletes the app's own backups beyond the newest 10; `bagpipe restore [--file PATH]` (default: newest in Drive, found by folder name on a new machine); `bagpipe drive backup`.
- `AutoBackup(delay=60.0)`: `changed()` after a successful edit, grouping or dismissal in `serve`; saves once after the quiet period and on shutdown; failures are logged and retried at the next change, never failing the edit. `load` and `drive push` back up when connected.

- [ ] **Step 1:** Tests: `test_restore_reproduces_the_library` (search and tune detail equal before and after, edits and parts included), `test_restore_refuses_a_library_with_tunes`, `test_export_has_no_secrets`, `test_keeps_ten_backups`, `test_many_edits_make_one_backup`, `test_failed_backup_does_not_fail_the_edit`.
- [ ] **Step 2:** Run, expect FAIL; implement; run, expect PASS.
- [ ] **Step 3:** Commit `feat(library): back up details to Drive`.

### Task 9: Screens, browser tests, docs

**Files:**

- Create: `frontend/src/drive/DriveStatus.tsx`, `DriveStatus.test.tsx`, `frontend/e2e/drive.spec.ts`
- Modify: `frontend/src/api/{types,client}.ts`, `search/SearchScreen.tsx`, `search/params.ts`, `tune/{TunePane,SheetView}.tsx`, `styles.css`, `backend/tests/ui_server.py`, `backend/README.md`

**Interfaces:**

- Consumes: `/api/drive`, `TuneDetail.problem`, rebuild route.
- Screens: at the foot of the list, "Connect Google Drive" / "Google Drive connected" with "Disconnect" (asks first); other devices see "Connect on the computer"; nothing when not configured. A tune with a problem says: missing -> what is missing and a "Rebuild" button; reconnect -> "Google Drive needs reconnecting"; offline -> "Cannot reach Google Drive" and "Try again". The details stay visible and editable.
- `ui_server` gains `--drive`: uses `FakeStorage` with a pushed library and one trashed page.

- [ ] **Step 1:** Component tests for each state above, including rebuild success and the 409 message; browser spec: rebuild a trashed page at desktop and phone sizes, no sideways scrolling.
- [ ] **Step 2:** Run, expect FAIL; implement; run the full checks, expect PASS.
- [ ] **Step 3:** Look at each state at 1280, 820 and 390 wide, light and dark (screenshots to the scratchpad only).
- [ ] **Step 4:** README: `drive push`, cache settings, backup and restore, disconnect.
- [ ] **Step 5:** Commit `feat(web): show Google Drive status`.
- [ ] **Step 6:** **Ask Graham** before pushing the real library to their Drive; then `drive push --sources <their scans>` and open a tune with the local output folder moved aside.
