import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { Job } from "../api/types";
import { showApp, stubLibrary } from "../test/app";
import { empty, type Handler, json } from "../test/server";
import { tune } from "../test/tunes";
import { pickFiles } from "./picker";

vi.mock("./picker", () => ({ pickFiles: vi.fn() }));

const job = (extra: Partial<Job> = {}): Job => ({
  id: 1,
  name: "Reels.pdf",
  kind: "add",
  state: "reading",
  reason: null,
  done_pages: 1,
  total_pages: 3,
  tunes: 0,
  failed: [],
  spent_usd: 0.04,
  limit_usd: 10,
  ...extra,
});
const file = (extra: object) => ({
  file_id: "a",
  name: "Reels.pdf",
  sha256: "a".repeat(64),
  pages: 3,
  already: false,
  problem: null,
  ...extra,
});
const inspected = (body: unknown) => {
  const { file_ids } = body as { file_ids: string[] };
  const known = [file({}), file({ file_id: "b", name: "Old.pdf", pages: 40, already: true })];
  return json({ can_read: true, files: known.filter((f) => file_ids.includes(f.file_id)) });
};
const library = (jobs: Job[] = [], more: Record<string, Handler> = {}, canManage = true) =>
  stubLibrary([tune()], {
    "GET /api/drive": () =>
      json({ configured: true, connected: true, can_manage: canManage }),
    "GET /api/jobs": () => json(jobs),
    "GET /api/drive/picker": () => json({ token: "t", api_key: "k", app_id: "1" }),
    "POST /api/adds/inspect": (_, body) => inspected(body),
    "POST /api/estimate": (_, body) =>
      json({ cost_usd: (body as { pages: number }).pages * 0.02, batch: false }),
    "POST /api/runs": () => json({ run_id: 1 }),
    ...more,
  });
const choose = async () =>
  userEvent.click(await screen.findByRole("button", { name: "Choose from Google Drive" }));

describe("Add music", () => {
  it("is reached from the foot of the list", async () => {
    library();
    const { router } = showApp();
    await userEvent.click(await screen.findByRole("button", { name: "Add music" }));
    await screen.findByRole("heading", { name: "Add music" });
    expect(router.state.location.search).toEqual({ view: "add" });
  });

  it("spends nothing before Add, and leaves out files already added", async () => {
    vi.mocked(pickFiles).mockResolvedValue(["a", "b"]);
    const calls = library();
    showApp("/?view=add");
    await choose();
    await screen.findByText("Already added; it will be skipped.");
    await screen.findByText(/3 pages, about \$0\.06, read now/);
    expect(calls.some((c) => c.url.pathname === "/api/runs")).toBe(false);
    const limit = screen.getByLabelText("Spending limit ($)");
    expect(limit).toHaveValue(10);
    await userEvent.clear(limit);
    await userEvent.type(limit, "2");
    await userEvent.selectOptions(screen.getByLabelText("What is Reels.pdf?"), "loose");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() =>
      expect(calls.find((c) => c.url.pathname === "/api/runs")?.body).toEqual({
        limit_usd: 2,
        files: [{ file_id: "a", sha256: "a".repeat(64), hint: "loose", book_title: null }],
      }),
    );
    await waitFor(() => expect(screen.queryByRole("button", { name: "Add" })).toBeNull());
  });

  it("shows which file it is fetching, then all of them together", async () => {
    vi.mocked(pickFiles).mockResolvedValue(["a", "b"]);
    const held: (() => void)[] = [];
    const calls = library([], {
      "POST /api/adds/inspect": (_, body) =>
        new Promise((resolve) => held.push(() => resolve(inspected(body)))),
    });
    showApp("/?view=add");
    await choose();
    await screen.findByText("Fetching file 1 of 2 from Drive...");
    held[0]!();
    await screen.findByText("Fetching file 2 of 2 from Drive...");
    held[1]!();
    await screen.findByText("Already added; it will be skipped.");
    screen.getByRole("listitem", { name: "Reels.pdf" });
    expect(screen.queryByText(/Fetching file/)).toBeNull();
    expect(
      calls.filter((c) => c.url.pathname === "/api/adds/inspect").map((c) => c.body),
    ).toEqual([{ file_ids: ["a"] }, { file_ids: ["b"] }]);
  });

  it("refuses more than 50 files before fetching any", async () => {
    vi.mocked(pickFiles).mockResolvedValue(Array.from({ length: 51 }, (_, i) => `f${i}`));
    const calls = library();
    showApp("/?view=add");
    await choose();
    await screen.findByText("Choose up to 50 files at a time; you chose 51.");
    expect(calls.some((c) => c.url.pathname === "/api/adds/inspect")).toBe(false);
  });

  it("says when this server cannot read music", async () => {
    vi.mocked(pickFiles).mockResolvedValue(["a"]);
    library([], {
      "POST /api/adds/inspect": () => json({ can_read: false, files: [file({})] }),
    });
    showApp("/?view=add");
    await choose();
    await screen.findByText(/no Claude credentials/);
    expect(screen.getByRole("button", { name: "Add" })).toBeDisabled();
  });

  it.each([
    ["limit", "The spending limit was reached."],
    ["reconnect", "Google Drive needs connecting again."],
    ["offline", "Google Drive could not be reached."],
    ["full", "Google Drive is full."],
    ["claude", "Claude could not be reached."],
    ["unsure", "It may already have been sent to Claude. Resuming could pay twice."],
  ])("explains a pause for %s", async (reason, sentence) => {
    library([job({ state: "paused", reason })]);
    showApp("/?view=add");
    await screen.findByText(sentence);
    expect(screen.getByRole("button", { name: "Resume" })).toBeInTheDocument();
  });

  it("resumes with a new limit, stops and retries", async () => {
    const calls = library(
      [
        job({ state: "paused", reason: "limit" }),
        job({ id: 2, name: "Jigs.pdf" }),
        job({ id: 3, name: "Airs.pdf", state: "done", tunes: 4, failed: [2, 5] }),
      ],
      {
        "POST /api/jobs/1/resume": () => empty(),
        "POST /api/jobs/2/stop": () => empty(),
        "POST /api/jobs/3/retry": () => empty(),
      },
    );
    showApp("/?view=add");
    const limit = await screen.findByLabelText("New limit ($)");
    await userEvent.clear(limit);
    await userEvent.type(limit, "15");
    await userEvent.click(screen.getByRole("button", { name: "Resume" }));
    const jigs = screen.getByRole("listitem", { name: "Jigs.pdf" });
    await within(jigs).findByText("Reading, 1 of 3 pages");
    await userEvent.click(within(jigs).getByRole("button", { name: "Stop" }));
    const airs = screen.getByRole("listitem", { name: "Airs.pdf" });
    within(airs).getByText("Done: 4 tunes");
    within(airs).getByText("Could not read pages 2, 5.");
    await userEvent.click(within(airs).getByRole("button", { name: "Retry failed pages" }));
    await waitFor(() => {
      const posts = calls.filter((c) => c.method === "POST").map((c) => c.url.pathname);
      expect(posts).toEqual(["/api/jobs/1/resume", "/api/jobs/2/stop", "/api/jobs/3/retry"]);
    });
    expect(calls.find((c) => c.url.pathname === "/api/jobs/1/resume")?.body).toEqual({
      limit_usd: 15,
    });
  });

  it("only shows progress on other devices", async () => {
    library([job({ state: "paused", reason: "offline" })], {}, false);
    showApp("/?view=add");
    await screen.findByText("Google Drive could not be reached.");
    expect(screen.queryByRole("button", { name: "Resume" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Choose from Google Drive" })).toBeNull();
    screen.getByText("Add music on the computer.");
  });
});
