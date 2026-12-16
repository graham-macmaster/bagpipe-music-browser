import { useNavigate, useSearch } from "@tanstack/react-router";
import { useCallback, useEffect, useState } from "react";

import { AddScreen } from "../add/AddScreen";
import { BookList } from "../books/BookList";
import { BookReader } from "../books/BookReader";
import { DriveStatus } from "../drive/DriveStatus";
import { FlaggedScreen } from "../flags/FlaggedScreen";
import { ListScreen } from "../lists/ListScreen";
import { ListsScreen } from "../lists/ListsScreen";
import { useFlags } from "../flags/useFlags";
import { ReviewList } from "../review/ReviewList";
import { ReviewScreen } from "../review/ReviewScreen";
import { useProposals } from "../review/useProposals";
import { TunePane } from "../tune/TunePane";
import { Filters } from "./Filters";
import type { AppSearch } from "./params";
import { ResultList } from "./ResultList";

const TYPING_PAUSE = 200;
// Going anywhere but a tune on its pages leaves the book, or the list, behind.
const NO_BOOK = { open: undefined, page: undefined, list: undefined };

export function SearchScreen() {
  const search: AppSearch = useSearch({ strict: false });
  const navigate = useNavigate();
  const inTune = search.tune !== undefined;
  const { data: flags } = useFlags();
  const { data: proposals } = useProposals();
  const update = useCallback(
    (patch: AppSearch, { replace = true } = {}) =>
      void navigate({
        to: "/",
        search: (previous: AppSearch) => ({ ...previous, ...patch }),
        replace,
        // Each new entry notes how far back the list is, for "Back to results".
        state: replace
          ? true
          : (previous) => ({
              ...previous,
              toList: !inTune ? 1 : previous.toList && previous.toList + 1,
            }),
      }),
    [navigate, inTune],
  );

  const address = search.q ?? "";
  const [text, setText] = useState(address);
  const [seen, setSeen] = useState(address);
  const [sent, setSent] = useState(address);
  // The address changed other than by our typing (back button, clear filters).
  if (address !== seen) {
    setSeen(address);
    if (address !== sent) {
      setSent(address);
      setText(address);
    }
  }
  useEffect(() => {
    if (text === address) return;
    const timer = setTimeout(() => {
      setSent(text);
      update({ q: text || undefined });
    }, TYPING_PAUSE);
    return () => clearTimeout(timer);
  }, [text, address, update]);

  return (
    <div className="screen" data-open={inTune || search.view !== undefined}>
      <aside className="list">
        <div className="search-bar">
          <input
            type="search"
            aria-label="Search tunes"
            placeholder="Search tunes..."
            maxLength={200}
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
          <Filters search={search} update={update} />
          <button
            onClick={() =>
              update({ view: "books", tune: undefined, ...NO_BOOK }, { replace: false })
            }
          >
            Books
          </button>
          <button
            onClick={() =>
              update({ view: "lists", tune: undefined, ...NO_BOOK }, { replace: false })
            }
          >
            Lists
          </button>
        </div>
        <ResultList
          search={search}
          choose={(tune) =>
            update({ tune, view: undefined, ...NO_BOOK }, { replace: false })
          }
          clear={() => {
            setText("");
            void navigate({
              to: "/",
              search: search.tune ? { tune: search.tune } : {},
              replace: true,
              state: true,
            });
          }}
        />
        {!!flags?.length && (
          <button
            className="more"
            onClick={() =>
              update({ view: "flagged", tune: undefined, ...NO_BOOK }, { replace: false })
            }
          >
            Flagged pages ({flags.length})
          </button>
        )}
        {!!proposals?.length && (
          <button
            className="more"
            onClick={() =>
              update(
                { view: "review", proposal: undefined, tune: undefined, ...NO_BOOK },
                { replace: false },
              )
            }
          >
            To review ({proposals.length})
          </button>
        )}
        <DriveStatus
          failed={search.drive === "failed"}
          add={() => update({ view: "add", tune: undefined, ...NO_BOOK }, { replace: false })}
        />
      </aside>
      <main className="pane">
        {search.view === "books" && search.open ? (
          <BookReader
            key={search.open}
            id={search.open}
            page={search.page ?? 1}
            turn={(page) => update({ page })}
            openTune={(tune) => update({ tune, view: undefined }, { replace: false })}
            back={() => update(NO_BOOK)}
          />
        ) : search.view === "books" ? (
          <BookList
            back={() => update({ view: undefined })}
            choose={(open) => update({ open, page: 1 }, { replace: false })}
          />
        ) : search.view === "lists" && search.list ? (
          <ListScreen
            key={search.list}
            id={search.list}
            back={() => update({ list: undefined })}
            openTune={(tune) => update({ tune, view: undefined }, { replace: false })}
          />
        ) : search.view === "lists" ? (
          <ListsScreen
            back={() => update({ view: undefined })}
            choose={(list) => update({ list }, { replace: false })}
          />
        ) : search.view === "add" ? (
          <AddScreen back={() => update({ view: undefined })} />
        ) : search.view === "flagged" ? (
          <FlaggedScreen
            back={() => update({ view: undefined })}
            choose={(tune) => update({ tune, view: undefined }, { replace: false })}
          />
        ) : search.view === "review" && search.proposal ? (
          <ReviewScreen
            key={search.proposal}
            id={search.proposal}
            back={() => update({ proposal: undefined })}
          />
        ) : search.view === "review" ? (
          <ReviewList
            back={() => update({ view: undefined })}
            choose={(proposal) => update({ proposal }, { replace: false })}
          />
        ) : search.tune === undefined ? (
          <p className="notice">Choose a tune to see its music.</p>
        ) : (
          <TunePane key={search.tune} tuneId={search.tune} search={search} update={update} />
        )}
      </main>
    </div>
  );
}
