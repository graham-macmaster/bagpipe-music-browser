/** Everything about the current view lives in the address. */
export interface AppSearch {
  q?: string;
  type?: string;
  time?: string;
  composer?: string;
  parts?: number;
  book?: string; // a book's id, or "loose"
  checked?: boolean;
  tune?: number;
  stand?: boolean;
  drive?: "connected" | "failed"; // how connecting Google Drive went
  view?: "add" | "flagged" | "review" | "books" | "lists"; // another screen, in place of a tune
  proposal?: number; // the new reading being reviewed
  open?: string; // the book being read
  page?: number; // of that book
  list?: number; // the list being read
}

export const PAGE_SIZE = 50;
const MAX_ID = 2 ** 31 - 1;

const text = (value: unknown) =>
  (typeof value === "string" && value !== "") || typeof value === "number"
    ? String(value).slice(0, 200)
    : undefined;

const whole = (value: unknown, max: number) =>
  typeof value === "number" && Number.isInteger(value) && value >= 1 && value <= max
    ? value
    : undefined;

export const bookId = (value: unknown) =>
  typeof value === "string" && /^[0-9a-f]{64}$/.test(value) ? value : undefined;

/** Keeps only usable values, since an address can be typed or out of date. */
export function parseSearch(raw: Record<string, unknown>): AppSearch {
  const found: AppSearch = {
    q: text(raw.q),
    type: text(raw.type),
    time: text(raw.time),
    composer: text(raw.composer),
    parts: whole(raw.parts, 40),
    book: raw.book === "loose" ? "loose" : bookId(raw.book),
    checked: typeof raw.checked === "boolean" ? raw.checked : undefined,
    tune: whole(raw.tune, MAX_ID),
    stand: raw.stand === true ? true : undefined,
    drive: raw.drive === "connected" || raw.drive === "failed" ? raw.drive : undefined,
    view: ["add", "flagged", "review", "books", "lists"].find((view) => view === raw.view) as AppSearch["view"],
    proposal: whole(raw.proposal, MAX_ID),
    open: bookId(raw.open),
    page: whole(raw.page, MAX_ID),
    list: whole(raw.list, MAX_ID),
  };
  return Object.fromEntries(Object.entries(found).filter(([, value]) => value !== undefined));
}

export function toQuery(search: AppSearch, offset: number): URLSearchParams {
  const query = new URLSearchParams();
  const set = (name: string, value: string | number | boolean | undefined) => {
    if (value !== undefined) query.set(name, String(value));
  };
  set("q", search.q);
  set("tune_type", search.type);
  set("time_signature", search.time);
  set("composer_exact", search.composer);
  set("parts", search.parts);
  if (search.book === "loose") set("source", "loose");
  else set("book_id", search.book);
  set("reviewed", search.checked);
  set("limit", PAGE_SIZE);
  set("offset", offset);
  return query;
}

/** The part of the address that decides which tunes are listed. */
export function onlyFilters(search: AppSearch): AppSearch {
  const filters = { ...search };
  delete filters.tune;
  delete filters.stand;
  delete filters.drive;
  delete filters.view;
  delete filters.proposal;
  delete filters.open;
  delete filters.page;
  return filters;
}
