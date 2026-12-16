import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { send } from "../api/client";
import type { ListOut, Membership, TuneDetail } from "../api/types";
import { refreshLists, useMemberships } from "../lists/useLists";

const FAVORITES = "Favorites";

/** The Favorites star, and which lists hold this tune. */
export function TuneLists({ tune }: { tune: TuneDetail }) {
  const queries = useQueryClient();
  const { data: memberships, error } = useMemberships(tune.id);
  const [open, setOpen] = useState(false);
  const [name, setName] = useState<string>(); // set while naming a new list
  const done = () => refreshLists(queries);

  const star = useMutation({
    mutationFn: (on: boolean) =>
      send<Membership[]>(on ? "PUT" : "DELETE", `/api/tunes/${tune.id}/favorite`),
    onSuccess: async (found) => {
      queries.setQueryData(["memberships", tune.id], found);
      await done();
    },
  });
  const tick = useMutation({
    mutationFn: ({ list, on }: { list: number; on: boolean }) =>
      send(on ? "PUT" : "DELETE", `/api/lists/${list}/tunes/${tune.id}`, on ? {} : undefined),
    onSuccess: done,
  });
  const make = useMutation({
    mutationFn: async (wanted: string) => {
      const made = await send<ListOut>("POST", "/api/lists", { name: wanted });
      await send("PUT", `/api/lists/${made.id}/tunes/${tune.id}`, {});
    },
    onSuccess: async () => {
      await done();
      setName(undefined);
    },
  });

  const starred = !!memberships?.some((m) => m.name === FAVORITES && m.member);
  const failure = error ?? star.error ?? tick.error ?? make.error;
  return (
    <div className="tune-lists">
      <div className="buttons">
        <button disabled={!memberships || star.isPending} onClick={() => star.mutate(!starred)}>
          {starred ? `Remove from ${FAVORITES}` : `Add to ${FAVORITES}`}
        </button>
        <button aria-expanded={open} onClick={() => setOpen(!open)}>
          Add to list
        </button>
      </div>
      {open && (
        <fieldset>
          <legend>Lists</legend>
          {memberships?.length === 0 && <p>There are no lists yet.</p>}
          {memberships?.map((list) => (
            <label key={list.id} className="tick">
              <input
                type="checkbox"
                checked={list.member}
                disabled={tick.isPending}
                onChange={(event) => tick.mutate({ list: list.id, on: event.target.checked })}
              />
              {list.name}
            </label>
          ))}
          {name === undefined ? (
            <button onClick={() => setName("")}>New list...</button>
          ) : (
            <form
              className="rename"
              onSubmit={(event) => {
                event.preventDefault();
                make.mutate(name);
              }}
              onKeyDown={(event) => {
                if (event.key === "Escape") setName(undefined);
              }}
            >
              <input
                aria-label="List name"
                autoFocus
                maxLength={100}
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
              <button type="submit" disabled={make.isPending || !name.trim()}>
                Create and add
              </button>
              <button type="button" onClick={() => setName(undefined)}>
                Cancel
              </button>
            </form>
          )}
        </fieldset>
      )}
      {failure && <p role="alert">{failure.message}</p>}
    </div>
  );
}
