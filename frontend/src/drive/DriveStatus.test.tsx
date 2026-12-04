import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { DriveState } from "../api/types";
import { showApp, stubLibrary } from "../test/app";
import { empty, json } from "../test/server";
import { segment, tune } from "../test/tunes";
import { leaveFor } from "./leave";

vi.mock("./leave", () => ({ leaveFor: vi.fn() }));

const drive = (extra: Partial<DriveState> = {}) => ({
  "GET /api/drive": () => json({ configured: true, connected: false, can_manage: true, ...extra }),
});
const broken = (problem: "missing" | "reconnect" | "offline", rebuildable = true) =>
  tune({
    problem,
    rebuildable,
    segments: [segment(7), segment(8, { crop: null, size: null })],
  });
const connect = () => screen.findByRole("button", { name: "Connect Google Drive" });

beforeEach(() => vi.mocked(leaveFor).mockClear());

describe("Drive status", () => {
  it("shows nothing when Drive is not set up", async () => {
    const calls = stubLibrary([tune()], drive({ configured: false }));
    showApp();
    await screen.findByRole("button", { name: /Row Foxhunter/ });
    await waitFor(() => expect(calls.some((c) => c.url.pathname === "/api/drive")).toBe(true));
    expect(screen.queryByText(/Google Drive/)).toBeNull();
  });

  it("goes to Google to connect", async () => {
    stubLibrary([tune()], {
      ...drive(),
      "POST /api/drive/connect": () => json({ url: "https://accounts.example/auth" }),
    });
    showApp();
    await userEvent.click(await connect());
    await waitFor(() => expect(leaveFor).toHaveBeenCalledWith("https://accounts.example/auth"));
  });

  it("says why it cannot connect", async () => {
    stubLibrary([tune()], {
      ...drive(),
      "POST /api/drive/connect": () =>
        json({ detail: "open http://localhost:8000 to connect" }, 409),
    });
    showApp();
    await userEvent.click(await connect());
    expect(await screen.findByRole("alert")).toHaveTextContent("open http://localhost:8000");
  });

  it("sends other devices to the computer", async () => {
    stubLibrary([tune()], drive({ can_manage: false }));
    showApp();
    expect(await screen.findByText("Connect Google Drive on the computer.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Connect Google Drive" })).toBeNull();
  });

  it("disconnects only after asking", async () => {
    const calls = stubLibrary([tune()], {
      ...drive({ connected: true }),
      "DELETE /api/drive": () => empty(),
    });
    const confirm = vi.fn(() => false);
    vi.stubGlobal("confirm", confirm);
    showApp();
    const button = await screen.findByRole("button", { name: "Disconnect" });
    expect(screen.getByText("Google Drive connected")).toBeVisible();
    await userEvent.click(button);
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);
    confirm.mockReturnValue(true);
    await userEvent.click(button);
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
  });

  it("says when connecting failed, and keeps filters usable", async () => {
    stubLibrary([tune()], drive());
    const { router } = showApp("/?drive=failed");
    expect(await screen.findByText("Could not connect Google Drive. Try again.")).toBeVisible();
    expect(router.state.location.search).toEqual({ drive: "failed" });
  });
});

describe("a tune whose files are unavailable", () => {
  it("names the missing page and rebuilds it", async () => {
    const fixed = tune({ segments: [segment(7), segment(8)] });
    let now = broken("missing");
    const calls = stubLibrary([now], {
      ...drive({ connected: true }),
      "GET /api/tunes/1": () => json(now),
      "POST /api/tunes/1/rebuild": () => {
        now = fixed;
        return json(fixed);
      },
    });
    showApp("/?tune=1");
    expect(await screen.findByText("Page 2 is missing from Google Drive.")).toBeVisible();
    expect(screen.getAllByRole("img", { name: /Sheet music/ })).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Rebuild" }));
    await waitFor(() => expect(screen.getAllByRole("img")).toHaveLength(2));
    expect(screen.queryByRole("button", { name: "Rebuild" })).toBeNull();
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
  });

  it("says why it cannot rebuild", async () => {
    stubLibrary([broken("missing")], {
      ...drive({ connected: true }),
      "POST /api/tunes/1/rebuild": () => json({ detail: "the copy of a.pdf is gone" }, 409),
    });
    showApp("/?tune=1");
    await userEvent.click(await screen.findByRole("button", { name: "Rebuild" }));
    expect(await screen.findByText("the copy of a.pdf is gone")).toBeVisible();
  });

  it("offers no rebuild without a source copy", async () => {
    stubLibrary([broken("missing", false)], drive());
    showApp("/?tune=1");
    expect(await screen.findByText(/cannot be found/)).toBeVisible();
    expect(screen.queryByRole("button", { name: "Rebuild" })).toBeNull();
  });

  it("offers to reconnect, and the details can still be edited", async () => {
    stubLibrary([broken("reconnect")], drive({ connected: true }));
    showApp("/?tune=1");
    expect(await screen.findByText("Google Drive needs reconnecting.")).toBeVisible();
    expect(await screen.findByRole("button", { name: "Reconnect" })).toBeVisible();
    expect(screen.getByRole("button", { name: "Edit details" })).toBeEnabled();
    expect(screen.queryByText(/cannot be found/)).toBeNull();
  });

  it("offers to try again when offline", async () => {
    let now = broken("offline");
    stubLibrary([now], { ...drive({ connected: true }), "GET /api/tunes/1": () => json(now) });
    showApp("/?tune=1");
    expect(await screen.findByText("Cannot reach Google Drive.")).toBeVisible();
    now = tune();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.queryByText("Cannot reach Google Drive.")).toBeNull());
  });
});
