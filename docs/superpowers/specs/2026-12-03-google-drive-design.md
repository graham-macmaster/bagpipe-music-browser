# Google Drive: add music from the app, keep files in your own storage

Date: 2026-12-03. Extends `2026-12-03-bagpipe-music-browser-design.md` (the "main
design") and `2026-12-03-web-ui-design.md`; where they differ about this phase,
this document wins.

## Intent

Add music from the web app instead of the command line, and keep the music in the
user's own Google Drive, so that nothing we might one day host holds copies of
copyrighted books. One user today, running the app on their Mac; nothing here may
make it hard to add friends or host it later.

The collection: books as one PDF each, some PDFs holding band sets (medleys,
MSRs), and single PDFs and images of loose tunes. Picking files one at a time is
acceptable.

## Goals

- Connect a Google Drive once, from the computer.
- Add music by choosing files in Drive or uploading from the computer, see the
  estimated cost, confirm, and watch progress.
- Keep a copy of every source, plus page images and tune PDFs, in the user's Drive.
- Browse and play from phones and tablets as now.
- Not lose edits: back up the library's details to Drive.
- Move the existing library into Drive without paying to read it again.

## Non-goals

Moving tune boxes, reassigning pages to books, or accepting "same tune?"
suggestions on screen; Sign in with Google as the app's login (the passcode stays);
picking whole folders; other storage providers; hosting; HTTPS; connecting or
adding music from a phone.

## Anti-goals

- Changing, moving or deleting anything in Drive that the app did not create.
- Spending money without a confirmation, or past the limit.
- Paying twice to read the same page.
- A design that could not turn server-side copies off when hosted for others.

## Approaches

**Reaching Drive** (chosen: A).
- A. The app connects to Drive through Google's API and file picker. Needs a Google
  Cloud project, a stored sign-in and a job queue. Carries over to hosting and
  other users.
- B. Use the folder synced by the Google Drive desktop app. Far less work, but only
  works on a computer with that folder, and A would be needed later anyway.
- Rejected: Drive access only in the browser. Phones cannot sign in over home
  Wi-Fi, and work would stop when the tab closed.

**Sources** (chosen: copy everything). Reading picked files in place saves Drive
space but depends on files the app does not control. Copying makes the library
self-contained. The user has the space.

## Constraints

- Drive permission `drive.file` only: the app sees files the user picks and files
  it creates. Never ask for access to the whole Drive.
- Google sign-in happens on the computer at a `localhost` address.
- The stored Drive sign-in is encrypted at rest and never sent to the browser,
  apart from the short-lived access token the file picker needs, and never to a
  device other than the computer.
- Storage sits behind a provider interface (main design); Google Drive is the only
  provider. Local output folders from `bagpipe extract` and `load` keep working.
- Every query stays scoped by user. Unexpected `Host` refused; no CORS; with
  `--lan`, the passcode covers every new route.
- A number of parts or other value a person entered is never overwritten.
- No secrets, scans or anything derived from them in the repository. Automated
  tests never call the live Claude or Google APIs.

## Behaviour

### Connecting

"Connect Google Drive" on the computer; "Disconnect" removes the stored sign-in
and leaves Drive untouched. Other devices say to connect on the computer.

### Adding music

"Choose from Google Drive" or "Upload from this computer"; PDF, JPEG, PNG, HEIC;
several at once. Then: page count, estimated cost, and what they are (whole books,
let the app work it out, loose sheets). Nothing is spent before "Add". A spending
limit applies and can be set.

Each file shows waiting, progress, done (with the number of tunes), failed or
paused, and can be stopped. The tab can be closed. After sleep or restart work
resumes without reading finished pages again. Tunes appear in search as they are
ready, marked unreviewed. A file already added is recognised and skipped.

Large jobs use Claude's batch mode (about half price, may take hours; accepted).
Small ones run immediately.

### In Drive

    Bagpipe Music Browser/
      Sources/        a copy of every file added
      Books/<title>/  pages/ and tunes/
      Loose Sheets/   pages/ and tunes/
      Unknown/        pages/ and tunes/
      Backups/

Files are remembered by Drive ID, so the user may rename or move them.

### Viewing

Screens look as now. The server fetches pages and PDFs from Drive and keeps a
size-limited cache of what has been viewed, which a setting can turn off (it must
be off when hosted for other people). Cached pages show without an internet
connection.

### Backup

After changes, the library's details (not the music, passcode or Drive sign-in)
are saved to `Backups/`. A command restores them into an empty library.

### Problems

- Drive sign-in lapsed or revoked: say so, offer to reconnect; search still works.
- A page image or tune PDF is missing: say which; offer to rebuild from the source
  copy at no reading cost.
- A source copy is also missing: say so; the file must be added again.
- A page cannot be read: the rest continues; failed pages are listed and can be
  retried alone.
- Drive full, spending limit reached, or Claude or Google unavailable: the job
  pauses, says why and can be resumed.

### Existing library

Its page images and tune PDFs, and any sources still on disk, are uploaded to
Drive, keeping every edit. No pages are read again. A missing source is reported
and does not block the rest.

## Stages

Each is usable by itself and gets its own plan.

1. Connect Drive; Drive-backed storage and viewing with the cache; move the
   existing library; backup and restore.
2. Choose files from Drive; background reading with cost, progress and retry.
   Also record which version of the reading method read each page, and offer
   "read these pages again" with the cost shown first, keeping a person's edits.
3. Upload from the computer.

## Left to the builder

Job queue and how its worker runs (proposed: Procrastinate, started by `bagpipe
serve`), data model and migrations, backup format, cache size, what counts as a
large job, default spending limit, screen layout.

## Calls made by the builder (correctable)

- The user creates their own Google Cloud project; the app reads its client ID,
  secret and API key from local configuration, and the README gives the steps.
- Renaming a tune in the app does not rename its file in Drive.
- Adding more pages of a known book adds to that book, as `load` does now.

## To prove early (not confirmed from Google's documentation)

Checked against real Google Drive on 2026-12-03:

- **Confirmed:** a `drive.file` app can still read a file it created after the user
  renames and moves it. (Not separately checked for a file the user picked.)
- **Confirmed:** the picker works from `http://localhost` with `drive.file`, and the
  picked file can be read.
- **Not checked:** whether a published ("In production") project keeps its sign-in.
  The project is staying in "Testing" for now, so sign-in expires every 7 days and
  the reconnect path covers it. Publishing needs a home page and privacy policy.
