import { type PointerEvent, type RefObject, useEffect, useRef, useState } from "react";

import type { Segment } from "../api/types";
import { swiped, TAP, useZoomed } from "./gestures";
import { imageUrl, Sheet, SheetMissing } from "./SheetView";

const FADE_AFTER = 3000;
const NEXT = ["ArrowRight", "ArrowDown", "PageDown", " "];
const PREVIOUS = ["ArrowLeft", "ArrowUp", "PageUp"];

/** Ask the screen to stay on. Browsers allow this only on secure connections. */
function useWakeLock() {
  useEffect(() => {
    let lock: WakeLockSentinel | undefined;
    let closed = false;
    const request = () => {
      if (document.visibilityState !== "visible") return;
      void navigator.wakeLock?.request("screen").then(
        (got) => {
          if (closed) void got.release();
          else lock = got;
        },
        () => undefined,
      );
    };
    request();
    document.addEventListener("visibilitychange", request);
    return () => {
      closed = true;
      document.removeEventListener("visibilitychange", request);
      void lock?.release();
    };
  }, []);
}

/** Hide the browser's own bars where that does no harm. */
function useFullscreen(element: RefObject<HTMLElement | null>, onLeft: () => void) {
  useEffect(() => {
    // Not on touch screens: iPadOS interrupts full screen when a pedal sends keys.
    if (window.matchMedia?.("(pointer: coarse)").matches) return;
    let entered = false;
    const changed = () => {
      if (document.fullscreenElement) entered = true;
      else if (entered) onLeft(); // Escape leaves full screen without telling us.
    };
    document.addEventListener("fullscreenchange", changed);
    void element.current?.requestFullscreen?.().catch(() => undefined);
    return () => {
      document.removeEventListener("fullscreenchange", changed);
      if (document.fullscreenElement) void document.exitFullscreen().catch(() => undefined);
    };
  }, [element, onLeft]);
}

/** Hold the keyboard while open: nothing behind can be focused or pressed. */
function useModal(element: RefObject<HTMLElement | null>) {
  const [opener] = useState(() => document.activeElement);
  useEffect(() => {
    const covered: Element[] = [];
    for (let node = element.current; node?.parentElement; node = node.parentElement) {
      for (const other of node.parentElement.children) {
        if (other !== node && !other.hasAttribute("inert")) covered.push(other);
      }
    }
    covered.forEach((other) => other.setAttribute("inert", ""));
    element.current?.focus({ preventScroll: true });
    return () => {
      covered.forEach((other) => other.removeAttribute("inert"));
      if (opener instanceof HTMLElement) opener.focus({ preventScroll: true });
    };
  }, [element, opener]);
}

export function Stand({ segments, onClose }: { segments: Segment[]; onClose: () => void }) {
  const [wanted, setPage] = useState(0);
  const [visible, setVisible] = useState(true);
  const [woken, setWoken] = useState(0);
  const start = useRef<{ x: number; y: number }>(null);
  const last = Math.max(0, segments.length - 1);
  const page = Math.min(wanted, last);
  const turn = (by: number) => setPage(Math.max(0, Math.min(last, page + by)));
  useWakeLock();
  const root = useRef<HTMLDivElement>(null);
  useModal(root);
  useFullscreen(root, onClose);

  useEffect(() => {
    const timer = setTimeout(() => setVisible(false), FADE_AFTER);
    return () => clearTimeout(timer);
  }, [woken]);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      // Space on a focused button presses it.
      if (event.key === " " && event.target instanceof HTMLButtonElement) return;
      const by = NEXT.includes(event.key) ? 1 : PREVIOUS.includes(event.key) ? -1 : 0;
      if (by) {
        event.preventDefault();
        setPage((old) => Math.max(0, Math.min(last, old + by)));
      } else if (event.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [last, onClose]);

  const zoomed = useZoomed();

  function release(event: PointerEvent) {
    const from = start.current;
    start.current = null;
    if (!from || !event.isPrimary) return;
    const dx = event.clientX - from.x;
    const dy = event.clientY - from.y;
    const by = zoomed ? 0 : swiped(dx, dy);
    if (by) return turn(by);
    if (Math.abs(dx) > TAP || Math.abs(dy) > TAP) return;
    if (event.clientX < window.innerWidth / 3) return turn(-1);
    if (event.clientX > (window.innerWidth * 2) / 3) return turn(1);
    setVisible(true);
    setWoken((n) => n + 1);
  }

  const segment = segments[page];
  return (
    <div ref={root} tabIndex={-1} className="stand" role="dialog" aria-modal="true" aria-label="Music stand">
      <div
        className="stand-surface"
        data-testid="surface"
        data-zoomed={zoomed}
        onPointerDown={(event) => {
          if (event.isPrimary) start.current = { x: event.clientX, y: event.clientY };
        }}
        onPointerUp={release}
        onPointerCancel={() => (start.current = null)}
      >
        {segment ? (
          <Sheet
            key={page}
            segment={segment}
            mode="tune"
            fit
            label={`Sheet music, page ${page + 1} of ${segments.length}`}
          />
        ) : (
          <SheetMissing />
        )}
      </div>
      <div className="stand-controls" data-testid="controls" data-visible={visible}>
        <button onClick={onClose}>Close</button>
        <span data-testid="counter">{`page ${page + 1} of ${Math.max(1, segments.length)}`}</span>
      </div>
      {/* Fetched ahead so that turning is immediate. */}
      {[segments[page - 1], segments[page + 1]].map(
        (near, side) =>
          near && <link key={side} rel="preload" as="image" href={imageUrl(near.page_id, near.rotation)} />,
      )}
    </div>
  );
}
