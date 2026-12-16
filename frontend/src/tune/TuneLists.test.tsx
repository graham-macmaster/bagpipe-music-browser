import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Membership } from "../api/types";
import { showApp, stubLibrary } from "../test/app";
import { json } from "../test/server";
import { tune } from "../test/tunes";

/** A library that remembers which lists hold which tunes, as the real one does. */
function library(initial: Membership[], second = false) {
  let held = initial;
  const set = (id: number, member: boolean) => {
    held = held.map((m) => (m.id === id ? { ...m, member } : m));
  };
  const calls = stubLibrary([tune(), ...(second ? [tune({ id: 2, title: "Bravo" })] : [])], {
    "GET /api/tunes/1/lists": () => json(held),
    "GET /api/tunes/2/lists": () => json(held.map((m) => ({ ...m, member: false }))),
    "PUT /api/tunes/1/favorite": () => {
      if (!held.some((m) => m.name === "Favorites")) {
        held = [...held, { id: 50, name: "Favorites", member: false }];
      }
      set(held.find((m) => m.name === "Favorites")!.id, true);
      return json(held);
    },
    "DELETE /api/tunes/1/favorite": () => {
      set(held.find((m) => m.name === "Favorites")!.id, false);
      return json(held);
    },
    "PUT /api/lists/8/tunes/1": () => {
      set(8, true);
      return json({ id: 8, name: "Jigs", tunes: [] });
    },
    "DELETE /api/lists/7/tunes/1": () => {
      set(7, false);
      return json({ id: 7, name: "Medley", tunes: [] });
    },
    "POST /api/lists": (_url, body) => {
      held = [...held, { id: 60, name: (body as { name: string }).name, member: false }];
      return json({ id: 60, name: (body as { name: string }).name, tunes: 0 });
    },
    "PUT /api/lists/60/tunes/1": () => {
      set(60, true);
      return json({ id: 60, name: "Slow airs", tunes: [] });
    },
  });
  return calls;
}
const lists: Membership[] = [
  { id: 7, name: "Medley", member: true },
  { id: 8, name: "Jigs", member: false },
];
const press = (name: string) => userEvent.click(screen.getByRole("button", { name }));

describe("a tune's lists", () => {
  it("star the tune into Favorites, which is made on the first star", async () => {
    const calls = library(lists);
    showApp("/?tune=1");
    await userEvent.click(await screen.findByRole("button", { name: "Add to Favorites" }));
    await screen.findByRole("button", { name: "Remove from Favorites" });
    expect(calls.some((c) => c.method === "PUT" && c.url.pathname === "/api/tunes/1/favorite")).toBe(
      true,
    );
    await press("Remove from Favorites");
    await screen.findByRole("button", { name: "Add to Favorites" });
    expect(
      calls.some((c) => c.method === "DELETE" && c.url.pathname === "/api/tunes/1/favorite"),
    ).toBe(true);
  });

  it("shows a tune already in Favorites as starred", async () => {
    library([{ id: 5, name: "Favorites", member: true }]);
    showApp("/?tune=1");
    await screen.findByRole("button", { name: "Remove from Favorites" });
  });

  it("ticks and unticks the lists", async () => {
    const calls = library(lists);
    showApp("/?tune=1");
    await userEvent.click(await screen.findByRole("button", { name: "Add to list" }));
    const group = await screen.findByRole("group", { name: "Lists" });
    const medley = within(group).getByRole("checkbox", { name: "Medley" });
    const jigs = within(group).getByRole("checkbox", { name: "Jigs" });
    expect(medley).toBeChecked();
    expect(jigs).not.toBeChecked();
    await userEvent.click(jigs);
    await waitFor(() => expect(jigs).toBeChecked());
    const put = calls.find((c) => c.method === "PUT" && c.url.pathname === "/api/lists/8/tunes/1");
    expect(put?.body).toEqual({});
    await userEvent.click(medley);
    await waitFor(() => expect(medley).not.toBeChecked());
    expect(calls.some((c) => c.method === "DELETE" && c.url.pathname === "/api/lists/7/tunes/1")).toBe(
      true,
    );
  });

  it("makes a new list with the tune in it", async () => {
    const calls = library(lists);
    showApp("/?tune=1");
    await userEvent.click(await screen.findByRole("button", { name: "Add to list" }));
    await press("New list...");
    await userEvent.type(screen.getByRole("textbox", { name: "List name" }), "Slow airs");
    await press("Create and add");
    const box = await screen.findByRole("checkbox", { name: "Slow airs" });
    await waitFor(() => expect(box).toBeChecked());
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ name: "Slow airs" });
  });

  it("shows why a call failed", async () => {
    stubLibrary([tune()], {
      "GET /api/tunes/1/lists": () => json(lists),
      "PUT /api/lists/8/tunes/1": () => json({ detail: "no list 8" }, 404),
    });
    showApp("/?tune=1");
    await userEvent.click(await screen.findByRole("button", { name: "Add to list" }));
    await userEvent.click(await screen.findByRole("checkbox", { name: "Jigs" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("no list 8");
  });

  it("shows the other tune's lists after switching tunes", async () => {
    library(lists, true);
    const { router } = showApp("/?tune=1");
    await userEvent.click(await screen.findByRole("button", { name: "Add to list" }));
    expect(await screen.findByRole("checkbox", { name: "Medley" })).toBeChecked();
    await router.navigate({ to: "/", search: { tune: 2 } });
    await screen.findByRole("heading", { name: "Bravo" });
    await userEvent.click(await screen.findByRole("button", { name: "Add to list" }));
    expect(await screen.findByRole("checkbox", { name: "Medley" })).not.toBeChecked();
  });
});
