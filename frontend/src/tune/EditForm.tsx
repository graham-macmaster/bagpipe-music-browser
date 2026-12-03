import { useQueryClient } from "@tanstack/react-query";
import { useBlocker } from "@tanstack/react-router";
import { type FormEvent, useRef, useState } from "react";

import { send } from "../api/client";
import type { TuneDetail, TunePatch } from "../api/types";
import { typeName } from "../format";
import type { AppSearch } from "../search/params";

/** extraction.types.TuneType */
const TYPES = [
  "march",
  "retreat_march",
  "strathspey",
  "reel",
  "jig",
  "hornpipe",
  "slow_air",
  "piobaireachd",
  "waltz",
  "polka",
  "other",
];
const MAX_PARTS = 40;

export interface FormState {
  title: string;
  composer: string;
  tune_type: string;
  time_signature: string;
  parts: string;
  reviewed: boolean;
}

const toForm = (tune: TuneDetail): FormState => ({
  title: tune.title,
  composer: tune.composer ?? "",
  tune_type: tune.tune_type ?? "",
  time_signature: tune.time_signature ?? "",
  parts: tune.parts === null ? "" : String(tune.parts),
  reviewed: tune.reviewed,
});

function problemWith(form: FormState): string | undefined {
  if (!form.title.trim()) return "A tune needs a title.";
  const parts = form.parts.trim();
  if (parts && !(/^\d+$/.test(parts) && Number(parts) >= 1 && Number(parts) <= MAX_PARTS)) {
    return `Parts must be a number from 1 to ${MAX_PARTS}, or empty.`;
  }
}

/** Only what the person changed, so that untouched fields can still be read afresh. */
export function changedFields(initial: TuneDetail, form: FormState): TunePatch {
  const before = toForm(initial);
  const changed: TunePatch = {};
  const differs = (name: keyof FormState) => form[name] !== before[name];
  if (differs("title")) changed.title = form.title.trim();
  if (differs("composer")) changed.composer = form.composer.trim() || null;
  if (differs("tune_type")) changed.tune_type = form.tune_type || null;
  if (differs("time_signature")) changed.time_signature = form.time_signature.trim() || null;
  if (differs("parts")) changed.parts = form.parts.trim() ? Number(form.parts) : null;
  if (differs("reviewed")) changed.reviewed = form.reviewed;
  return changed;
}

export function EditForm(props: { tune: TuneDetail; onDone: () => void }) {
  // Copied once: a refetch must not overwrite what is being typed.
  const [initial] = useState(props.tune);
  const [form, setForm] = useState(() => toForm(initial));
  const [problem, setProblem] = useState<string>();
  const [busy, setBusy] = useState(false);
  const saving = useRef(false);
  const queries = useQueryClient();
  const dirty = Object.keys(changedFields(initial, form)).length > 0;

  useBlocker({
    shouldBlockFn: ({ current, next }) => {
      const from = current.search as AppSearch;
      const to = next.search as AppSearch;
      const leaving = from.tune !== to.tune || current.pathname !== next.pathname;
      return dirty && leaving && !window.confirm("Leave without saving your changes?");
    },
    enableBeforeUnload: () => dirty,
  });

  const set = (patch: Partial<FormState>) => setForm((old) => ({ ...old, ...patch }));
  const input = (name: "title" | "composer" | "time_signature" | "parts") => ({
    value: form[name],
    onChange: (event: { target: { value: string } }) => set({ [name]: event.target.value }),
  });

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (saving.current) return;
    const wrong = problemWith(form);
    setProblem(wrong);
    if (wrong) return;
    const changes = changedFields(initial, form);
    if (Object.keys(changes).length === 0) return props.onDone();
    saving.current = true;
    setBusy(true);
    try {
      const saved = await send<TuneDetail>("PATCH", `/api/tunes/${initial.id}`, changes);
      queries.setQueryData(["tune", initial.id], saved);
      for (const key of ["search", "facets", "tune"]) {
        void queries.invalidateQueries({ queryKey: [key] });
      }
      props.onDone();
    } catch (error) {
      setProblem(`Not saved: ${error instanceof Error ? error.message : "something went wrong"}`);
      saving.current = false;
      setBusy(false);
    }
  }

  return (
    <form className="edit" aria-label="Edit details" noValidate onSubmit={(event) => void submit(event)}>
      <label className="wide">
        Title
        <input {...input("title")} maxLength={200} />
      </label>
      <label className="wide">
        Composer
        <input {...input("composer")} maxLength={200} />
      </label>
      <label>
        Type
        <select value={form.tune_type} onChange={(e) => set({ tune_type: e.target.value })}>
          <option value="">Not set</option>
          {TYPES.map((type) => (
            <option key={type} value={type}>
              {typeName(type)}
            </option>
          ))}
        </select>
      </label>
      <label>
        Time signature
        <input {...input("time_signature")} maxLength={20} autoCapitalize="off" />
      </label>
      <label>
        Parts
        <input {...input("parts")} inputMode="numeric" maxLength={4} />
      </label>
      <label className="check">
        <input
          type="checkbox"
          checked={form.reviewed}
          onChange={(e) => set({ reviewed: e.target.checked })}
        />
        I have checked this tune
      </label>
      {problem && (
        <p className="wide" role="alert">
          {problem}
        </p>
      )}
      <div className="wide buttons">
        <button type="submit" disabled={busy}>
          {busy ? "Saving..." : "Save"}
        </button>
        <button type="button" disabled={busy} onClick={props.onDone}>
          Cancel
        </button>
      </div>
    </form>
  );
}
