import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { showApp, stubLibrary } from "../test/app";
import { json } from "../test/server";
import { tune } from "../test/tunes";

describe("This is wrong", () => {
  it("marks with a note, and takes it back", async () => {
    let note: string | null = null;
    const calls = stubLibrary([tune()], {
      "GET /api/tunes/1": () => json(tune({ flag: note })),
      "PUT /api/tunes/1/flag": (_, body) => {
        note = (body as { note: string }).note;
        return json(tune({ flag: note }));
      },
      "DELETE /api/tunes/1/flag": () => json(tune({ flag: (note = null) })),
      "GET /api/flags": () => json([]),
    });
    showApp("/?tune=1");
    await userEvent.click(await screen.findByRole("button", { name: "This is wrong" }));
    await userEvent.type(screen.getByLabelText("What is wrong? (optional)"), "two tunes");
    await userEvent.click(screen.getByRole("button", { name: "Mark as wrong" }));
    await screen.findByText("Marked as wrong: two tunes");
    await userEvent.click(screen.getByRole("button", { name: "Take back" }));
    await screen.findByRole("button", { name: "This is wrong" });
    expect(calls.filter((c) => c.method !== "GET").map((c) => c.method)).toEqual([
      "PUT",
      "DELETE",
    ]);
  });

  it("keeps the typed note when saving fails", async () => {
    stubLibrary([tune()], {
      "PUT /api/tunes/1/flag": () => json({ detail: "no room" }, 500),
    });
    showApp("/?tune=1");
    await userEvent.click(await screen.findByRole("button", { name: "This is wrong" }));
    await userEvent.type(screen.getByLabelText("What is wrong? (optional)"), "bad");
    await userEvent.click(screen.getByRole("button", { name: "Mark as wrong" }));
    await screen.findByText("no room");
    expect(screen.getByLabelText("What is wrong? (optional)")).toHaveValue("bad");
  });

  it("lists flagged pages, reached from the list", async () => {
    stubLibrary([tune()], {
      "GET /api/flags": () =>
        json([
          {
            page_id: 7,
            source_name: "Reels.pdf",
            source_page: 3,
            rereadable: false,
            tunes: [{ id: 1, title: "Foxhunter", note: "wrong key" }],
          },
        ]),
    });
    const { router } = showApp();
    await userEvent.click(await screen.findByRole("button", { name: "Flagged pages (1)" }));
    await screen.findByRole("heading", { name: "Flagged pages" });
    screen.getByText("Reels.pdf, page 3");
    screen.getByText("wrong key");
    screen.getByText("No copy in Drive. Add the file again to re-read it.");
    await userEvent.click(screen.getByRole("button", { name: "Foxhunter" }));
    expect(router.state.location.search).toEqual({ tune: 1 });
  });
});
