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
}

export interface DriveState {
  configured: boolean;
  connected: boolean;
  can_manage: boolean;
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
