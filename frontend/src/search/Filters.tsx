import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { getJson } from "../api/client";
import type { BookOut, Facets } from "../api/types";
import { bookName, typeName } from "../format";
import type { AppSearch } from "./params";

type Option = [value: string, label: string];

function Choice(props: {
  label: string;
  value: string;
  options: Option[];
  onChange: (value: string | undefined) => void;
}) {
  // A value from an old address must still show as chosen.
  const missing = props.value && !props.options.some(([value]) => value === props.value);
  return (
    <label>
      <span>{props.label}</span>
      <select value={props.value} onChange={(e) => props.onChange(e.target.value || undefined)}>
        <option value="">Any</option>
        {missing && <option value={props.value}>{props.value}</option>}
        {props.options.map(([value, label]) => (
          <option key={value} value={value}>
            {label}
          </option>
        ))}
      </select>
    </label>
  );
}

const same = (values: (string | number)[]): Option[] =>
  values.map((value) => [String(value), String(value)]);

export function Filters(props: { search: AppSearch; update: (patch: AppSearch) => void }) {
  const { search, update } = props;
  const [open, setOpen] = useState(false);
  const facets = useQuery({
    queryKey: ["facets"],
    queryFn: () => getJson<Facets>("/api/facets"),
  }).data;
  const books = useQuery({
    queryKey: ["books"],
    queryFn: () => getJson<BookOut[]>("/api/books"),
  }).data;
  const used = [
    search.type,
    search.time,
    search.composer,
    search.parts,
    search.book,
    search.checked,
  ].filter((value) => value !== undefined).length;

  return (
    <div className="filters" data-open={open}>
      <button className="filters-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        {used ? `Filters (${used})` : "Filters"}
      </button>
      <div className="filters-fields">
        <Choice
          label="Type"
          value={search.type ?? ""}
          options={(facets?.tune_types ?? []).map((t) => [t, typeName(t)])}
          onChange={(type) => update({ type })}
        />
        <Choice
          label="Time"
          value={search.time ?? ""}
          options={same(facets?.time_signatures ?? [])}
          onChange={(time) => update({ time })}
        />
        <Choice
          label="Composer"
          value={search.composer ?? ""}
          options={same(facets?.composers ?? [])}
          onChange={(composer) => update({ composer })}
        />
        <Choice
          label="Parts"
          value={String(search.parts ?? "")}
          options={same(facets?.parts ?? [])}
          onChange={(parts) => update({ parts: parts ? Number(parts) : undefined })}
        />
        <Choice
          label="Book"
          value={String(search.book ?? "")}
          options={[
            ...(books ?? []).map((b): Option => [String(b.id), bookName(b)]),
            ["loose", "Loose sheets only"],
          ]}
          onChange={(book) =>
            update({ book: book === "loose" ? "loose" : book ? Number(book) : undefined })
          }
        />
        <Choice
          label="Checked"
          value={search.checked === undefined ? "" : String(search.checked)}
          options={[
            ["true", "Checked"],
            ["false", "Not checked"],
          ]}
          onChange={(checked) => update({ checked: checked ? checked === "true" : undefined })}
        />
      </div>
    </div>
  );
}
