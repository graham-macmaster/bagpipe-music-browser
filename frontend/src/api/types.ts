/** Mirrors backend/src/bagpipe/api/schemas.py. */

export interface Setting {
  id: number;
  identity_id: number;
  title: string;
  alt_titles: string[];
  composer: string | null;
  arranger: string | null;
  tune_type: string | null;
  time_signature: string | null;
  parts: number | null;
  reviewed: boolean;
  flags: string[];
  source: string;
}

export interface Result {
  identity_id: number;
  title: string;
  composer: string | null;
  tune_type: string | null;
  setting_count: number;
  settings: Setting[];
}

export interface Results {
  total: number;
  results: Result[];
}

export type Rect = [number, number, number, number];

export interface Segment {
  page_id: number;
  box: Rect;
  crop: Rect | null;
  size: [number, number] | null;
}

export interface TuneDetail extends Setting {
  segments: Segment[];
  settings: Setting[];
  pdf_available: boolean;
  problem: "missing" | "reconnect" | "offline" | null;
  rebuildable: boolean;
  flag: string | null;
}

export interface DriveState {
  configured: boolean;
  connected: boolean;
  can_manage: boolean;
}

export interface FlaggedPage {
  page_id: number;
  source_name: string;
  source_page: number;
  rereadable: boolean;
  tunes: { id: number; title: string; note: string }[];
}

export interface BookOut {
  id: number;
  title: string;
  volume: string | null;
  is_partial: boolean;
}

export interface Facets {
  composers: string[];
  tune_types: string[];
  time_signatures: string[];
  parts: number[];
}

export type TunePatch = Partial<
  Pick<Setting, "title" | "composer" | "tune_type" | "time_signature" | "parts" | "reviewed">
>;

export interface PickerSettings {
  token: string;
  api_key: string;
  app_id: string;
}

export interface Inspected {
  file_id: string;
  name: string;
  sha256: string;
  pages: number;
  already: boolean;
  problem: string | null;
}

export interface Inspection {
  files: Inspected[];
  can_read: boolean;
}

export interface Estimate {
  cost_usd: number;
  batch: boolean;
}

export type Hint = "auto" | "book" | "loose";

export interface Job {
  id: number;
  name: string;
  kind: string;
  state: "waiting" | "reading" | "sending" | "batch" | "paused" | "failed" | "stopped" | "done";
  reason: string | null;
  done_pages: number;
  total_pages: number;
  tunes: number;
  failed: number[];
  spent_usd: number;
  limit_usd: number;
}
