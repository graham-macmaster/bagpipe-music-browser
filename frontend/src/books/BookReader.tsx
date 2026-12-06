import { useEffect, useState } from "react";

import { ApiError } from "../api/client";
import { imageUrl } from "../tune/SheetView";
import { BookName } from "./BookName";
import { Page } from "./Page";
import { useBook } from "./useBooks";

const NEXT = ["ArrowRight", "PageDown"];
const PREVIOUS = ["ArrowLeft", "PageUp"];
const TYPING = ["INPUT", "SELECT", "TEXTAREA"];

interface Props {
  id: string;
  page: number; // as asked for, perhaps past the end
  turn: (page: number) => void;
  openTune: (tune: number) => void;
  back: () => void;
}

/** A field that holds what is typed until it is entered or left. */
function PageNumber({ page, jump }: { page: number; jump: (page: number) => void }) {
  const [typed, setTyped] = useState<string>();
  const enter = () => {
    const wanted = Math.round(Number(typed));
    setTyped(undefined);
    if (typed && Number.isFinite(wanted)) jump(wanted);
  };
  return (
    <input
      type="number"
      aria-label="Page"
      inputMode="numeric"
      value={typed ?? page}
      onChange={(event) => setTyped(event.target.value)}
      onBlur={enter}
      onKeyDown={(event) => {
        if (event.key === "Enter") enter();
      }}
    />
  );
}

export function BookReader({ id, page: asked, turn, openTune, back }: Props) {
  const { data: book, error } = useBook(id);
  const count = book?.pages.length ?? 0;
  const number = Math.max(1, Math.min(count, asked));
  const go = (wanted: number) => {
    const next = Math.max(1, Math.min(count, wanted));
    if (next !== number) turn(next);
  };

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.target instanceof Element && TYPING.includes(event.target.tagName)) return;
      const by = NEXT.includes(event.key) ? 1 : PREVIOUS.includes(event.key) ? -1 : 0;
      if (!by || event.altKey || event.ctrlKey || event.metaKey || !count) return;
      event.preventDefault();
      const next = Math.max(1, Math.min(count, number + by));
      if (next !== number) turn(next);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [count, number, turn]);

  const backButton = <button onClick={back}>Back to books</button>;
  if (error || !book) {
    const gone = error instanceof ApiError && error.status === 404;
    return (
      <div className="add">
        {backButton}
        {error ? (
          <p role="alert">{gone ? "There is no such book." : error.message}</p>
        ) : (
          <p role="status">Opening...</p>
        )}
      </div>
    );
  }

  const shown = book.pages[number - 1]!;
  const others = book.pages.flatMap((p, i) => (p.tunes.length && i + 1 !== number ? [i + 1] : []));
  return (
    <div className="reader">
      <header>
        {backButton}
        <BookName id={book.id} name={book.name} />
      </header>
      <Page
        key={shown.page_id}
        page={shown}
        label={`Page ${number} of ${book.name}`}
        turn={(by) => go(number + by)}
        openTune={openTune}
      />
      <footer>
        {/* Kept on one line, however narrow. */}
        <div className="turner">
          <button disabled={number === 1} onClick={() => go(number - 1)}>
            Previous
          </button>
          <span className="position">
            <PageNumber page={number} jump={go} />
            <span>of {count}</span>
          </span>
          <button disabled={number === count} onClick={() => go(number + 1)}>
            Next
          </button>
        </div>
        <button
          disabled={others.length === 0}
          onClick={() => go(others[Math.floor(Math.random() * others.length)]!)}
        >
          Random page
        </button>
        {shown.printed && shown.printed !== String(number) && <span>(printed {shown.printed})</span>}
      </footer>
      {/* Fetched ahead so that turning is immediate. */}
      {[book.pages[number - 2], book.pages[number]].map(
        (near, side) =>
          near && <link key={side} rel="preload" as="image" href={imageUrl(near.page_id)} />,
      )}
    </div>
  );
}
