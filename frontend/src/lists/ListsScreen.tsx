import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { send } from "../api/client";
import type { ListOut } from "../api/types";
import { refreshLists, useLists } from "./useLists";

const count = (n: number, thing: string) => `${n} ${thing}${n === 1 ? "" : "s"}`;

export function ListsScreen({ back, choose }: { back: () => void; choose: (id: number) => void }) {
  const { data: lists, error } = useLists();
  const queries = useQueryClient();
  const [name, setName] = useState("");
  const create = useMutation({
    mutationFn: (wanted: string) => send<ListOut>("POST", "/api/lists", { name: wanted }),
    onSuccess: async () => {
      await refreshLists(queries);
      setName("");
    },
  });
  return (
    <div className="add">
      <button className="back" onClick={back}>
        Back to results
      </button>
      <h1>Lists</h1>
      {error && <p role="alert">{error.message}</p>}
      {lists?.length === 0 && (
        <p>There are no lists yet. Make one below, or star a tune to start Favorites.</p>
      )}
      <ul className="shelf">
        {lists?.map((list) => (
          <li key={list.id}>
            <button onClick={() => choose(list.id)}>
              <strong>{list.name}</strong>
              <span>{count(list.tunes, "tune")}</span>
            </button>
          </li>
        ))}
      </ul>
      <form
        className="rename"
        onSubmit={(event) => {
          event.preventDefault();
          create.mutate(name);
        }}
      >
        <input
          aria-label="New list"
          placeholder="New list..."
          maxLength={100}
          value={name}
          onChange={(event) => {
            create.reset();
            setName(event.target.value);
          }}
        />
        <button type="submit" disabled={create.isPending || !name.trim()}>
          Create
        </button>
        {create.error && <p role="alert">{create.error.message}</p>}
      </form>
    </div>
  );
}
