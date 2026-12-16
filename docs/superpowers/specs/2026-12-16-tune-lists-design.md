# Tune lists

## Intent

Graham wants to collect tunes into named lists. The main case is building
a competition MSR or medley, where order matters. The same feature covers
looser piles such as "4-parted jigs I like", "gloomy slow airs" and
"medley openers", and a plain "favorites".

## Goals

- A tune can be in any number of lists.
- A list is an ordered sequence that can be reordered.
- Lists are a separate view, reached like Books, not a search filter.
- Favorites is just a list, with a one-tap star as a shortcut.

## Non-goals

- Sharing, exporting, or printing a list as one PDF (the obvious next step
  for competition medleys, but not now).
- Unordered lists. A later "shuffle" option will drop the ordering of any
  list, so every list is stored as a sequence from the start.
- Repeating the same tune twice in one list.

## Anti-goals

- No second kind of list, and no ordered/unordered flag. Lists must not
  need a decision at creation beyond a name.

## Approaches considered

- A. One kind of list, always ordered. **Chosen.**
- B. A per-list "ordered" flag: a second display mode now, for a case
  that shuffle will cover later.
- C. Separate sets and collections: two tables and screens for one idea.

## Design

All of this is my call except where stated above.

**Data.** Migration 0011 adds `lists` (id, user_id, name, created_at;
name unique per user) and `list_tunes` (list_id, tune_id, position;
unique on list and tune; both foreign keys cascade on delete, so a
deleted tune or list leaves no stray rows). Every row belongs to a user,
like the rest of the library.

**API.** Under the existing authenticated API: list the lists (with tune
counts), create, rename and delete a list, read one list's tunes in
order, add a tune, remove a tune, and move a tune to a new position.
Also, for one tune, which lists it is in, to drive the checkboxes.

**Favorites.** A list named "Favorites", created on first use of the
star. It is a normal list: renamable and deletable. The star finds that
list by name: it is filled when the tune is in it, and tapping toggles
membership. If the list has been renamed or deleted, the next tap makes
a new "Favorites".

**UI.**
- A "Lists" header button beside Books, using `view=lists` in the search
  params, with the same back-to-results behavior.
- The lists screen shows each list with its tune count and a "New list"
  action. Opening one shows its tunes numbered, each opening in the
  tune pane, with up/down buttons to reorder, a remove button, and
  rename and delete for the list (delete asks first).
- The tune pane gets a star (Favorites) and an "Add to list" control: a
  checkbox per list, plus "New list...".
- A new tune is added at the end of a list.

**Testing.** Backend tests for the library functions and API (ordering,
move, duplicates rejected, cascade, per-user isolation). Frontend
component tests alongside the existing ones, and a Playwright spec
modeled on `books.spec.ts`: star a tune, build a list, reorder it,
reload, and see it persisted.

## Left to the builder

Exact endpoint paths and names, whether reordering also gets drag
support (up/down buttons are the baseline), and visual styling, which
should follow the Books screens.
