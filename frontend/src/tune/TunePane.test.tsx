import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { showApp, stubLibrary } from "../test/app";
import { json } from "../test/server";
import { segment, tune } from "../test/tunes";

const heading = (name: string) => screen.findByRole("heading", { name });

describe("tune pane", () => {
  it("shows what is known about the tune and offers its PDF", async () => {
    stubLibrary([tune()]);
    showApp("/?tune=1");
    await heading("Foxhunter");
    const facts = screen.getByTestId("facts");
    expect(facts).toHaveTextContent("Reel, 2/2, Ann Gray, parts not set");
    expect(facts).toHaveTextContent("Guards, p. 4");
    const pdf = screen.getByRole("link", { name: "Open PDF" });
    expect(pdf).toHaveAttribute("href", "/api/tunes/1/pdf");
    expect(pdf).toHaveAttribute("target", "_blank");
  });

  it("leaves out the PDF link when there is no file", async () => {
    stubLibrary([tune({ pdf_available: false, parts: 1 })]);
    showApp("/?tune=1");
    await heading("Foxhunter");
    expect(screen.queryByRole("link", { name: "Open PDF" })).toBeNull();
    expect(screen.getByTestId("facts")).toHaveTextContent("1 part");
  });

  it("toggles to the whole page", async () => {
    stubLibrary([tune()]);
    showApp("/?tune=1");
    await heading("Foxhunter");
    expect(screen.queryByTestId("outline")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Whole page" }));
    expect(screen.getByTestId("outline")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Just the tune" }));
    expect(screen.queryByTestId("outline")).toBeNull();
  });

  it("switches between sources", async () => {
    const first = tune();
    const second = tune({ id: 2, source: "Loose sheet", segments: [segment(9)] });
    const settings = [first, second];
    stubLibrary([
      { ...first, settings },
      { ...second, settings },
    ]);
    const { router } = showApp("/?tune=1");
    await heading("Foxhunter");
    await userEvent.click(screen.getByRole("button", { name: "Loose sheet" }));
    await waitFor(() => expect(router.state.location.search).toEqual({ tune: 2 }));
    await waitFor(() =>
      expect(screen.getByRole("img")).toHaveAttribute("src", "/api/pages/9/image"),
    );
  });

  it("says when the tune is gone, and the list still works", async () => {
    stubLibrary([tune()], { "GET /api/tunes/99": () => json({ detail: "no tune 99" }, 404) });
    const { router } = showApp("/?tune=99");
    expect(await screen.findByText("This tune is no longer in the library.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Row Foxhunter/ }));
    await heading("Foxhunter");
    expect(router.state.location.search).toEqual({ tune: 1 });
  });

  it("goes back to the results", async () => {
    stubLibrary([tune()]);
    const { router } = showApp("/?q=fox&tune=1");
    await heading("Foxhunter");
    await userEvent.click(screen.getByRole("button", { name: "Back to results" }));
    await waitFor(() => expect(router.state.location.search).toEqual({ q: "fox" }));
  });

  it("opens the book at the page the tune starts on", async () => {
    const id = "a".repeat(64);
    stubLibrary([tune({ book: { id, page: 4 } })]);
    const { router } = showApp("/?tune=1");
    await userEvent.click(await screen.findByRole("button", { name: "Open in book" }));
    await waitFor(() =>
      expect(router.state.location.search).toEqual({ view: "books", open: id, page: 4 }),
    );
  });

  it("offers no book for a loose sheet", async () => {
    stubLibrary([tune()]);
    showApp("/?tune=1");
    await heading("Foxhunter");
    expect(screen.queryByRole("button", { name: "Open in book" })).toBeNull();
  });

  it("goes back through history, so the browser's back button is not left behind", async () => {
    const first = tune();
    const second = tune({ id: 2, title: "Ferryman", source: "Loose sheet" });
    const settings = [first, second];
    stubLibrary([{ ...first, settings }, { ...second, settings }]);
    const { router, history } = showApp("/?q=fox");
    const start = history.length;
    await userEvent.click(await screen.findByRole("button", { name: /Row Foxhunter/ }));
    await heading("Foxhunter");
    await userEvent.click(screen.getByRole("button", { name: "Loose sheet" }));
    await heading("Ferryman");
    // Another row while a tune is open (wide screens), then all the way back.
    await userEvent.click(screen.getByRole("button", { name: /Row Foxhunter/ }));
    await heading("Foxhunter");
    await userEvent.click(screen.getByRole("button", { name: "Back to results" }));
    await waitFor(() => expect(router.state.location.search).toEqual({ q: "fox" }));
    expect(history.location.state.__TSR_index).toBe(0);
    expect(history.length).toBe(start + 2);
  });
});
