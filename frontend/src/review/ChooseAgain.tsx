import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { getJson } from "../api/client";
import type { BookOut, Selection } from "../api/types";
import { ReadAgain } from "./ReadAgain";

/** Read again by book, or whatever an older method read. */
export function ChooseAgain() {
  const books = useQuery({ queryKey: ["books"], queryFn: () => getJson<BookOut[]>("/api/books") });
  const [which, setWhich] = useState("older");
  const [selection, setSelection] = useState<Selection>();
  return (
    <section>
      <h2>Read pages again</h2>
      {selection ? (
        <ReadAgain selection={selection} close={() => setSelection(undefined)} />
      ) : (
        <div className="buttons">
          <label>
            Which pages?
            <select value={which} onChange={(event) => setWhich(event.target.value)}>
              <option value="older">Read by an older method</option>
              {books.data?.map((book) => (
                <option key={book.id} value={`book:${book.id}`}>
                  {book.title}
                  {book.volume ? `, vol. ${book.volume}` : ""}
                </option>
              ))}
            </select>
          </label>
          <button
            onClick={() =>
              setSelection(
                which === "older" ? { older: true } : { book_id: Number(which.slice(5)) },
              )
            }
          >
            See the cost
          </button>
        </div>
      )}
    </section>
  );
}
