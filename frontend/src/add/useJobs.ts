import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { getJson } from "../api/client";
import type { Job } from "../api/types";

const POLL = 3000;
const MOVING = ["waiting", "reading", "sending", "batch"];

export function useJobs() {
  const queries = useQueryClient();
  const jobs = useQuery({
    queryKey: ["jobs"],
    queryFn: () => getJson<Job[]>("/api/jobs"),
    refetchInterval: (query) =>
      query.state.data?.some((job) => MOVING.includes(job.state)) ? POLL : false,
  });
  const done = jobs.data?.filter((job) => job.state === "done").length;
  const seen = useRef(done);
  // New tunes are in the library.
  useEffect(() => {
    if (seen.current !== undefined && done !== seen.current) {
      for (const key of ["search", "facets", "books", "proposals"]) {
        void queries.invalidateQueries({ queryKey: [key] });
      }
    }
    seen.current = done;
  }, [done, queries]);
  return jobs;
}
