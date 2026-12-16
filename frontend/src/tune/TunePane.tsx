import { useQuery } from "@tanstack/react-query";
import { useRouter } from "@tanstack/react-router";
import { useCallback, useRef, useState } from "react";

import { ApiError, getJson } from "../api/client";
import type { TuneDetail } from "../api/types";
import { typeName } from "../format";
import type { AppSearch } from "../search/params";
import { EditForm } from "./EditForm";
import { Flag } from "./Flag";
import { TuneLists } from "./TuneLists";
import { explains, Problem } from "./Problem";
import { Rotate } from "./Rotate";
import { type Mode, SheetView } from "./SheetView";
import { Stand } from "./Stand";

export interface PaneProps {
  tuneId: number;
  search: AppSearch;
  update: (patch: AppSearch, options?: { replace?: boolean }) => void;
}

function Facts({ tune }: { tune: TuneDetail }) {
  const parts =
    tune.parts === null ? "parts not set" : `${tune.parts} ${tune.parts === 1 ? "part" : "parts"}`;
  const facts = [
    tune.tune_type && typeName(tune.tune_type),
    tune.time_signature,
    tune.composer,
    parts,
  ].filter(Boolean);
  return (
    <div data-testid="facts">
      <h1>{tune.title}</h1>
      {tune.alt_titles.length > 0 && <p className="alt">{tune.alt_titles.join(", ")}</p>}
      <p>{facts.join(", ")}</p>
      <p className="source">
        {tune.source}
        {!tune.reviewed && <em className="mark">unreviewed</em>}
      </p>
    </div>
  );
}

export function TunePane({ tuneId, search, update }: PaneProps) {
  const [mode, setMode] = useState<Mode>("tune");
  const [editing, setEditing] = useState(false);
  const history = useRouter().history;
  const opened = useRef(false); // whether the stand added a history entry
  const openStand = () => {
    opened.current = true;
    update({ stand: true }, { replace: false });
  };
  const closeStand = useCallback(() => {
    if (opened.current) history.back();
    else update({ stand: undefined });
    opened.current = false;
  }, [history, update]);
  const query = useQuery({
    queryKey: ["tune", tuneId],
    queryFn: () => getJson<TuneDetail>(`/api/tunes/${tuneId}`),
  });
  const backToResults = () => {
    const { toList } = history.location.state;
    if (toList) history.go(-toList);
    else update({ tune: undefined, stand: undefined }); // opened straight from an address
  };
  // Opened from a page or a list: on every width, as that is nowhere else on screen.
  const origin = search.open
    ? { label: "Back to the book", view: "books" as const }
    : search.list
      ? { label: "Back to the list", view: "lists" as const }
      : undefined;
  const back = origin ? (
    <button
      onClick={() => {
        if (history.location.state.toList) backToResults();
        else update({ view: origin.view, tune: undefined, stand: undefined });
      }}
    >
      {origin.label}
    </button>
  ) : (
    <button className="back" onClick={backToResults}>
      Back to results
    </button>
  );

  const gone = query.error instanceof ApiError && query.error.status === 404;
  // Never take a half-filled form away; saving it will say what is wrong.
  if ((gone && !editing) || !query.data) {
    return (
      <div className="notice">
        {back}
        {gone ? (
          <p>This tune is no longer in the library.</p>
        ) : query.isError ? (
          <>
            <p role="alert">{query.error.message}</p>
            <button onClick={() => void query.refetch()}>Try again</button>
          </>
        ) : (
          <p>Loading...</p>
        )}
      </div>
    );
  }

  const tune = query.data;
  const toggle = (value: Mode, label: string) => (
    <button aria-pressed={mode === value} onClick={() => setMode(value)}>
      {label}
    </button>
  );
  return (
    <article className="tune">
      <header>
        {editing ? (
          <EditForm tune={tune} onDone={() => setEditing(false)} />
        ) : (
          <>
            {back}
            <Facts tune={tune} />
            {tune.settings.length > 1 && (
              <div className="buttons" role="group" aria-label="Sources">
                {tune.settings.map((setting) => (
                  <button
                    key={setting.id}
                    aria-pressed={setting.id === tune.id}
                    onClick={() => update({ tune: setting.id })}
                  >
                    {setting.source}
                  </button>
                ))}
              </div>
            )}
            <div className="buttons">
              {toggle("tune", "Just the tune")}
              {toggle("page", "Whole page")}
              <Rotate segments={tune.segments} />
              <button onClick={() => setEditing(true)}>Edit details</button>
              <button onClick={openStand}>Full screen</button>
              {tune.book && (
                <button
                  onClick={() => {
                    const { id: open, page } = tune.book!;
                    update(
                      { view: "books", open, page, tune: undefined, stand: undefined },
                      { replace: false },
                    );
                  }}
                >
                  Open in book
                </button>
              )}
              {tune.pdf_available && (
                <a className="button" href={`/api/tunes/${tune.id}/pdf`} target="_blank">
                  Open PDF
                </a>
              )}
            </div>
          </>
        )}
      </header>
      <Problem tune={tune} retry={() => void query.refetch()} />
      {!editing && <TuneLists key={tune.id} tune={tune} />}
      {!editing && <Flag key={tune.id} tune={tune} />}
      <SheetView segments={tune.segments} mode={mode} explained={explains(tune)} />
      {search.stand && !editing && <Stand segments={tune.segments} onClose={closeStand} />}
    </article>
  );
}
