# Stage 2: add music from Google Drive, and read pages again

Date: 2026-12-03. Extends `2026-12-03-google-drive-design.md` (the "Drive design");
where they differ about this stage, this document wins.

## Intent

Add music from the app instead of the command line, and make it safe to import a
real collection before knowing how well it will be read: add in small batches,
mark what is wrong, and read those pages again once the method improves, without
losing corrections or being made worse off.

## Goals

- Choose PDFs or images in Google Drive, see pages and estimated cost, confirm.
- Read in the background with progress; survive closed tabs, sleep and restarts.
- Record which version of the reading method read each page.
- Flag a tune as wrong, with an optional note.
- Read chosen pages again, compare, and accept or discard page by page.

## Non-goals

Uploading from the computer (stage 3); moving boxes, splitting or merging tunes or
moving pages between books by hand; removing an added file or book; the app
learning from corrections by itself; picking whole folders; adding, spending or
reviewing from a phone.

## Anti-goals

- Spending without a confirmation, or past the limit shown with it.
- Paying twice for the same page read by the same method.
- A re-read changing anything before it is accepted.
- Overwriting or silently dropping a person's edit.
- Changing, moving or deleting anything in Drive the app did not create.

## Constraints

Those of the Drive design, plus:

- Starting work, spending, accepting and discarding are possible only on the
  computer. Flagging works on every device.
- `bagpipe serve` needs Claude credentials to read; without them it says so before
  anything is confirmed, and the rest of the app works.
- Results already paid for are kept durably (not only in a cache or temporary
  folder), and are included in the backup.
- `bagpipe extract` and `load` keep working.

## Approaches

Running the background work (chosen: B).

- A. Our own job table and worker inside `bagpipe serve`. No new dependency, but
  crash recovery, retries and double-claiming are ours to get right.
- B. Procrastinate (Postgres-backed queue), its worker run inside `bagpipe serve`.
  Handles much of A's list and can run as separate workers if hosted. Costs a
  dependency with its own database tables.
- C. A separate worker the user starts. Simpler app; nothing happens if forgotten.

What a re-read does (chosen: show first). Applying at once is simpler, but could
replace a good reading with a worse one that was paid for.

## Behaviour

### Adding

1. "Add music" opens Google's picker; several PDF, JPEG, PNG or HEIC files.
2. The app fetches them (free) and shows, per file: pages, whether it was already
   added (skipped), and what it is (whole book, let the app work it out, loose
   sheets).
3. It shows total estimated cost, whether this will run now or as a slower batch,
   and a spending limit that can be changed. Nothing is spent before "Add".
4. A copy of each file goes to `Sources/`.

Each file is one job. Books and tunes running over pages are worked out within a
file; a tune split across two files is not joined.

### Progress

Each file shows waiting, reading (pages done of total), waiting for the batch,
done (number of tunes), failed or paused, with the reason, and can be stopped.
Pages already paid for are never read again on resume. Failed pages are listed and
can be retried alone. Drive full, sign-in lapsed, limit reached or a service
unavailable pauses the job; it can be resumed. Tunes appear in search as ready,
marked unreviewed.

The computer must be awake with `serve` running to send and collect work. A batch
already sent carries on without it.

### Flagging

"This is wrong" on a tune, with an optional note; it can be taken back. A list of
flagged pages shows the notes.

### Reading again

- Choose flagged pages, a book or a file, or pages read by an older method. Pages
  that share a tune are taken together. Cost is shown and confirmed as for adding.
- A page the current method has already read is not offered at a price again.
- Results wait, however long, until accepted or discarded. Until then search and
  tune views are unchanged.
- For each page (or group sharing a tune) show the page with old and new boxes and
  what differs: tunes added, removed, retitled, retyped. "No change" results are
  marked read by the new version without asking.
- Accept: apply the new reading. Fields a person entered stay. A tune the person
  had edited or checked that the new reading does not contain is listed, to keep
  (default) or remove.
- Discard: nothing changes, and the paid result is remembered.
- Accepting clears the page's flags; discarding leaves them.

## Left to the builder

Data model, job and retry design, how a comparison is laid out, how old and new
tunes are matched, where work files live while a job runs.

## Calls made by the builder (correctable)

- Batch mode (about half price, may take hours) above 20 pages; below that, read
  immediately. The default spending limit is $10 per confirmation.
- A "version" covers the instructions, models and page preparation. Pages loaded
  before this stage count as an older version.
- Re-reading uses the source copy in Drive; a page without one says it must be
  added again.
- Stopping a batch cancels what is not yet processed; what was processed is still
  charged and is kept.
- One re-read of a page can be pending at a time.

## Real cost check

2026-12-03: a 69-page book read as a batch cost $0.581 (average $0.0084 a page,
highest $0.0094, no second passes) against an estimate of $2.13. The estimate now
assumes 5000 input and 800 output tokens a page and a second pass for 1 page in
20, which gives $0.68 for the same book. It rests on one clean book: pages that
are dense or poorly scanned will cost more. The immediate (not batch) case has
not been checked with real money.
