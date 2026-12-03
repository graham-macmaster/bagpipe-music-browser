import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { PasscodeGate } from "../auth/PasscodeGate";
import { createAppRouter } from "../router";
import { showApp, stubLibrary } from "../test/app";
import { empty, type Handler, json } from "../test/server";
import { tune } from "../test/tunes";

const URL_ = "PATCH /api/tunes/1";

async function openForm(patch: Handler = () => json(tune()), address = "/?tune=1") {
  const other = tune({ id: 2, title: "Ferryman" });
  const calls = stubLibrary([tune(), other], { [URL_]: patch });
  const app = showApp(address);
  await userEvent.click(await screen.findByRole("button", { name: "Edit details" }));
  const patches = () => calls.filter((c) => c.method === "PATCH");
  return { ...app, calls, patches };
}

const field = (name: string) =>
  within(screen.getByRole("form", { name: "Edit details" })).getByLabelText(name);
const save = () => userEvent.click(screen.getByRole("button", { name: "Save" }));
const replace = async (name: string, text: string) => {
  await userEvent.clear(field(name));
  if (text) await userEvent.type(field(name), text);
};
const closed = () => screen.findByRole("button", { name: "Edit details" });

describe("edit details", () => {
  it("starts from the tune and keeps the music visible", async () => {
    await openForm();
    expect(field("Title")).toHaveValue("Foxhunter");
    expect(field("Type")).toHaveValue("reel");
    expect(field("Parts")).toHaveValue("");
    expect(screen.getByRole("img")).toBeInTheDocument();
  });

  it("sends only changed fields", async () => {
    const { patches } = await openForm();
    await replace("Parts", "4");
    await replace("Composer", "");
    await userEvent.click(field("I have checked this tune"));
    await save();
    await closed();
    expect(patches().map((c) => c.body)).toEqual([{ parts: 4, composer: null, reviewed: true }]);
  });

  it("sends nothing and closes when nothing changed", async () => {
    const { patches } = await openForm();
    await save();
    await closed();
    expect(patches()).toEqual([]);
  });

  it.each(["0", "41", "2.5", "abc"])("refuses parts %s with a message", async (parts) => {
    const { patches } = await openForm();
    await replace("Parts", parts);
    await save();
    expect(screen.getByRole("alert")).toHaveTextContent("Parts must be a number from 1 to 40");
    expect(patches()).toEqual([]);
    expect(field("Parts")).toHaveValue(parts);
  });

  it("refuses an empty title", async () => {
    await openForm();
    await replace("Title", "   ");
    await save();
    expect(screen.getByRole("alert")).toHaveTextContent("needs a title");
  });

  it.each([
    ["a refusal", () => json({ detail: "title is too odd" }, 422), "title is too odd"],
    [
      "an unreachable server",
      () => Promise.reject(new TypeError("offline")),
      "Cannot reach the library",
    ],
  ])("keeps what was typed after %s", async (_, patch, message) => {
    await openForm(patch);
    await replace("Title", "Typed");
    await save();
    expect(await screen.findByRole("alert")).toHaveTextContent(message);
    expect(field("Title")).toHaveValue("Typed");
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("keeps typed values through a refetch, even one finding the tune gone", async () => {
    const { queries } = await openForm();
    await replace("Title", "Typed");
    queries.setQueryData(["tune", 1], tune({ title: "Changed elsewhere" }));
    stubLibrary([], { "GET /api/tunes/1": () => json({ detail: "gone" }, 404) });
    await queries.refetchQueries({ queryKey: ["tune", 1] });
    expect(field("Title")).toHaveValue("Typed");
  });

  it("keeps typed values while the passcode is asked again", async () => {
    stubLibrary([tune()], {
      "GET /api/session": () => json({ signed_in: true }),
      "POST /api/session": () => empty(),
      [URL_]: () => json({ detail: "passcode needed" }, 401),
    });
    const router = createAppRouter(createMemoryHistory({ initialEntries: ["/?tune=1"] }));
    render(
      <QueryClientProvider client={new QueryClient()}>
        <PasscodeGate>
          <RouterProvider router={router} />
        </PasscodeGate>
      </QueryClientProvider>,
    );
    await userEvent.click(await screen.findByRole("button", { name: "Edit details" }));
    await replace("Title", "Typed");
    await save();
    await userEvent.type(await screen.findByLabelText("Passcode"), "again{Enter}");
    await waitFor(() => expect(screen.queryByLabelText("Passcode")).toBeNull());
    expect(field("Title")).toHaveValue("Typed");
  });

  it("asks before leaving unsaved changes", async () => {
    const answer = vi.fn(() => false);
    vi.stubGlobal("confirm", answer);
    const { router, history } = await openForm();
    await replace("Title", "Typed");
    await userEvent.click(screen.getByRole("button", { name: /Row Ferryman/ }));
    history.push("/");
    await waitFor(() => expect(answer).toHaveBeenCalledTimes(2));
    expect(router.state.location.search).toEqual({ tune: 1 });
    expect(field("Title")).toHaveValue("Typed");
    const closing = new Event("beforeunload", { cancelable: true });
    fireEvent(window, closing);
    answer.mockReturnValue(true);
    await userEvent.click(screen.getByRole("button", { name: /Row Ferryman/ }));
    await screen.findByRole("heading", { name: "Ferryman" });
  });

  it("does not ask when searching, or when nothing changed", async () => {
    const answer = vi.fn(() => false);
    vi.stubGlobal("confirm", answer);
    const { router } = await openForm();
    await replace("Title", "Typed");
    await userEvent.type(screen.getByRole("searchbox"), "fox");
    await waitFor(() => expect(router.state.location.search).toEqual({ q: "fox", tune: 1 }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.click(screen.getByRole("button", { name: "Edit details" }));
    await userEvent.click(screen.getByRole("button", { name: /Row Ferryman/ }));
    await screen.findByRole("heading", { name: "Ferryman" });
    expect(answer).not.toHaveBeenCalled();
  });

  it("cannot be submitted twice", async () => {
    let release: (response: Response) => void = () => undefined;
    const { patches } = await openForm(
      () => new Promise<Response>((resolve) => (release = resolve)),
    );
    await replace("Parts", "4");
    await save();
    expect(screen.getByRole("button", { name: "Saving..." })).toBeDisabled();
    fireEvent.submit(field("Parts").closest("form")!);
    expect(patches()).toHaveLength(1);
    stubLibrary([tune({ parts: 4 })]); // what the library holds from now on
    release(json(tune({ parts: 4 })));
    await closed();
    expect(screen.getByTestId("facts")).toHaveTextContent("4 parts");
  });
});
