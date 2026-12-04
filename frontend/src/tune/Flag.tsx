import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { send } from "../api/client";
import type { TuneDetail } from "../api/types";

/** "This is wrong": a mark to come back to, from any device. */
export function Flag({ tune }: { tune: TuneDetail }) {
  const queries = useQueryClient();
  const [note, setNote] = useState<string>(); // set while writing
  const save = useMutation({
    mutationFn: (value: string | null) =>
      value === null
        ? send<TuneDetail>("DELETE", `/api/tunes/${tune.id}/flag`)
        : send<TuneDetail>("PUT", `/api/tunes/${tune.id}/flag`, { note: value }),
    onSuccess: (updated) => {
      queries.setQueryData(["tune", tune.id], updated);
      void queries.invalidateQueries({ queryKey: ["flags"] });
      setNote(undefined);
    },
  });
  return (
    <div className="flag">
      {note !== undefined ? (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            save.mutate(note);
          }}
        >
          <label>
            What is wrong? (optional)
            <input
              autoFocus
              maxLength={500}
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
          </label>
          <div className="buttons">
            <button type="submit" disabled={save.isPending}>
              Mark as wrong
            </button>
            <button type="button" onClick={() => setNote(undefined)}>
              Cancel
            </button>
          </div>
        </form>
      ) : tune.flag === null ? (
        <button onClick={() => setNote("")}>This is wrong</button>
      ) : (
        <>
          <p>{tune.flag ? `Marked as wrong: ${tune.flag}` : "Marked as wrong"}</p>
          <div className="buttons">
            <button onClick={() => setNote(tune.flag ?? "")}>Change note</button>
            <button disabled={save.isPending} onClick={() => save.mutate(null)}>
              Take back
            </button>
          </div>
        </>
      )}
      {save.error && <p role="alert">{save.error.message}</p>}
    </div>
  );
}
