import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ApiError, send } from "../api/client";
import type { ListDetail } from "../api/types";
import { typeName } from "../format";
import { refreshLists, useList } from "./useLists";

/** One list: its tunes in order, and the means to change it. */
export function ListScreen({
  id,
  back,
  openTune,
}: {
  id: number;
  back: () => void;
  openTune: (tune: number) => void;
}) {
  const queries = useQueryClient();
  const { data: list, error } = useList(id);
  const [typed, setTyped] = useState<string>();
  const changed = async (updated: ListDetail) => {
    queries.setQueryData(["list", id], updated);
    await refreshLists(queries);
  };
  const move = useMutation({
    mutationFn: ({ tune, position }: { tune: number; position: number }) =>
      send<ListDetail>("PUT", `/api/lists/${id}/tunes/${tune}`, { position }),
    onSuccess: changed,
  });
  const remove = useMutation({
    mutationFn: (tune: number) => send<ListDetail>("DELETE", `/api/lists/${id}/tunes/${tune}`),
    onSuccess: changed,
  });
  const rename = useMutation({
    mutationFn: (name: string) => send<ListDetail>("PUT", `/api/lists/${id}/name`, { name }),
    onSuccess: async (updated) => {
      await changed(updated);
      setTyped(undefined);
    },
  });
  const drop = useMutation({
    mutationFn: () => send("DELETE", `/api/lists/${id}`),
    onSuccess: async () => {
      queries.removeQueries({ queryKey: ["list", id] });
      await refreshLists(queries);
      back();
    },
  });

  const backButton = (
    <button onClick={back}>
      Back to lists
    </button>
  );
  if (error) {
    return (
      <div className="add">
        {backButton}
        <p role="alert">
          {error instanceof ApiError && error.status === 404
            ? "There is no such list."
            : error.message}
        </p>
      </div>
    );
  }
  if (!list) return <div className="add">{backButton}</div>;

  // Kept focusable, not disabled, so that a keyboard user is not dropped out of the list.
  const failure = move.error ?? remove.error ?? drop.error;
  return (
    <div className="add">
      {backButton}
      {typed === undefined ? (
        <header className="list-head">
          <h1>{list.name}</h1>
          <button
            onClick={() => {
              rename.reset();
              setTyped(list.name);
            }}
          >
            Rename
          </button>
          <button
            disabled={drop.isPending}
            onClick={() => {
              if (window.confirm(`Delete ${list.name}? The tunes stay in the library.`)) {
                drop.mutate();
              }
            }}
          >
            Delete list
          </button>
        </header>
      ) : (
        <form
          className="rename"
          onSubmit={(event) => {
            event.preventDefault();
            rename.mutate(typed);
          }}
          onKeyDown={(event) => {
            if (event.key === "Escape") setTyped(undefined);
          }}
        >
          <input
            aria-label="List name"
            autoFocus
            maxLength={100}
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
          />
          <button type="submit" disabled={rename.isPending}>
            Save
          </button>
          <button type="button" onClick={() => setTyped(undefined)}>
            Cancel
          </button>
          {rename.error && <p role="alert">{rename.error.message}</p>}
        </form>
      )}
      {failure && <p role="alert">{failure.message}</p>}
      {list.tunes.length === 0 && (
        <p>No tunes in this list yet. Add them from a tune&apos;s page.</p>
      )}
      <ol className="listed">
        {list.tunes.map((tune, index) => (
          <li key={tune.id}>
            <button className="title" onClick={() => openTune(tune.id)}>
              {tune.title}
            </button>
            <span className="meta">
              {[tune.tune_type && typeName(tune.tune_type), tune.composer].filter(Boolean).join(", ")}
            </span>
            <span className="buttons">
              <button
                aria-label={`Move ${tune.title} up`}
                aria-disabled={index === 0 || move.isPending}
                onClick={() => {
                  if (index > 0 && !move.isPending) move.mutate({ tune: tune.id, position: index - 1 });
                }}
              >
                Up
              </button>
              <button
                aria-label={`Move ${tune.title} down`}
                aria-disabled={index === list.tunes.length - 1 || move.isPending}
                onClick={() => {
                  if (index < list.tunes.length - 1 && !move.isPending) {
                    move.mutate({ tune: tune.id, position: index + 1 });
                  }
                }}
              >
                Down
              </button>
              <button
                aria-label={`Remove ${tune.title}`}
                disabled={remove.isPending}
                onClick={() => remove.mutate(tune.id)}
              >
                Remove
              </button>
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}
