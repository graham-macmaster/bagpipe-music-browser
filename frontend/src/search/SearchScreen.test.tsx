import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Result, Setting } from "../api/types";
import { createAppRouter } from "../router";
import { type Handler, json, stubApi } from "../test/server";

function setting(id: number, extra: Partial<Setting> = {}): Setting {
  return {
    id,
    identity_id: id,
    title: `Tune ${id}`,
    alt_titles: [],
    composer: null,
    arranger: null,
    tune_type: "reel",
    time_signature: "2/2",
    parts: null,
    reviewed: true,
    flags: [],
    source: "Loose sheet",
    book: null,
    ...extra,
  };
}

function result(id: number, title: string, settings = [setting(id)], count?: number): Result {
  return {
    identity_id: id,
    title,
    composer: "Ann Gray",
    tune_type: "reel",
    setting_count: count ?? settings.length,
    settings,
  };
}

function stub(search: Handler) {
  return stubApi({
    "GET /api/search": search,
    "GET /api/facets": () =>
      json({ composers: ["Ann Gray"], tune_types: ["slow_air"], time_signatures: [], parts: [4] }),
    "GET /api/books": () => json([{ id: "a".repeat(64), name: "Guards", pages: 12, tunes: 3 }]),
  });
}

function show(address = "/") {
  const router = createAppRouter(createMemoryHistory({ initialEntries: [address] }));
  const queries = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queries}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

const found = (...results: Result[]) => () => json({ total: results.length, results });

describe("search screen", () => {
  it("lists tunes with source or source count and the unreviewed mark", async () => {
    stub(
      found(
        result(1, "Foxhunter", [setting(1, { source: "Guards, p. 4" })]),
        result(2, "Ferryman", [setting(2, { reviewed: false }), setting(3)]),
      ),
    );
    show();
    const first = await screen.findByRole("button", { name: /Foxhunter/ });
    expect(first).toHaveTextContent("Reel, 2/2, Ann Gray");
    expect(first).toHaveTextContent("Guards, p. 4");
    expect(first).not.toHaveTextContent("unreviewed");
    const second = screen.getByRole("button", { name: /Ferryman/ });
    expect(second).toHaveTextContent("in 2 sources");
    expect(second).toHaveTextContent("unreviewed");
  });

  it("searches after typing stops and keeps the words in the address", async () => {
    const calls = stub(found(result(1, "Foxhunter")));
    const router = show();
    await userEvent.type(await screen.findByRole("searchbox"), "fox hunt");
    await waitFor(() => expect(router.state.location.search).toEqual({ q: "fox hunt" }));
    const asked = calls
      .filter((c) => c.url.pathname === "/api/search")
      .map((c) => c.url.searchParams.get("q"));
    expect(asked).toEqual([null, "fox hunt"]);
    expect(screen.getByRole("searchbox")).toHaveValue("fox hunt");
  });

  it("filters come from facets and books, including loose sheets", async () => {
    const calls = stub(found(result(1, "Foxhunter")));
    const router = show();
    await screen.findByRole("option", { name: "Slow air" });
    await userEvent.selectOptions(screen.getByLabelText("Type"), "slow_air");
    await userEvent.selectOptions(screen.getByLabelText("Book"), "Guards");
    await waitFor(() =>
      expect(router.state.location.search).toEqual({ type: "slow_air", book: "a".repeat(64) }),
    );
    await userEvent.selectOptions(screen.getByLabelText("Book"), "Loose sheets only");
    await waitFor(() =>
      expect(calls.at(-1)?.url.searchParams.get("source")).toBe("loose"),
    );
    expect(screen.getByRole("button", { name: "Filters (2)" })).toBeInTheDocument();
  });

  it("opens a tune and marks its row", async () => {
    stub(found(result(1, "Foxhunter")));
    const router = show();
    const row = await screen.findByRole("button", { name: /Foxhunter/ });
    await userEvent.click(row);
    await waitFor(() => expect(router.state.location.search).toEqual({ tune: 1 }));
    expect(row).toHaveAttribute("aria-current", "true");
  });

  it("tells an empty library how to add music", async () => {
    stub(found());
    show();
    expect(await screen.findByText(/uv run bagpipe load <folder>/)).toBeInTheDocument();
  });

  it("offers to clear filters that match nothing", async () => {
    stub((url) =>
      url.searchParams.has("q")
        ? json({ total: 0, results: [] })
        : json({ total: 1, results: [result(1, "Foxhunter")] }),
    );
    const router = show("/?q=zzz");
    expect(await screen.findByText("No tunes match")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(await screen.findByRole("button", { name: /Foxhunter/ })).toBeInTheDocument();
    expect(router.state.location.search).toEqual({});
    expect(screen.getByRole("searchbox")).toHaveValue("");
  });

  it("loads more rows", async () => {
    stub((url) => {
      const offset = Number(url.searchParams.get("offset"));
      return json({ total: 2, results: [result(offset + 1, `Number ${offset + 1}`)] });
    });
    show();
    await userEvent.click(await screen.findByRole("button", { name: "More" }));
    const list = screen.getByRole("list");
    await waitFor(() => expect(within(list).getAllByRole("button")).toHaveLength(2));
    expect(screen.queryByRole("button", { name: "More" })).toBeNull();
  });

  it("says why a search failed and tries again", async () => {
    let broken = true;
    stub(() =>
      broken
        ? json({ detail: "the database is resting" }, 500)
        : json({ total: 1, results: [result(1, "Foxhunter")] }),
    );
    show();
    expect(await screen.findByRole("alert")).toHaveTextContent("the database is resting");
    broken = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("button", { name: /Foxhunter/ })).toBeInTheDocument();
  });
});
