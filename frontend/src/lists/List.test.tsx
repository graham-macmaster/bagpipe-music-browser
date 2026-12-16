import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { ListDetail } from "../api/types";
import { showApp, stubLibrary } from "../test/app";
import { empty, json } from "../test/server";
import { tune } from "../test/tunes";

const medley: ListDetail = {
  id: 7,
  name: "Medley",
  tunes: [
    { id: 1, title: "Foxhunter", composer: "Ann Gray", tune_type: "reel" },
    { id: 2, title: "Bravo", composer: null, tune_type: null },
    { id: 3, title: "Charlie", composer: null, tune_type: "jig" },
  ],
};

// The library as it is now: what the last change left, as a refetch will find it.
let current: ListDetail = medley;
const answer = (next: ListDetail) => {
  current = next;
  return json(next);
};
const library = (more: Parameters<typeof stubLibrary>[1] = {}) => {
  current = medley;
  return stubLibrary([tune()], { "GET /api/lists/7": () => json(current), ...more });
};
const rows = () => within(screen.getByRole("main")).getAllByRole("listitem");
const press = (name: string | RegExp) => userEvent.click(screen.getByRole("button", { name }));

afterEach(() => vi.restoreAllMocks());

describe("one list", () => {
  it("shows its tunes in order, as a numbered list, with what they are", async () => {
    library();
    showApp("/?view=lists&list=7");
    await screen.findByRole("heading", { name: "Medley" });
    const items = rows();
    expect(items).toHaveLength(3);
    expect(items[0]!.parentElement?.tagName).toBe("OL"); // numbered by the list itself
    expect(items[0]).toHaveTextContent("Foxhunter");
    expect(items[0]).toHaveTextContent("Ann Gray");
    expect(items[0]).toHaveTextContent("Reel");
    expect(items[2]).toHaveTextContent("Charlie");
  });

  it("opens a tune, and comes back to the list from it", async () => {
    library();
    const { router } = showApp("/?view=lists&list=7");
    await userEvent.click(await screen.findByRole("button", { name: "Foxhunter" }));
    await screen.findByRole("heading", { name: "Foxhunter" });
    expect(router.state.location.search).toEqual({ list: 7, tune: 1 });
    await press("Back to the list");
    await screen.findByRole("heading", { name: "Medley" });
    expect(router.state.location.search).toEqual({ view: "lists", list: 7 });
  });

  it("comes back to the list from a tune opened straight from an address", async () => {
    library();
    const { router } = showApp("/?list=7&tune=1");
    await screen.findByRole("heading", { name: "Foxhunter" });
    await press("Back to the list");
    await screen.findByRole("heading", { name: "Medley" });
    expect(router.state.location.search).toEqual({ view: "lists", list: 7 });
  });

  it("moves a tune with the buttons, and shows the order the library answers", async () => {
    const after = { ...medley, tunes: [medley.tunes[1]!, medley.tunes[0]!, medley.tunes[2]!] };
    const calls = library({ "PUT /api/lists/7/tunes/1": () => answer(after) });
    showApp("/?view=lists&list=7");
    await screen.findByRole("heading", { name: "Medley" });
    expect(screen.getByRole("button", { name: "Move Foxhunter up" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    expect(screen.getByRole("button", { name: "Move Charlie down" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    await press("Move Foxhunter down");
    await waitFor(() =>
      expect(rows()[0]).toHaveTextContent("Bravo"),
    );
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ position: 1 });
    expect(rows()[1]).toHaveTextContent("Foxhunter");
  });

  it("keeps the keyboard on the button it pressed while a tune moves", async () => {
    const after = { ...medley, tunes: [medley.tunes[1]!, medley.tunes[0]!, medley.tunes[2]!] };
    library({ "PUT /api/lists/7/tunes/2": () => answer(after) });
    showApp("/?view=lists&list=7");
    await screen.findByRole("heading", { name: "Medley" });
    const up = screen.getByRole("button", { name: "Move Bravo up" });
    up.focus();
    await userEvent.keyboard("{Enter}");
    await waitFor(() => expect(rows()[0]).toHaveTextContent("Bravo"));
    // At the top it can go no further, but focus stays rather than falling to the page.
    expect(screen.getByRole("button", { name: "Move Bravo up" })).toHaveFocus();
    expect(screen.getByRole("button", { name: "Move Bravo up" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
  });

  it("moves a tune up by one place", async () => {
    const calls = library({ "PUT /api/lists/7/tunes/3": () => answer(medley) });
    showApp("/?view=lists&list=7");
    await screen.findByRole("heading", { name: "Medley" });
    await press("Move Charlie up");
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ position: 1 });
  });

  it("takes a tune out", async () => {
    const after = { ...medley, tunes: medley.tunes.slice(1) };
    library({ "DELETE /api/lists/7/tunes/1": () => answer(after) });
    showApp("/?view=lists&list=7");
    await screen.findByRole("heading", { name: "Medley" });
    await press("Remove Foxhunter");
    await waitFor(() => expect(screen.queryByText("Foxhunter")).toBeNull());
    expect(rows()).toHaveLength(2);
  });

  it("renames the list, and Escape cancels", async () => {
    const calls = library({
      "PUT /api/lists/7/name": () => answer({ ...medley, name: "Set" }),
    });
    showApp("/?view=lists&list=7");
    await screen.findByRole("heading", { name: "Medley" });
    await press("Rename");
    await userEvent.keyboard("{Escape}");
    expect(screen.getByRole("heading", { name: "Medley" })).toBeVisible();
    await press("Rename");
    const field = screen.getByRole("textbox", { name: "List name" });
    expect(field).toHaveValue("Medley");
    await userEvent.clear(field);
    await userEvent.type(field, "Set");
    await press("Save");
    await screen.findByRole("heading", { name: "Set" });
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ name: "Set" });
  });

  it("deletes the list only after asking, then goes back to the lists", async () => {
    const ask = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    const calls = library({
      "DELETE /api/lists/7": () => empty(),
      "GET /api/lists": () => json([]),
    });
    const { router } = showApp("/?view=lists&list=7");
    await screen.findByRole("heading", { name: "Medley" });
    await press("Delete list");
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    await press("Delete list");
    await screen.findByRole("heading", { name: "Lists" });
    expect(ask).toHaveBeenCalledWith("Delete Medley? The tunes stay in the library.");
    expect(router.state.location.search).toEqual({ view: "lists" });
  });

  it("says so when there is no such list", async () => {
    library({ "GET /api/lists/7": () => json({ detail: "no list 7" }, 404) });
    const { router } = showApp("/?view=lists&list=7");
    await screen.findByText("There is no such list.");
    await press("Back to lists");
    await screen.findByRole("heading", { name: "Lists" });
    expect(router.state.location.search).toEqual({ view: "lists" });
  });

  it("says so when it is empty", async () => {
    library({ "GET /api/lists/7": () => json({ ...medley, tunes: [] }) });
    showApp("/?view=lists&list=7");
    await screen.findByText("No tunes in this list yet. Add them from a tune's page.");
  });

  it("goes back to the lists", async () => {
    library({ "GET /api/lists": () => json([]) });
    const { router } = showApp("/?view=lists&list=7");
    await screen.findByRole("heading", { name: "Medley" });
    await userEvent.click(within(screen.getByRole("main")).getByRole("button", { name: "Back to lists" }));
    await screen.findByRole("heading", { name: "Lists" });
    expect(router.state.location.search).toEqual({ view: "lists" });
  });
});
