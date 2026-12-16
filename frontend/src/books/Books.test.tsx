import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { BookDetail, BookTune } from "../api/types";
import { showApp, stubLibrary } from "../test/app";
import { type Handler, json } from "../test/server";
import { tune } from "../test/tunes";

const ID = "a".repeat(64);
const onPage: Record<number, BookTune[]> = {
  3: [{ id: 1, title: "Foxhunter", box: [0.1, 0.1, 0.9, 0.4] }],
  7: [{ id: 1, title: "Foxhunter", box: [0.1, 0.5, 0.9, 0.9] }],
};
const book: BookDetail = {
  id: ID,
  name: "Guards",
  pages: Array.from({ length: 12 }, (_, i) => ({
    page_id: 100 + i + 1,
    number: i + 1,
    printed: i === 2 ? "31" : null,
    rotation: 0,
    tunes: onPage[i + 1] ?? [],
  })),
};

const library = (more: Record<string, Handler> = {}) =>
  stubLibrary([tune()], {
    "GET /api/books": () => json([{ id: ID, name: "Guards", pages: 12, tunes: 2 }]),
    [`GET /api/books/${ID}`]: () => json(book),
    ...more,
  });
const at = (page: number) => `/?view=books&open=${ID}&page=${page}`;
const shows = (page: number) =>
  waitFor(() => {
    expect(screen.getByRole("img", { name: `Page ${page} of Guards` })).toHaveAttribute(
      "src",
      `/api/pages/${100 + page}/image`,
    );
  });
const press = (name: string) => userEvent.click(screen.getByRole("button", { name }));
const inPane = () => within(screen.getByRole("main")).findByRole("button", { name: /Guards/ });
const field = () => screen.getByRole("spinbutton", { name: "Page" });

describe("books", () => {
  it("are listed from the top of the main screen, and open at page 1", async () => {
    library();
    const { router } = showApp();
    await userEvent.click(await screen.findByRole("button", { name: "Books" }));
    const entry = await inPane();
    expect(entry).toHaveTextContent("12 pages, 2 tunes");
    await userEvent.click(entry);
    await shows(1);
    screen.getByText("of 12");
    expect(router.state.location.search).toEqual({ view: "books", open: ID, page: 1 });
  });

  it("turn with buttons and keys, and stop at the ends", async () => {
    library();
    showApp(at(1));
    await shows(1);
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    await press("Next");
    await shows(2);
    fireEvent.keyDown(window, { key: "ArrowRight" });
    await shows(3);
    screen.getByText("(printed 31)");
    fireEvent.keyDown(window, { key: "ArrowLeft" });
    await shows(2);
    await userEvent.clear(field());
    await userEvent.type(field(), "12{Enter}");
    await shows(12);
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("jump to a typed page, kept within the book", async () => {
    library();
    showApp(at(2));
    await shows(2);
    await userEvent.clear(field());
    await userEvent.type(field(), "99{Enter}");
    await shows(12);
    expect(field()).toHaveValue(12);
    await userEvent.clear(field());
    await userEvent.tab();
    expect(field()).toHaveValue(12);
  });

  it("go to a random other page that has tunes", async () => {
    library();
    showApp(at(3));
    await shows(3);
    await press("Random page");
    await shows(7);
    await press("Random page");
    await shows(3);
  });

  it("cannot pick a random page when no other has tunes", async () => {
    const bare = { ...book, pages: book.pages.map((p) => ({ ...p, tunes: [] })) };
    library({ [`GET /api/books/${ID}`]: () => json(bare) });
    showApp(at(1));
    await shows(1);
    expect(screen.getByRole("button", { name: "Random page" })).toBeDisabled();
  });

  it("open a tune tapped on the page", async () => {
    library();
    const { router } = showApp(at(3));
    await userEvent.click(await screen.findByRole("button", { name: "Foxhunter" }));
    await screen.findByRole("heading", { name: "Foxhunter" });
    expect(router.state.location.search).toEqual({ open: ID, page: 3, tune: 1 });
  });

  it("turn, and open nothing, for a swipe that starts on a tune", async () => {
    library();
    const { router } = showApp(at(3));
    const region = await screen.findByRole("button", { name: "Foxhunter" });
    const finger = (clientX: number) => ({ clientX, clientY: 300, isPrimary: true });
    fireEvent.pointerDown(region, finger(600));
    fireEvent.pointerUp(region, finger(300));
    fireEvent.click(region);
    await shows(4);
    expect(router.state.location.search).toEqual({ view: "books", open: ID, page: 4 });
  });

  it("do not turn for a drag while zoomed in, which is panning", async () => {
    vi.stubGlobal("visualViewport", Object.assign(new EventTarget(), { scale: 2 }));
    library();
    showApp(at(3));
    await shows(3);
    const leaf = screen.getByTestId("leaf");
    expect(leaf).toHaveAttribute("data-zoomed", "true");
    const finger = (clientX: number) => ({ clientX, clientY: 300, isPrimary: true });
    fireEvent.pointerDown(leaf, finger(600));
    fireEvent.pointerUp(leaf, finger(300));
    await new Promise((done) => setTimeout(done, 20));
    await shows(3);
  });

  it("show the last page for a page past the end", async () => {
    library();
    showApp(at(99));
    await shows(12);
  });

  it("say when there is no such book", async () => {
    library({ [`GET /api/books/${ID}`]: () => json({ detail: "there is no such book" }, 404) });
    const { router } = showApp(at(1));
    await screen.findByText("There is no such book.");
    await press("Back to books");
    await inPane();
    expect(router.state.location.search).toEqual({ view: "books" });
  });

  it("say why a page cannot be shown, and still turn", async () => {
    library({
      "GET /api/pages/101/image": () => json({ detail: "connect Google Drive again" }, 503),
    });
    showApp(at(1));
    fireEvent.error(await screen.findByRole("img", { name: "Page 1 of Guards" }));
    await screen.findByText("This page cannot be shown: connect Google Drive again.");
    await press("Next");
    await shows(2);
    expect(screen.queryByText(/cannot be shown/)).toBeNull();
  });

  it("can be renamed, and the new name shows everywhere", async () => {
    let name = "Guards";
    const calls = library({
      [`GET /api/books/${ID}`]: () => json({ ...book, name }),
      [`PUT /api/books/${ID}/name`]: (_, body) => {
        name = (body as { name: string }).name;
        return json({ ...book, name });
      },
    });
    showApp(at(1));
    await shows(1);
    await press("Rename");
    const field = screen.getByRole("textbox", { name: "Book name" });
    expect(field).toHaveValue("Guards");
    const before = calls.filter((c) => c.url.pathname === "/api/search").length;
    await userEvent.clear(field);
    await userEvent.type(field, "Pipe Major's{Enter}");
    await screen.findByRole("heading", { name: "Pipe Major's" });
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({ name: "Pipe Major's" });
    await waitFor(() => {
      expect(calls.filter((c) => c.url.pathname === "/api/search").length).toBeGreaterThan(before);
    });
  });

  it.each(["Cancel", "{Escape}"])("send nothing when renaming ends with %s", async (how) => {
    const calls = library();
    showApp(at(1));
    await shows(1);
    await press("Rename");
    await userEvent.type(screen.getByRole("textbox", { name: "Book name" }), "x");
    if (how === "Cancel") await press("Cancel");
    else await userEvent.keyboard(how);
    expect(screen.queryByRole("textbox", { name: "Book name" })).toBeNull();
    expect(calls.some((c) => c.method === "PUT")).toBe(false);
  });

  it("are returned to, at the same page, from a tune opened on it", async () => {
    library();
    const { router } = showApp(at(3));
    await userEvent.click(await screen.findByRole("button", { name: "Foxhunter" }));
    await userEvent.click(await screen.findByRole("button", { name: "Back to the book" }));
    await shows(3);
    expect(router.state.location.search).toEqual({ view: "books", open: ID, page: 3 });
  });

  it("are forgotten once a tune is chosen from the list", async () => {
    library();
    const { router } = showApp(at(3));
    await shows(3);
    await userEvent.click(screen.getByRole("button", { name: /Row Foxhunter/ }));
    await screen.findByRole("button", { name: "Back to results" });
    expect(router.state.location.search).toEqual({ tune: 1 });
  });

  it("leave the arrow keys to whatever is being typed in", async () => {
    vi.stubGlobal("innerWidth", 1280);
    library();
    showApp(at(2));
    await shows(2);
    fireEvent.keyDown(screen.getByRole("searchbox"), { key: "ArrowRight" });
    await new Promise((done) => setTimeout(done, 20));
    await shows(2);
  });
});
