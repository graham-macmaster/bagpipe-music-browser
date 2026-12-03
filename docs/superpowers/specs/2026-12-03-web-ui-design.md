# Web UI: browse, play from and correct the library

Date: 2026-12-03. Extends `2026-12-03-bagpipe-music-browser-design.md` (the "main
design"); where the two differ about this phase, this document wins.

## Intent

Make the library built by Phase 2 pleasant to use: find a tune across books, see
its sheet music, play from it on a tablet at a music stand, and fix details the
automatic reading got wrong. One user, running on their own computer, used from
that computer and from tablets and phones on the same home Wi-Fi. Computer and
touch devices matter equally.

This takes the main design's Phase 4 before Phase 3 (Google sign-in, Drive, job
queue), and brings forward basic metadata editing from Phase 5.

## Goals

- Search and filter, see results update while typing.
- See a tune's music: just the tune, or the whole page with the tune highlighted.
- A full-screen music-stand view with page turning.
- Edit a tune's details and mark it checked.
- Use from other devices at home, behind a passcode.

## Non-goals

Adding music from the browser; moving or resizing tune boxes; accepting or
dismissing "same tune?" suggestions or merging and splitting tunes; set lists and
favourites; natural-language search; offline use; access from outside the home
network; HTTPS.

## Anti-goals

- Anyone on the network reading or changing the library without the passcode.
- A blank or broken page when something is missing.
- Interface chrome competing with the sheet music.
- Losing a person's edit, or silently failing to save one.

## Screens

**Search (main screen).** Wide screens: results list on the left, selected tune on
the right. Narrow screens (phones): list and tune are separate screens, and going
back returns to the same search and scroll position.

- A search box; results update as the user types.
- Filters: type, time signature, composer, parts, book (including "loose sheets
  only"), checked or not. Facet values come from what is in the library.
- One row per tune, with type, time signature, composer and source, or "in N
  sources". Unchecked tunes carry a small "unreviewed" mark.
- Long result lists load more as needed.

**Tune pane.** Title, type, time signature, composer, parts ("not set" when
empty), and the source in the wording the API already returns. When there are
several sources, a switcher between them.

- Opens zoomed to just the tune. A toggle shows the whole page with the tune
  highlighted.
- A tune spanning several pages shows all of them in order.
- Buttons: Edit details, Open PDF (for printing or saving), Full screen.

**Edit details.** Replaces the heading and buttons while the music stays visible.
Fields: title, composer, type (list), time signature, parts (1 to 40 or empty),
"I have checked this tune". Save and Cancel. Only changed fields are sent. A
rejected or failed save keeps what was typed and says why.

**Music stand.** Only the music, scaled to the screen. Turn pages by swiping,
tapping a screen edge or arrow keys (so Bluetooth page-turner pedals work).
Controls fade after a few seconds and return on a tap. Try to keep the screen
awake; browsers may refuse this without a secure connection, in which case carry
on silently and mention auto-lock in the documentation.

**Passcode screen.** Shown when a device is not signed in.

## Behaviour

- **Starting.** `bagpipe serve` stays private to the computer. `bagpipe serve
  --lan` listens on the home network and prints the address to type on another
  device (such as `http://<computer-name>.local:8000`). The same command serves
  the app and the API.
- **Passcode.** Set from the command line. `--lan` refuses to start without one.
  When `--lan` is used, every device, this computer included, must enter it once;
  it then stays signed in for 90 days. Changing the passcode signs every device
  out. Repeated wrong guesses are slowed down.
- Without `--lan`, no passcode is asked for (my reading of "private as now": the
  computer's own use is unchanged from Phase 2).
- **Look.** Sheet music always black on white. Surroundings light or dark
  following the device. Touch targets large enough for fingers.
- **Empty library:** show the command that adds music.
- **Missing files** (folder moved or deleted): say so and how to fix it.
- **Server unreachable** (computer asleep): say so and allow retrying.

## Constraints

- Frontend: React, TypeScript, Vite, TanStack Query and Router (main design).
- Backend: the existing FastAPI app. Page images and PDFs keep being read from the
  output folders; nothing is copied or cached on the server.
- The connection is plain HTTP. State this in the documentation: someone on the
  same Wi-Fi could capture the passcode.
- Keep Phase 2's protections: refuse unexpected `Host` names (extended, with
  `--lan`, to this computer's own names and addresses), no CORS.
- The passcode is never stored in readable form. The signed-in cookie must not be
  readable by page scripts or sent by other sites.
- Every query stays scoped by user, so real accounts can replace the passcode
  later.
- No scans, or anything derived from them, in the repository, including test
  fixtures and screenshots.
- Lint, type checks and tests for the frontend in CI; end-to-end browser tests at
  computer and phone sizes with generated sample data.

## Approaches

**Showing a tune** (chosen: A).
- A. Page images cropped to the tune by its stored box. Same on every device, whole
  page view comes naturally. Limited to scan resolution; printing needs the PDF.
- B. The tune's PDF in the browser's viewer. Least work, but iPhone and iPad often
  show only the first page of an embedded PDF.
- C. A PDF library inside the app. Same sharpness as A, heavier, and the whole
  page view still needs A.

**Search layout** (chosen: B, "for now").
- A. One list with filters on top, tune opens full screen.
- B. List and sheet side by side, one screen at a time on phones.
- C. Sortable table with filters down the side; cramped on phones.

## Left to the builder

Component structure, styling details, exact breakpoints, the shape of any API
additions the screens need, how the built frontend is packaged and served, the
passcode and session mechanism within the rules above, and test tooling.

## Builder's calls after review (correctable)

- Page turning on the music stand stays within the current tune; each page is
  fitted whole to the screen.
- The source switcher shows every source of a tune, even when the filters matched
  only some of them.
- Choosing a composer from the list matches that name exactly.
- The on-screen crop gets the same padding and edge adjustment as the split PDF,
  so notes are not clipped.
- With `--lan`, the passcode covers every API route and the generated `/docs`
  pages, not only what the screens use.
