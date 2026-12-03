import { useState } from "react";

import type { Rect, Segment } from "../api/types";

export const MISSING =
  "The sheet music for this page cannot be found. If you moved the output folder, " +
  "run bagpipe load on its new location.";

const percent = (fraction: number) => `${fraction * 100}%`;

/** How to place a page image so that a box of the crop's shape shows only the crop. */
export function cropStyle([x0, y0, x1, y1]: Rect, [width, height]: [number, number]) {
  return {
    ratio: ((x1 - x0) * width) / ((y1 - y0) * height),
    image: {
      width: percent(1 / (x1 - x0)),
      left: percent(-x0 / (x1 - x0)),
      top: percent(-y0 / (y1 - y0)),
    },
  };
}

export const imageUrl = (page: number) => `/api/pages/${page}/image`;

function Sheet({ segment, mode, label }: { segment: Segment; mode: Mode; label: string }) {
  const [failed, setFailed] = useState(false);
  const { crop, size, box } = segment;
  if (failed || !crop || !size) {
    return (
      <p className="notice" role="alert">
        {MISSING}
      </p>
    );
  }
  const image = (style?: object) => (
    <img src={imageUrl(segment.page_id)} alt={label} style={style} onError={() => setFailed(true)} />
  );
  if (mode === "tune") {
    const style = cropStyle(crop, size);
    return (
      <div className="sheet crop" style={{ aspectRatio: style.ratio }}>
        {image(style.image)}
      </div>
    );
  }
  const [x0, y0, x1, y1] = box;
  return (
    <div className="sheet page" style={{ aspectRatio: size[0] / size[1] }}>
      {image()}
      <div
        className="outline"
        data-testid="outline"
        style={{
          left: percent(x0),
          top: percent(y0),
          width: percent(x1 - x0),
          height: percent(y1 - y0),
        }}
      />
    </div>
  );
}

export type Mode = "tune" | "page";

export function SheetView({ segments, mode }: { segments: Segment[]; mode: Mode }) {
  if (segments.length === 0) {
    return (
      <p className="notice" role="alert">
        {MISSING}
      </p>
    );
  }
  return (
    <div className="sheets">
      {segments.map((segment, index) => (
        <Sheet
          key={`${segment.page_id}-${index}`}
          segment={segment}
          mode={mode}
          label={`Sheet music, page ${index + 1} of ${segments.length}`}
        />
      ))}
    </div>
  );
}
