import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { getJson } from "../api/client";
import { empty, json, stubApi } from "../test/server";
import { PasscodeGate } from "./PasscodeGate";

const state = (required: boolean, signedIn: boolean) => () =>
  json({ required, signed_in: signedIn });

function show() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <PasscodeGate>
        <input aria-label="inside" />
      </PasscodeGate>
    </QueryClientProvider>,
  );
}

describe("PasscodeGate", () => {
  it("shows the app when no passcode is required", async () => {
    stubApi({ "GET /api/session": state(false, true) });
    show();
    expect(await screen.findByLabelText("inside")).toBeVisible();
    expect(screen.queryByLabelText("Passcode")).toBeNull();
  });

  it("asks for the passcode, and shows the app after the right one", async () => {
    const calls = stubApi({
      "GET /api/session": state(true, false),
      "POST /api/session": () => empty(),
    });
    show();
    await userEvent.type(await screen.findByLabelText("Passcode"), "open sesame{Enter}");
    expect(await screen.findByLabelText("inside")).toBeVisible();
    expect(screen.queryByLabelText("Passcode")).toBeNull();
    expect(calls.at(-1)?.body).toEqual({ passcode: "open sesame" });
  });

  it.each([
    [401, {}, "Wrong passcode"],
    [429, { "Retry-After": "30" }, "Too many tries. Wait 30 seconds."],
  ])("explains a %i answer", async (status, headers, message) => {
    stubApi({
      "GET /api/session": state(true, false),
      "POST /api/session": () => json({ detail: "no" }, status, headers),
    });
    show();
    await userEvent.type(await screen.findByLabelText("Passcode"), "nope{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
    expect(screen.queryByLabelText("inside")).toBeNull();
  });

  it("keeps the app mounted when the session ends later", async () => {
    stubApi({
      "GET /api/session": state(true, true),
      "GET /api/books": () => json({ detail: "x" }, 401),
      "POST /api/session": () => empty(),
    });
    show();
    const input = await screen.findByLabelText("inside");
    await userEvent.type(input, "half typed");
    await getJson("/api/books").catch(() => undefined);
    await userEvent.type(await screen.findByLabelText("Passcode"), "again{Enter}");
    await waitFor(() => expect(screen.queryByLabelText("Passcode")).toBeNull());
    expect(screen.getByLabelText("inside")).toHaveValue("half typed");
  });

  it("reports an unreachable server with a retry button", async () => {
    vi.stubGlobal("fetch", () => Promise.reject(new TypeError("offline")));
    show();
    expect(await screen.findByRole("alert")).toHaveTextContent("Cannot reach the library");
    stubApi({ "GET /api/session": state(false, true) });
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByLabelText("inside")).toBeVisible();
  });
});
