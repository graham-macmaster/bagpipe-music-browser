import { type PointerEvent, useRef, useState } from "react";

import { ApiError, getJson } from "../api/client";
import type { BookPage, Rect } from "../api/types";
import { swiped, TAP, useZoomed } from "../tune/gestures";
import { imageUrl } from "../tune/SheetView";

const percent = (fraction: number) => `${fraction * 100}%`;
const place = ([x0, y0, x1, y1]: Rect) => ({
  left: percent(x0),
  top: percent(y0),
  width: percent(x1 - x0),
  height: percent(y1 - y0),
});

/** Why the image did not arrive, which an <img> cannot say itself. */
async function reason(url: string): Promise<string> {
  try {
    await getJson(url);
  } catch (error) {
    if (error instanceof ApiError) return `: ${error.message}`;
  }
  return "";
}

interface Props {
  page: BookPage;
  label: string;
  turn: (by: -1 | 1) => void;
  openTune: (tune: number) => void;
}

/** One whole page, fitted to its space, with a button over each tune on it. */
export function Page({ page, label, turn, openTune }: Props) {
  const [ratio, setRatio] = useState(0.7); // until the image says otherwise
  const [failed, setFailed] = useState<string>();
  const start = useRef<{ x: number; y: number }>(null);
  const dragged = useRef(false); // a drag must not also press the button it began on
  const url = imageUrl(page.page_id, page.rotation);
  const zoomed = useZoomed();

  function release(event: PointerEvent) {
    const from = start.current;
    start.current = null;
    if (!from || !event.isPrimary) return;
    const dx = event.clientX - from.x;
    const dy = event.clientY - from.y;
    dragged.current = Math.abs(dx) > TAP || Math.abs(dy) > TAP;
    const by = zoomed ? 0 : swiped(dx, dy);
    if (by) turn(by);
  }

  return (
    <div
      className="leaf"
      data-testid="leaf"
      data-zoomed={zoomed}
      onPointerDown={(event) => {
        dragged.current = false;
        if (event.isPrimary) start.current = { x: event.clientX, y: event.clientY };
      }}
      onPointerUp={release}
      onPointerCancel={() => (start.current = null)}
    >
      {failed !== undefined ? (
        <p className="notice" role="alert">
          This page cannot be shown{failed}.
        </p>
      ) : (
        <div
          className="sheet page"
          style={{ aspectRatio: ratio, width: `min(100cqw, ${ratio * 100}cqh)` }}
        >
          <img
            src={url}
            alt={label}
            draggable={false}
            onLoad={({ currentTarget: image }) => {
              if (image.naturalHeight) setRatio(image.naturalWidth / image.naturalHeight);
            }}
            onError={() => void reason(url).then(setFailed)}
          />
          {page.tunes.map((tune, index) => (
            <button
              key={`${tune.id}-${index}`}
              className="region"
              aria-label={tune.title}
              title={tune.title}
              style={place(tune.box)}
              onClick={() => {
                if (!dragged.current) openTune(tune.id);
              }}
            />
          ))}
        </div>
      )}
    </div>
  );
}
