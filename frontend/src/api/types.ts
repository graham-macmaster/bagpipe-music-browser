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
  book: { id: string; page: number } | null; // where it starts on the shelf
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
  rotation: number; // degrees clockwise that the page was turned for the rest of this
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
  id: string;
  name: string;
  pages: number;
  tunes: number;
}

export interface BookTune {
  id: number;
  title: string;
  box: Rect;
}

export interface BookPage {
  page_id: number;
  number: number; // the page of the file
  printed: string | null;
  rotation: number; // degrees clockwise that the boxes and image are turned
  tunes: BookTune[];
}

export interface BookDetail {
  id: string;
  name: string;
  pages: BookPage[];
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

export interface Plan {
  pages: number;
  to_pay: number;
  cost_usd: number;
  batch: boolean;
  no_source: string[];
  can_read: boolean;
}

export type Selection =
  | { page_ids: number[] }
  | { book_id: string }
  | { job_id: number }
  | { older: true };

export interface Proposal {
  id: number;
  source_name: string;
  source_pages: number[];
}

export interface Boxed {
  title: string;
  box: Rect;
}

export interface ProposalDetail extends Proposal {
  pages: {
    page_id: number;
    source_page: number;
    old_boxes: Boxed[];
    new_boxes: Boxed[];
    new_image: boolean;
  }[];
  added: { title: string; tune_type: string | null }[];
  removed: { id: number; title: string }[];
  changed: {
    id: number;
    title: string;
    differences: { field: string; old: string; new: string }[];
  }[];
  kept_by_person: { id: number; title: string }[];
}

export interface ListOut {
  id: number;
  name: string;
  tunes: number;
}

export interface ListedTune {
  id: number;
  title: string;
  composer: string | null;
  tune_type: string | null;
}

export interface ListDetail {
  id: number;
  name: string;
  tunes: ListedTune[];
}

export interface Membership {
  id: number;
  name: string;
  member: boolean;
}
