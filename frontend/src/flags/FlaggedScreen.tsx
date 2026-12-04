import { useState } from "react";

import { useDrive } from "../drive/useDrive";
import { ReadAgain } from "../review/ReadAgain";
import { useFlags } from "./useFlags";

export function FlaggedScreen({
  back,
  choose,
}: {
  back: () => void;
  choose: (tune: number) => void;
}) {
  const { data, error } = useFlags();
  const { data: drive } = useDrive();
  const [unticked, setUnticked] = useState<number[]>([]);
  const [asking, setAsking] = useState<number[]>();
  const canRead = !!drive?.connected && drive.can_manage;
  const ticked =
    data?.filter((p) => p.rereadable && !unticked.includes(p.page_id)).map((p) => p.page_id) ?? [];
  return (
    <div className="add">
      <button className="back" onClick={back}>
        Back to results
      </button>
      <h1>Flagged pages</h1>
      {error && <p role="alert">{error.message}</p>}
      {data?.length === 0 && <p>Nothing is marked as wrong.</p>}
      {canRead &&
        !!data?.length &&
        (asking ? (
          <ReadAgain selection={{ page_ids: asking }} close={() => setAsking(undefined)} />
        ) : (
          <p>
            <button disabled={ticked.length === 0} onClick={() => setAsking(ticked)}>
              Read {ticked.length === 1 ? "1 page" : `${ticked.length} pages`} again
            </button>
          </p>
        ))}
      <ul className="cards">
        {data?.map((page) => {
          const name = `${page.source_name}, page ${page.source_page}`;
          return (
            <li key={page.page_id}>
              {canRead && page.rereadable ? (
                <label className="tick">
                  <input
                    type="checkbox"
                    checked={!unticked.includes(page.page_id)}
                    onChange={(event) =>
                      setUnticked(
                        event.target.checked
                          ? unticked.filter((other) => other !== page.page_id)
                          : [...unticked, page.page_id],
                      )
                    }
                  />
                  <strong>{name}</strong>
                </label>
              ) : (
                <strong>{name}</strong>
              )}
              {page.tunes.map((tune) => (
                <div key={tune.id} className="flagged">
                  <button onClick={() => choose(tune.id)}>{tune.title}</button>
                  {tune.note && <p>{tune.note}</p>}
                </div>
              ))}
              {!page.rereadable && (
                <p className="spent">No copy in Drive. Add the file again to re-read it.</p>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
