import { useFlags } from "./useFlags";

export function FlaggedScreen({
  back,
  choose,
}: {
  back: () => void;
  choose: (tune: number) => void;
}) {
  const { data, error } = useFlags();
  return (
    <div className="add">
      <button className="back" onClick={back}>
        Back to results
      </button>
      <h1>Flagged pages</h1>
      {error && <p role="alert">{error.message}</p>}
      {data?.length === 0 && <p>Nothing is marked as wrong.</p>}
      <ul className="cards">
        {data?.map((page) => (
          <li key={page.page_id}>
            <strong>
              {page.source_name}, page {page.source_page}
            </strong>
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
        ))}
      </ul>
    </div>
  );
}
