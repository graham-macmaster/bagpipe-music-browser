import { useState } from "react";

import type { Rect, Segment } from "../api/types";

export const MISSING =
  "The sheet music for this page cannot be found. If you moved the output folder, " +
  "run bagpipe load on its new location. If it was in Google Drive, add the file again.";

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

/** The query only gives a turned page a name of its own, so that no cache holds the old one. */
export const imageUrl = (page: number, rotation = 0) =>
  `/api/pages/${page}/image${rotation ? `?turned=${rotation}` : ""}`;

export function SheetMissing() {
  return (
    <p className="notice" role="alert">
      {MISSING}
    </p>
  );
}

/** `fit` sizes a cropped sheet to be seen whole within its container. */
export function Sheet(props: { segment: Segment; mode: Mode; label: string; fit?: boolean }) {
  const { segment, mode, label, fit } = props;
  const [failed, setFailed] = useState(false);
  const { crop, size, box } = segment;
  if (failed || !crop || !size) return <SheetMissing />;
  const image = (style?: object) => (
    <img src={imageUrl(segment.page_id, segment.rotation)} alt={label} style={style} onError={() => setFailed(true)} />
  );
  if (mode === "tune") {
    const style = cropStyle(crop, size);
    return (
      <div
        className="sheet crop"
        style={{
          aspectRatio: style.ratio,
          width: fit ? `min(100cqw, ${style.ratio * 100}cqh)` : undefined,
        }}
      >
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

/** `explained`: the reason pages cannot be shown is already on screen. */
export function SheetView(props: { segments: Segment[]; mode: Mode; explained?: boolean }) {
  const { segments, mode, explained } = props;
  if (segments.length === 0) return <SheetMissing />;
  return (
    <div className="sheets">
      {segments.map((segment, index) =>
        explained && !segment.crop ? null : (
        <Sheet
          key={`${segment.page_id}-${index}`}
          segment={segment}
          mode={mode}
          label={`Sheet music, page ${index + 1} of ${segments.length}`}
        />
        ),
      )}
    </div>
  );
}
