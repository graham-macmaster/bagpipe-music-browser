# Bagpipe Music Browser - Design

## Context

Graham has a collection of bagpipe music books as scans and phone photos. Finding a
specific tune means remembering which book it's in and flipping through it. The
goal is a web app where you add music (a whole book, a few pages of a book, or loose
sheets; PDF or images), and a processing pipeline identifies the book (if any),
finds every tune, splits each tune into its own file,
and indexes it. You can then search across all books by title, composer, tune type,
time signature, number of parts, etc., and click a tune to see its sheet music.

Source files and split files live in the user's own cloud storage (Google Drive
first), never on our servers. This keeps us out of the business of hosting or
verifying ownership of copyrighted books. Only metadata (titles, composers, page
numbers, bounding boxes) is stored by the app.

This is a greenfield project.

## Goals

- Pick an existing PDF/images from Google Drive, or upload a PDF or a batch of
  images (JPEG/PNG/HEIC). An upload may be a whole book, **some pages of a book**
  (you have a scan of a tune but not the book), or **loose sheets not from any
  book** (handwritten, band sheets, printouts). Pages can be added to an existing
  book later (phone photos often come in batches).
- Automatic pipeline: normalize pages, identify the book per page (or none),
  detect tune boundaries
  (multiple tunes per page, tunes spanning pages), extract metadata, split into
  per-tune files, write everything to the user's Drive.
- Review step: after processing, the user confirms or corrects book identity and
  each tune's boundaries and metadata. Tunes are searchable (flagged unreviewed)
  before that happens.
- Search across all books: free-text title (fuzzy - Gaelic/variant spellings),
  composer, tune type, time signature, number of parts, book.
- Tune view: full page with the tune highlighted, plus a "just this tune" crop
  view; good enough to play from on a tablet/phone on a music stand.
- Works equally on desktop (research/set-building) and tablet/phone (playing).
- Single user to start, but nothing that blocks multi-user or public later.

## Non-goals (v1)

- Natural-language search (planned as a later phase; design leaves room for it).
- Optical music recognition / MusicXML / playback / transposition.
- iCloud, Dropbox, OneDrive (storage layer is pluggable; Drive only in v1).
- Sharing tunes or books between users.
- Offline mode / native mobile apps.

## Anti-goals

- Our servers retaining copies of scans or split files beyond transient processing.
- A silently wrong index (bad AI output going in with no chance to review).
- Design that hard-codes a single user or a single storage provider.

## Approaches considered

1. **AI vision model reads pages (chosen).** Normalize each page image, send to a
   Claude vision model with a structured-output schema; it returns book identity
   hints, tune regions (bounding boxes), continuation flags, and metadata. Handles
   messy phone photos and varied pipe-book layouts. Costs a few cents per page;
   mitigated by the review step.
2. Classic OCR (Tesseract) + OpenCV staff detection + layout heuristics. Cheap per
   page but brittle on photos and varied layouts; can't infer tune type/parts well.
3. Full optical music recognition to MusicXML. Existing OMR tools fail badly on
   bagpipe gracenote notation; too unreliable as the core.

Graham picked approach 1.

## Decisions made with Graham

- Audience: Graham only at first; architect for multi-user/public from day one.
- Usage: desktop and tablet/phone equally.
- Input: mix of decent scans and phone photos.
- Storage: Google Drive first; pluggable for others.
- Extraction: AI vision (Claude).
- Existing scans already live in Google Drive: primary ingest is **picking existing
  Drive files** (Google Picker); browser upload remains for new phone photos.
- v1 runs **locally** (Docker Compose; reachable on home Wi-Fi at most). Hosting is a
  later phase, but nothing in v1 should assume localhost (config via env, real
  OAuth redirect config, HTTPS-ready).
- Scale: **1,000-5,000 pages**. Cost controls are in scope: Message Batches API for
  bulk processing, cheaper first-pass model, escalate only unclear pages, per-job
  cost estimate shown before processing and a configurable budget cap.
- Same tune in several books is **grouped as one tune** ("in 5 books"), expandable to
  each book's setting. Requires a tune-identity layer from day one.

- Tunes don't require a book: partial-book scans and loose sheets (not from any
  book) are first-class.

## Sources: books, partial books, loose sheets (builder's calls)
- The unit of upload is an **import** (one or more files), not a book. Book
  attribution is decided **per page**, so one batch of photos can contain pages from
  several books plus loose sheets; the pipeline groups them and review corrects.
- Each page is attributed to one of:
  - **a book** (existing or newly created record). A book record lists only the
    pages you actually have; it's marked *partial* when printed page numbers,
    an index page, or the AI's identification suggest pages are missing ("you have
    pp. 34-36 of Scots Guards Vol. 1"). Uploading more of that book later fills it in.
  - **no book (loose sheet)**: optional free-text provenance (e.g. "handwritten,
    from P/M's folder", "band set 2025") and optional user-defined tags.
- Book identification for partial scans relies on running headers/footers, page
  numbers, typography, and matching against the user's existing books; when unsure,
  the page defaults to "unknown book" and review asks the user to pick an existing
  book, create one, or mark it loose.
- Search and the tune view treat all three the same; "book" is just an optional
  facet (filter: any book / a specific book / loose sheets only). Result rows show
  "Scots Guards Vol. 1, p. 35", "Scots Guards Vol. 1, p. 35 (partial copy)" or
  "Loose sheet - <provenance>".
- Drive layout: book pages/tunes under `Books/<Book Title>/...`; loose sheets under
  `Loose Sheets/<import date or provenance>/...`.

## Decided after testing on real pages
- **Number of parts is entered by a person, not detected.** Automatic counting was
  unreliable; title, composer and tune type matter more and read well. The field and
  its search filter stay. It starts empty, is edited in review, and a person's
  value must never be overwritten by reprocessing. This replaces "parts count" in
  page analysis below.

## Calls made by the builder after review
- Unreviewed tunes **are searchable**, shown with an "unreviewed" badge and a filter
  to hide them. An import is usable immediately; nothing wrong is hidden.
- Piobaireachd "parts" = ground + variations count; stored alongside tune type so
  filters stay meaningful.

## Builder's calls (proposed, correctable)

### Stack
- **Backend:** Python 3.13, FastAPI, SQLAlchemy 2 + Alembic, Pydantic. Python because
  the image pipeline (pypdfium2, OpenCV, Pillow, pillow-heif) is best there.
- **DB:** Postgres 17. Full-text search (`tsvector`) plus `pg_trgm` for fuzzy titles.
  Every table carries `user_id`; all queries scoped by user.
- **Jobs:** Procrastinate (Postgres-backed queue) - no Redis. Pipeline is a chain of
  idempotent, resumable steps per page so a failure on page 47 doesn't redo 1-46.
- **AI:** Anthropic Python SDK, Claude vision with tool/structured output. Model is
  configurable (default Sonnet 5.5; escalate low-confidence pages to Opus 5.5).
  Confirm current model ids/pricing via the claude-api skill at implementation time.
- **Frontend:** React + TypeScript + Vite, TanStack Query/Router, responsive layout.
- **Auth:** Sign in with Google (OIDC). User identity is separate from storage
  connections (`storage_connections` table) so a future Dropbox user can sign in
  another way.
- **Local dev:** Docker Compose (postgres, api, worker, web). Hosting decided later.
- **Repo layout:** monorepo - `backend/`, `frontend/`, `docker-compose.yml`, `docs/`.

### Storage
- `StorageProvider` interface (put, get/stream, delete, ensure_folder); `GoogleDriveProvider`
  is the only v1 implementation. OAuth tokens encrypted at rest.
- Drive scope `drive.file` plus **Google Picker**: the app sees only files it created
  or that the user explicitly picked (avoids restricted-scope verification if it ever
  goes public). Picked source files are **read in place** and never copied or moved;
  only derived files (pages, tunes) are written to the app folder.
- Drive layout under `Bagpipe Music Browser/`: `Uploads/` (browser uploads only),
  `Books/<Book Title>/pages/NNN.jpg` + `.../tunes/NNN - <Title>.pdf`, and
  `Loose Sheets/<import>/pages/...` + `.../tunes/...`. Files move if review
  reassigns a page.
- Uploads land in a temp dir on the server for processing and are deleted once
  written to Drive. Viewing streams from Drive through the API with the user's
  token (`Cache-Control: private`), no server-side persistence.

### Pipeline (per import)
0. **Estimate:** count pages, show estimated cost; user confirms (respects budget cap).
1. **Ingest:** fetch source from Drive (picked file) or temp upload; PDF -> render
   pages (pypdfium2, not PyMuPDF, whose AGPL license would constrain a public service; ~200-300 dpi); images -> decode (incl. HEIC).
2. **Normalize:** OpenCV deskew/perspective-correct, crop margins, contrast/white
   balance. Store normalized page image to Drive.
3. **Page analysis (Claude):** per page, return: printed page number, page kind
   (cover/title/index/music/other), book identity hints, list of tune regions with
   bbox, title, composer/arranger, tune type, time signature, parts count,
   `continues_from_previous` / `continues_on_next`, per-field confidence.
4. **Book identification (per page):** aggregate hints from cover/title/index
   pages, running headers, page numbers; group pages into books; match against the
   user's existing books to append rather than duplicate; pages with no book
   evidence become loose sheets or "unknown book" for review; flag partial books.
   Printed index pages, when present, cross-check tune titles/page numbers.
5. **Assemble tunes:** stitch continuation regions across pages into tune segments.
6. **Split:** crop each segment, build per-tune PDF (multi-page tunes concatenated),
   write to Drive.
7. **Link identities:** match each tune to an existing `tune_identity` (normalized
   title + trigram similarity + composer/type agreement). Confident matches link
   automatically; ambiguous ones are proposed in review (confirm/merge/split).
8. **Mark for review:** import status `needs_review`; low-confidence fields and
   unknown-book pages flagged.

Page analysis runs through the Message Batches API for bulk jobs (roughly half the
cost, async), with a cheaper first-pass model; only pages with low confidence are
re-run on the stronger model. Each job tracks tokens and cost.

### Data model (sketch)
`users`, `storage_connections`, `imports` (status, cost, created_at),
`source_files` (import_id, drive_file_id, picked vs uploaded),
`books` (title, editor, volume, is_partial, known page range),
`pages` (import_id, source_file_id, **nullable book_id**, seq, printed_page_no,
kind, provenance, tags, drive_file_id, w/h) - `book_id` null = loose sheet,
`attribution` = book / loose / unknown,
`tune_identities` (user_id, canonical title, alt titles, composer, tune_type -
the grouping unit search returns),
`tunes` = one setting from one source (nullable book_id, tune_identity_id, title, alt_titles, composer, arranger, tune_type, time_signature,
parts, confidence, reviewed, drive_file_id, search tsvector),
`tune_segments` (tune_id, page_id, order, bbox), `jobs`/progress.
Tune types: enum covering pipe music (march, retreat march, strathspey, reel, jig,
hornpipe, slow air, piobaireachd, waltz, polka, other...), extendable.

### UI
- **Library/search:** search bar + filter chips (type, time sig, parts, composer,
  source: any / specific book / loose sheets, reviewed); one result per tune
  identity ("in 3 sources"), expandable to each setting with type, time sig, parts,
  and "Book, p. N", "Book, p. N (partial copy)" or "Loose sheet - provenance".
  Responsive.
- **Add music:** "Pick from Google Drive" (primary) or drag/drop / file picker
  (multi-image); optional hint (whole book / pages from a book / loose sheets /
  let the app work it out); cost estimate + confirm; live progress per page.
- **Library:** books (with partial badge and which pages you have) and loose sheets.
- **Review:** page image with tune boxes overlaid (drag to adjust), side panel to edit
  metadata and page attribution (pick book / new book / loose + provenance),
  approve import. Low-confidence fields highlighted. Proposed tune-identity
  matches shown for confirm/merge/split. Bulk-approve for high-confidence tunes.
- **Tune view:** full page with tune highlighted, toggle to crop view; swipe/arrow to
  next page for multi-page tunes; "stand mode" (full screen, wake lock, large render).

### Later phases (designed for, not built in v1)
- Natural-language search: Claude translates query -> structured filter JSON fed to
  the same search endpoint.
- Hosted deployment (HTTPS, managed Postgres) so phones work away from home.
- Dropbox/OneDrive providers; invite-only multi-user; public sign-up with usage limits.
- Set lists / favourites; offline PWA.

## Testing / verification
- Unit tests per pipeline step; Claude calls mocked with recorded responses.
- A golden set of real pages from Graham's books (scans + photos) with hand-labelled
  expected tunes -> accuracy eval script run on demand against the live model.
- Playwright end-to-end: sign in (test Google account or stubbed OAuth), upload a
  sample book, wait for processing, review, search, open tune view on desktop and
  mobile viewports; screenshot checks.
- Lint/typecheck: ruff + mypy (backend), eslint + tsc (frontend), in CI.
