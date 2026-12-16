import type { Segment, TuneDetail } from "../api/types";

export const segment = (page: number, extra: Partial<Segment> = {}): Segment => ({
  page_id: page,
  box: [0.1, 0.2, 0.9, 0.6],
  crop: [0.1, 0.2, 0.9, 0.6],
  size: [1000, 2000],
  rotation: 0,
  ...extra,
});

export function tune(extra: Partial<TuneDetail> = {}): TuneDetail {
  const base = {
    id: 1,
    identity_id: 1,
    title: "Foxhunter",
    alt_titles: [],
    composer: "Ann Gray",
    arranger: null,
    tune_type: "reel",
    time_signature: "2/2",
    parts: null,
    reviewed: false,
    flags: [],
    source: "Guards, p. 4",
    book: null,
  };
  return {
    ...base,
    segments: [segment(7)],
    settings: [{ ...base }],
    pdf_available: true,
    problem: null,
    rebuildable: false,
    flag: null,
    ...extra,
  };
}
