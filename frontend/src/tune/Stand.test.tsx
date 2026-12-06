import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { showApp, stubLibrary } from "../test/app";
import { segment, tune } from "../test/tunes";
import { Stand } from "./Stand";

const pages = [segment(7), segment(8)];
const counter = () => screen.getByTestId("counter").textContent;
const shown = () => screen.getByRole("img", { name: /Sheet music/ }).getAttribute("src");
const surface = () => screen.getByTestId("surface");

function pointer(from: [number, number], to: [number, number] = from) {
  const at = ([clientX, clientY]: [number, number]) => ({ clientX, clientY, isPrimary: true });
  fireEvent.pointerDown(surface(), at(from));
  fireEvent.pointerUp(surface(), at(to));
}

const show = (onClose = () => undefined as void) =>
  render(<Stand segments={pages} onClose={onClose} />);

describe("music stand", () => {
  it.each(["ArrowRight", "ArrowDown", "PageDown", " "])(
    "turns forward on '%s' and stops at the last page",
    (key) => {
      show();
      expect(counter()).toBe("page 1 of 2");
      fireEvent.keyDown(window, { key });
      fireEvent.keyDown(window, { key });
      expect(counter()).toBe("page 2 of 2");
      expect(shown()).toBe("/api/pages/8/image");
    },
  );

  it.each(["ArrowLeft", "ArrowUp", "PageUp"])(
    "turns back on %s and stops at the first page",
    (key) => {
      show();
      fireEvent.keyDown(window, { key: "ArrowRight" });
      fireEvent.keyDown(window, { key });
      fireEvent.keyDown(window, { key });
      expect(counter()).toBe("page 1 of 2");
    },
  );

  it("turns on edge taps and swipes, not on a vertical drag or a middle tap", () => {
    vi.stubGlobal("innerWidth", 900);
    show();
    pointer([800, 300]);
    expect(counter()).toBe("page 2 of 2");
    pointer([100, 300]);
    expect(counter()).toBe("page 1 of 2");
    pointer([600, 300], [300, 310]);
    expect(counter()).toBe("page 2 of 2");
    pointer([300, 300], [600, 290]);
    expect(counter()).toBe("page 1 of 2");
    pointer([800, 100], [780, 500]);
    pointer([450, 300]);
    expect(counter()).toBe("page 1 of 2");
  });

  it("does not turn for a drag while zoomed in, which is panning", () => {
    vi.stubGlobal("visualViewport", Object.assign(new EventTarget(), { scale: 2 }));
    show();
    expect(surface()).toHaveAttribute("data-zoomed", "true");
    pointer([600, 300], [300, 310]);
    expect(counter()).toBe("page 1 of 2");
  });

  it("fades the controls after 3 seconds and brings them back on a middle tap", () => {
    vi.useFakeTimers();
    vi.stubGlobal("innerWidth", 900);
    show();
    const controls = screen.getByTestId("controls");
    expect(controls).toHaveAttribute("data-visible", "true");
    act(() => void vi.advanceTimersByTime(3000));
    expect(controls).toHaveAttribute("data-visible", "false");
    pointer([450, 300]);
    expect(controls).toHaveAttribute("data-visible", "true");
  });

  it("closes with Escape and the Close button", async () => {
    const onClose = vi.fn();
    show(onClose);
    fireEvent.keyDown(window, { key: "Escape" });
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("keeps the screen awake while open, if the browser allows", async () => {
    const release = vi.fn(() => Promise.resolve());
    const request = vi.fn(() => Promise.resolve({ release }));
    vi.stubGlobal("navigator", { wakeLock: { request } });
    const view = show();
    await act(() => Promise.resolve());
    fireEvent(document, new Event("visibilitychange"));
    await act(() => Promise.resolve());
    expect(request).toHaveBeenCalledTimes(2);
    view.unmount();
    expect(release).toHaveBeenCalled();
  });

  it.each([{}, { wakeLock: { request: () => Promise.reject(new Error("no")) } }])(
    "works when wake lock is absent or refused",
    async (navigator) => {
      vi.stubGlobal("navigator", navigator);
      show();
      await act(() => Promise.resolve());
      expect(counter()).toBe("page 1 of 2");
    },
  );

  it.each([
    [false, 1],
    [true, 0],
  ])("asks for full screen only without a touch screen (touch: %s)", (touch, times) => {
    // iPadOS treats keys from a page-turner pedal in full screen as suspicious.
    const request = vi.fn(() => Promise.resolve());
    HTMLElement.prototype.requestFullscreen = request;
    vi.stubGlobal("matchMedia", () => ({ matches: touch }));
    show();
    expect(request).toHaveBeenCalledTimes(times);
    delete (HTMLElement.prototype as Partial<HTMLElement>).requestFullscreen;
  });

  it("closes when the browser leaves full screen by itself", () => {
    const onClose = vi.fn();
    HTMLElement.prototype.requestFullscreen = () => Promise.resolve();
    vi.stubGlobal("matchMedia", () => ({ matches: false }));
    show(onClose);
    const element = screen.getByRole("dialog");
    Object.defineProperty(document, "fullscreenElement", { configurable: true, value: element });
    fireEvent(document, new Event("fullscreenchange"));
    expect(onClose).not.toHaveBeenCalled();
    Object.defineProperty(document, "fullscreenElement", { configurable: true, value: null });
    fireEvent(document, new Event("fullscreenchange"));
    expect(onClose).toHaveBeenCalledOnce();
    delete (HTMLElement.prototype as Partial<HTMLElement>).requestFullscreen;
  });

  it("opens from the tune and the back button closes it", async () => {
    stubLibrary([tune()]);
    const { router, history } = showApp("/?tune=1");
    await userEvent.click(await screen.findByRole("button", { name: "Full screen" }));
    expect(await screen.findByRole("dialog", { name: "Music stand" })).toBeInTheDocument();
    history.back();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await userEvent.click(screen.getByRole("button", { name: "Full screen" }));
    await userEvent.click(await screen.findByRole("button", { name: "Close" }));
    await waitFor(() => expect(router.state.location.search).toEqual({ tune: 1 }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("takes the keyboard, so Space turns the page instead of pressing what is behind", async () => {
    stubLibrary([tune({ segments: [segment(7), segment(8)] })]);
    showApp("/?tune=1");
    const opener = await screen.findByRole("button", { name: "Full screen" });
    await userEvent.click(opener);
    const stand = await screen.findByRole("dialog", { name: "Music stand" });
    await waitFor(() => expect(stand).toHaveFocus());
    await userEvent.keyboard(" ");
    expect(counter()).toBe("page 2 of 2");
    expect(opener.closest("[inert]")).not.toBeNull();
    expect(screen.getByRole("searchbox").closest("[inert]")).not.toBeNull();
    expect(stand.closest("[inert]")).toBeNull();
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(opener).toHaveFocus();
    expect(opener.closest("[inert]")).toBeNull();
  });

  it("closes in place when the address opened it directly", async () => {
    stubLibrary([tune()]);
    const { router } = showApp("/?tune=1&stand=true");
    await userEvent.click(await screen.findByRole("button", { name: "Close" }));
    await waitFor(() => expect(router.state.location.search).toEqual({ tune: 1 }));
  });
});
