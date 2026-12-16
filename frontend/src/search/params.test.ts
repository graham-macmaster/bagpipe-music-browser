import { describe, expect, it } from "vitest";

import { parseSearch, toQuery } from "./params";

describe("search parameters", () => {
  it("parseSearch drops junk", () => {
    const junk = { parts: "abc", book: -1, tune: 1e99, checked: "yes", stand: 1, q: {}, x: 1 };
    expect(parseSearch(junk)).toEqual({});
    expect(parseSearch({ parts: 41, book: "x", tune: 1.5, q: "", type: "" })).toEqual({});
  });

  it("parseSearch keeps good values, and numbers typed as words", () => {
    expect(
      parseSearch({ q: 6, time: "6/8", parts: 4, book: "loose", checked: false, tune: 3 }),
    ).toEqual({ q: "6", time: "6/8", parts: 4, book: "loose", checked: false, tune: 3 });
    const book = "a".repeat(64);
    expect(parseSearch({ book, stand: true })).toEqual({ book, stand: true });
    expect(parseSearch({ book: 2 })).toEqual({});
  });

  it("parseSearch keeps the lists view and a list, and drops a bad list", () => {
    expect(parseSearch({ view: "lists", list: 3 })).toEqual({ view: "lists", list: 3 });
    expect(parseSearch({ view: "lists", list: "x" })).toEqual({ view: "lists" });
    expect(parseSearch({ list: 0 })).toEqual({});
  });

  it("toQuery maps each filter", () => {
    const query = toQuery(
      {
        q: "fox",
        type: "reel",
        time: "2/2",
        composer: "Ann Gray",
        parts: 4,
        book: "7",
        checked: false,
        tune: 9,
        stand: true,
      },
      50,
    );
    expect(Object.fromEntries(query)).toEqual({
      q: "fox",
      tune_type: "reel",
      time_signature: "2/2",
      composer_exact: "Ann Gray",
      parts: "4",
      book_id: "7",
      reviewed: "false",
      limit: "50",
      offset: "50",
    });
    expect(toQuery({ book: "loose" }, 0).get("source")).toBe("loose");
  });
});
