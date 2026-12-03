import { keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";

import { getJson } from "../api/client";
import type { Result, Results } from "../api/types";
import { typeName } from "../format";
import { type AppSearch, onlyFilters, toQuery } from "./params";

function Row(props: { result: Result; chosen: boolean; onChoose: () => void }) {
  const { result } = props;
  const [first] = result.settings;
  const facts = [
    result.tune_type && typeName(result.tune_type),
    first?.time_signature,
    result.composer,
  ].filter(Boolean);
  return (
    <li>
      <button className="row" aria-current={props.chosen || undefined} onClick={props.onChoose}>
        <strong>{result.title}</strong>
        <span>{facts.join(", ")}</span>
        <span>
          {result.setting_count > 1 ? `in ${result.setting_count} sources` : first?.source}
          {result.settings.some((s) => !s.reviewed) && <em className="mark">unreviewed</em>}
        </span>
      </button>
    </li>
  );
}

export function ResultList(props: {
  search: AppSearch;
  choose: (tune: number) => void;
  clear: () => void;
}) {
  const { search } = props;
  const { tune } = search;
  const filters = onlyFilters(search);
  const query = useInfiniteQuery({
    queryKey: ["search", filters],
    queryFn: ({ pageParam }) => getJson<Results>(`/api/search?${toQuery(filters, pageParam)}`),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((n, page) => n + page.results.length, 0);
      return last.results.length > 0 && loaded < last.total ? loaded : undefined;
    },
    placeholderData: keepPreviousData,
  });

  if (query.isError && !query.data) {
    return (
      <div className="notice">
        <p role="alert">{query.error.message}</p>
        <button onClick={() => void query.refetch()}>Try again</button>
      </div>
    );
  }
  if (!query.data) return <p className="notice">Loading...</p>;

  const results = query.data.pages.flatMap((page) => page.results);
  if (results.length === 0) {
    return Object.keys(filters).length === 0 ? (
      <div className="notice">
        <p>The library is empty. To add music, run:</p>
        <pre>
          {"uv run bagpipe extract <scans> --out <folder>\nuv run bagpipe load <folder>"}
        </pre>
      </div>
    ) : (
      <div className="notice">
        <p>No tunes match</p>
        <button onClick={props.clear}>Clear filters</button>
      </div>
    );
  }
  return (
    <>
      <ul className="results">
        {results.map((result) => (
          <Row
            key={result.identity_id}
            result={result}
            chosen={result.settings.some((s) => s.id === tune)}
            onChoose={() => props.choose(result.settings[0]!.id)}
          />
        ))}
      </ul>
      {query.hasNextPage && (
        <button
          className="more"
          disabled={query.isFetchingNextPage}
          onClick={() => void query.fetchNextPage()}
        >
          More
        </button>
      )}
    </>
  );
}
