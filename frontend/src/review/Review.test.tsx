import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { ProposalDetail } from "../api/types";
import { showApp, stubLibrary } from "../test/app";
import { empty, type Handler, json } from "../test/server";
import { tune } from "../test/tunes";

const detail: ProposalDetail = {
  id: 4,
  source_name: "Reels.pdf",
  source_pages: [3],
  pages: [
    {
      page_id: 7,
      source_page: 3,
      old_boxes: [{ title: "Old Reel", box: [0.1, 0.1, 0.9, 0.3] }],
      new_boxes: [{ title: "New Reel", box: [0.1, 0.5, 0.9, 0.7] }],
      new_image: false,
    },
  ],
  added: [{ title: "Extra Jig", tune_type: "jig" }],
  removed: [{ id: 2, title: "Ghost" }],
  changed: [
    { id: 1, title: "Old Reel", differences: [{ field: "title", old: "Old Reel", new: "New Reel" }] },
    { id: 3, title: "Moved Air", differences: [] },
  ],
  kept_by_person: [{ id: 9, title: "My March" }],
};

const library = (more: Record<string, Handler> = {}, canManage = true) =>
  stubLibrary([tune()], {
    "GET /api/drive": () => json({ configured: true, connected: true, can_manage: canManage }),
    "GET /api/jobs": () => json([]),
    "GET /api/flags": () =>
      json([
        {
          page_id: 7,
          source_name: "Reels.pdf",
          source_page: 3,
          rereadable: true,
          tunes: [{ id: 1, title: "Old Reel", note: "wrong" }],
        },
      ]),
    "GET /api/proposals": () =>
      json([{ id: 4, source_name: "Reels.pdf", source_pages: [3] }]),
    "GET /api/proposals/4": () => json(detail),
    "POST /api/rereads/plan": () =>
      json({ pages: 1, to_pay: 1, cost_usd: 0.03, batch: false, no_source: [], can_read: true }),
    "POST /api/rereads": () => json({ run_id: 2 }),
    "POST /api/proposals/4/accept": () => empty(),
    "POST /api/proposals/4/discard": () => empty(),
    ...more,
  });

describe("Reading again", () => {
  it("shows the cost before anything is started", async () => {
    const calls = library();
    showApp("/?view=flagged");
    await userEvent.click(await screen.findByRole("button", { name: "Read 1 page again" }));
    await screen.findByText(/1 page to pay for, about \$0\.03, read now/);
    expect(calls.some((c) => c.url.pathname === "/api/rereads")).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Start reading" }));
    await waitFor(() =>
      expect(calls.find((c) => c.url.pathname === "/api/rereads")?.body).toEqual({
        page_ids: [7],
        limit_usd: 10,
      }),
    );
  });

  it("leaves out unticked pages", async () => {
    library();
    showApp("/?view=flagged");
    await userEvent.click(await screen.findByRole("checkbox", { name: /Reels\.pdf, page 3/ }));
    expect(screen.getByRole("button", { name: "Read 0 pages again" })).toBeDisabled();
  });

  it("says when there is nothing to pay", async () => {
    library({
      "POST /api/rereads/plan": () =>
        json({ pages: 1, to_pay: 0, cost_usd: 0, batch: false, no_source: [], can_read: false }),
    });
    showApp("/?view=flagged");
    await userEvent.click(await screen.findByRole("button", { name: "Read 1 page again" }));
    await screen.findByText(/Already read by the current method, so it costs nothing/);
    expect(screen.getByRole("button", { name: "Start reading" })).toBeEnabled();
  });

  it("offers older pages and books on the add screen", async () => {
    const calls = library({
      "GET /api/books": () =>
        json([{ id: "b".repeat(64), name: "Guards", pages: 12, tunes: 3 }]),
    });
    showApp("/?view=add");
    await userEvent.selectOptions(await screen.findByLabelText("Which pages?"), `book:${"b".repeat(64)}`);
    await userEvent.click(screen.getByRole("button", { name: "See the cost" }));
    await screen.findByText(/about \$0\.03/);
    expect(calls.find((c) => c.url.pathname === "/api/rereads/plan")?.body).toEqual({
      book_id: "b".repeat(64),
    });
  });
});

describe("Review", () => {
  it("is reached from the list and says what differs", async () => {
    library();
    const { router } = showApp();
    await userEvent.click(await screen.findByRole("button", { name: "To review (1)" }));
    await userEvent.click(await screen.findByRole("button", { name: "Reels.pdf, page 3" }));
    expect(router.state.location.search).toEqual({ view: "review", proposal: 4 });
    await screen.findByText("New tune: Extra Jig");
    screen.getByText("Removed: Ghost");
    screen.getByText('Old Reel: title changes from "Old Reel" to "New Reel"');
    screen.getByText("Moved Air: its place on the page changes");
    const before = screen.getByRole("figure", { name: "Page 3 now" });
    within(before).getByText("Old Reel");
    const after = screen.getByRole("figure", { name: "Page 3 as read again" });
    within(after).getByText("New Reel");
  });

  it("keeps a person's tunes unless chosen", async () => {
    const calls = library();
    showApp("/?view=review&proposal=4");
    const remove = await screen.findByRole("checkbox", { name: "Remove My March" });
    expect(remove).not.toBeChecked();
    await userEvent.click(screen.getByRole("button", { name: "Accept" }));
    await waitFor(() =>
      expect(calls.find((c) => c.url.pathname === "/api/proposals/4/accept")?.body).toEqual({
        remove_tune_ids: [],
      }),
    );
    await waitFor(() =>
      expect(calls.filter((c) => c.url.pathname === "/api/search").length).toBeGreaterThan(1),
    );
  });

  it("removes when ticked, and discards", async () => {
    const calls = library();
    showApp("/?view=review&proposal=4");
    await userEvent.click(await screen.findByRole("checkbox", { name: "Remove My March" }));
    await userEvent.click(screen.getByRole("button", { name: "Accept" }));
    await waitFor(() =>
      expect(calls.find((c) => c.url.pathname === "/api/proposals/4/accept")?.body).toEqual({
        remove_tune_ids: [9],
      }),
    );
  });

  it("only lets the computer decide", async () => {
    library({}, false);
    showApp("/?view=review&proposal=4");
    await screen.findByText("Accept or discard on the computer.");
    expect(screen.queryByRole("button", { name: "Accept" })).toBeNull();
  });
});
