import type { AppSearch } from "../search/params";

export interface PaneProps {
  tuneId: number;
  search: AppSearch;
  update: (patch: AppSearch, options?: { replace?: boolean }) => void;
}

export function TunePane({ tuneId }: PaneProps) {
  return <p className="notice">Tune {tuneId}</p>;
}
