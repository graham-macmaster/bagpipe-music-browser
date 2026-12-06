# Browsing books

Date: 2026-12-05. Adds to the web UI design.

## Intent

Leaf through a book to find something to play, as with the book off the shelf:
see the printed pages, not a list of titles, and open a tune that catches the
eye. Today a book is only a label on a tune and a filter.

## Goals

- A list of books; each opens to its pages as printed, in order.
- Move to the next or previous page, jump to a page, or go to a random one.
- Open any tune on the page, and come back to the same page.
- Rename a book.

## Non-goals

Contents lists, "surprise me" across the library, merging or splitting books,
moving tunes or pages, remembering where you were between visits, uploading.

## Anti-goals

- A page of a book missing from it or out of order.
- Anything that reads pages with Claude again, or costs money.
- Losing a name the user typed, through a re-read, backup or restore.
- Disturbing reading jobs.

## What the library holds (2026-12-05)

49 PDFs of 10 pages or more hold 3,049 of 3,063 pages. The app's own book
records, built page by page, split 18 of those PDFs into as many as 7 records
and leave 686 of their pages in none. The user confirms each long PDF is one
book.

## Approaches

For what browsing looks like (chosen: A).

- A. Flip through full pages. Closest to the real book.
- B. A contents list in page order. Quicker to build; no music until tapped.
- C. A random tune on request. Variety, but not browsing a book.

For what a book is (chosen: the file).

- The file: every page, already in order, nothing to tidy. A PDF holding
  several books would show as one.
- The app's book records, with merging by hand: handles such PDFs, but means
  much manual work and still misses pages in no record.

## Behaviour

- "Books" is reached from the main screen and lists books by name, with page
  and tune counts.
- A book shows one whole page at a time: swipe, arrow keys or buttons to turn;
  "page N of M" with a way to jump; "random page".
- Tapping a tune on a page opens its tune view; going back returns to that page.
- A tune view offers "open in book" at the page where the tune starts.
- The next page is fetched ahead. A page that cannot be fetched says why and
  does not stop page turning.
- Works on computer, tablet and phone, in light and dark. The address holds the
  book and page, so reload and back behave.

## Calls made by the builder (correctable)

- A book is a PDF of 10 pages or more. Shorter files are not listed; their tunes
  are still found by search. A short scan of part of a book will not appear.
- The first name is the title most often read from its pages, else the file
  name. Two books may share a name. Renaming works on any signed-in device, as
  editing a tune does.
- These books replace the old records everywhere a book is shown or chosen:
  search results, the book filter, tune views and "read again". Otherwise the
  filter would list 84 things and the Books screen 49. A tune in a short file
  shows as a loose sheet.
- "Page N" is the position in the PDF; the printed number is shown beside it
  when known.
- "Random page" picks only pages with at least one tune.
- Editor, volume and "partial copy" are no longer shown, being unreliable per
  record.

## Left to the builder

Data model and migration, page layout, how far ahead to fetch.
