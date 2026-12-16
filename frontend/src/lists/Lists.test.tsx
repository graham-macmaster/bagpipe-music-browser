import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { ListOut } from "../api/types";
import { showApp, stubLibrary } from "../test/app";
import { json } from "../test/server";
import { tune } from "../test/tunes";

const lists: ListOut[] = [
  { id: 7, name: "Medley", tunes: 2 },
  { id: 8, name: "Slow airs", tunes: 1 },
];

describe("lists", () => {
  it("are shown, with how many tunes each holds", async () => {
    stubLibrary([tune()], { "GET /api/lists": () => json(lists) });
    const { router } = showApp();
    await userEvent.click(await screen.findByRole("button", { name: "Lists" }));
    const pane = within(screen.getByRole("main"));
    expect(await pane.findByRole("button", { name: /Medley/ })).toHaveTextContent("2 tunes");
    expect(pane.getByRole("button", { name: /Slow airs/ })).toHaveTextContent("1 tune");
    expect(pane.getByRole("button", { name: /Slow airs/ })).not.toHaveTextContent("1 tunes");
    expect(router.state.location.search).toEqual({ view: "lists" });
    await userEvent.click(pane.getByRole("button", { name: "Back to results" }));
    expect(router.state.location.search).toEqual({});
  });

  it("say so when there are none", async () => {
    stubLibrary([tune()], { "GET /api/lists": () => json([]) });
    showApp("/?view=lists");
    await screen.findByText(/There are no lists yet/);
  });

  it("open one, by its number in the address", async () => {
    stubLibrary([tune()], {
      "GET /api/lists": () => json(lists),
      "GET /api/lists/7": () => json({ id: 7, name: "Medley", tunes: [] }),
    });
    const { router } = showApp("/?view=lists");
    await userEvent.click(await screen.findByRole("button", { name: /Medley/ }));
    await waitFor(() =>
      expect(router.state.location.search).toEqual({ view: "lists", list: 7 }),
    );
  });

  it("are made from a typed name, and the new list appears", async () => {
    let held = [...lists];
    const calls = stubLibrary([tune()], {
      "GET /api/lists": () => json(held),
      "POST /api/lists": (_url, body) => {
        const made = { id: 9, name: (body as { name: string }).name, tunes: 0 };
        held = [...held, made];
        return json(made);
      },
    });
    showApp("/?view=lists");
    await userEvent.type(await screen.findByRole("textbox", { name: "New list" }), "Jigs");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(await screen.findByRole("button", { name: /Jigs/ })).toBeVisible();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ name: "Jigs" });
    expect(screen.getByRole("textbox", { name: "New list" })).toHaveValue("");
  });

  it("show why a name was refused", async () => {
    stubLibrary([tune()], {
      "GET /api/lists": () => json(lists),
      "POST /api/lists": () => json({ detail: "there is already a list called Medley" }, 422),
    });
    showApp("/?view=lists");
    await userEvent.type(await screen.findByRole("textbox", { name: "New list" }), "Medley");
    await userEvent.click(screen.getByRole("button", { name: "Create" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("there is already a list");
  });
});
