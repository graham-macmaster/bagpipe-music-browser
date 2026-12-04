import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { send } from "../api/client";
import type { Estimate, Hint, Inspection } from "../api/types";

const LIMIT = 10;

/** What was picked, what reading it should cost, and the button that spends. */
export function Confirm({ found, close }: { found: Inspection; close: () => void }) {
  const queries = useQueryClient();
  const [kinds, setKinds] = useState<Record<string, Hint>>({});
  const [titles, setTitles] = useState<Record<string, string>>({});
  const [limit, setLimit] = useState(String(LIMIT));
  const wanted = found.files.filter((file) => !file.already && !file.problem);
  const pages = wanted.reduce((total, file) => total + file.pages, 0);
  const estimate = useQuery({
    queryKey: ["estimate", pages],
    queryFn: () => send<Estimate>("POST", "/api/estimate", { pages }),
    enabled: pages > 0,
  });
  const add = useMutation({
    mutationFn: () =>
      send("POST", "/api/runs", {
        limit_usd: Number(limit),
        files: wanted.map((file) => ({
          file_id: file.file_id,
          sha256: file.sha256,
          hint: kinds[file.file_id] ?? "auto",
          book_title: (kinds[file.file_id] === "book" && titles[file.file_id]?.trim()) || null,
        })),
      }),
    onSuccess: async () => {
      await queries.invalidateQueries({ queryKey: ["jobs"] });
      close();
    },
  });

  return (
    <form
      className="confirm"
      onSubmit={(event) => {
        event.preventDefault();
        add.mutate();
      }}
    >
      <ul className="cards">
        {found.files.map((file) => (
          <li key={file.file_id} aria-label={file.name || "A file"}>
            <strong>{file.name || "A file"}</strong>
            {file.problem ? (
              <p role="alert">Cannot add it: {file.problem}.</p>
            ) : file.already ? (
              <p>Already added; it will be skipped.</p>
            ) : (
              <>
                <p>{file.pages === 1 ? "1 page" : `${file.pages} pages`}</p>
                <select
                  aria-label={`What is ${file.name}?`}
                  value={kinds[file.file_id] ?? "auto"}
                  onChange={(event) =>
                    setKinds({ ...kinds, [file.file_id]: event.target.value as Hint })
                  }
                >
                  <option value="auto">Let the app work it out</option>
                  <option value="book">Whole book</option>
                  <option value="loose">Loose sheets</option>
                </select>
                {kinds[file.file_id] === "book" && (
                  <input
                    aria-label={`Book title for ${file.name}`}
                    placeholder="Book title, if you know it"
                    maxLength={200}
                    value={titles[file.file_id] ?? ""}
                    onChange={(event) =>
                      setTitles({ ...titles, [file.file_id]: event.target.value })
                    }
                  />
                )}
              </>
            )}
          </li>
        ))}
      </ul>
      {!found.can_read && (
        <p role="alert">
          This server has no Claude credentials, so it cannot read music. See the README.
        </p>
      )}
      {pages === 0 ? (
        <p>There is nothing new to add.</p>
      ) : (
        <>
          {estimate.data && (
            <p>
              {pages === 1 ? "1 page" : `${pages} pages`}, about $
              {estimate.data.cost_usd.toFixed(2)},{" "}
              {estimate.data.batch
                ? "read as a batch (about half price; may take hours)"
                : "read now"}
              .
            </p>
          )}
          <label>
            Spending limit ($)
            <input
              type="number"
              min="0"
              max="1000"
              step="any"
              required
              value={limit}
              onChange={(event) => setLimit(event.target.value)}
            />
          </label>
        </>
      )}
      <div className="buttons">
        {pages > 0 && (
          <button type="submit" disabled={
              !found.can_read || !estimate.data || !(Number(limit) > 0) || add.isPending
            }>
            Add
          </button>
        )}
        <button type="button" onClick={close}>
          Cancel
        </button>
      </div>
      {(add.error ?? estimate.error) && <p role="alert">{(add.error ?? estimate.error)!.message}</p>}
    </form>
  );
}
