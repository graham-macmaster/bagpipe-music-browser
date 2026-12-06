import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { send } from "../api/client";

/** The book's name, and the means to change it. */
export function BookName({ id, name }: { id: string; name: string }) {
  const queries = useQueryClient();
  const [typed, setTyped] = useState<string>();
  const save = useMutation({
    mutationFn: (wanted: string) => send("PUT", `/api/books/${id}/name`, { name: wanted }),
    onSuccess: async () => {
      // The name is also in the filter, the result list and tune views.
      await Promise.all(
        ["book", "books", "search", "tune"].map((key) =>
          queries.invalidateQueries({ queryKey: [key] }),
        ),
      );
      setTyped(undefined);
    },
  });

  if (typed === undefined) {
    return (
      <>
        <h1>{name}</h1>
        <button
          onClick={() => {
            save.reset();
            setTyped(name);
          }}
        >
          Rename
        </button>
      </>
    );
  }
  return (
    <form
      className="rename"
      onSubmit={(event) => {
        event.preventDefault();
        save.mutate(typed);
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") setTyped(undefined);
      }}
    >
      <input
        aria-label="Book name"
        autoFocus
        maxLength={200}
        placeholder="Leave empty for the suggested name"
        value={typed}
        onChange={(event) => setTyped(event.target.value)}
      />
      <button type="submit" disabled={save.isPending}>
        Save
      </button>
      <button type="button" onClick={() => setTyped(undefined)}>
        Cancel
      </button>
      {save.error && <p role="alert">{save.error.message}</p>}
    </form>
  );
}
