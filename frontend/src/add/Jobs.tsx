import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { send } from "../api/client";
import type { Job } from "../api/types";
import { ConnectButton } from "../drive/ConnectButton";
import { ReadAgain } from "../review/ReadAgain";

const PAUSED: Record<string, string> = {
  limit: "The spending limit was reached.",
  reconnect: "Google Drive needs connecting again.",
  offline: "Google Drive could not be reached.",
  full: "Google Drive is full.",
  claude: "Claude could not be reached.",
  unsure: "It may already have been sent to Claude. Resuming could pay twice.",
};

function progress(job: Job): string {
  const pages = `${job.done_pages} of ${job.total_pages} pages`;
  switch (job.state) {
    case "waiting":
      return "Waiting";
    case "reading":
      return `Reading, ${pages}`;
    case "sending":
    case "batch":
      return `Waiting for the batch, ${pages} read`;
    case "paused":
      return `Paused, ${pages} read`;
    case "stopped":
      return `Stopped, ${pages} read`;
    case "failed":
      return "Failed";
    case "done":
      if (job.kind === "reread") {
        return job.tunes === 0 ? "Done: nothing to review" : `Done: ${job.tunes} to review`;
      }
      return job.tunes === 1 ? "Done: 1 tune" : `Done: ${job.tunes} tunes`;
  }
}

function JobCard({ job, canManage }: { job: Job; canManage: boolean }) {
  const queries = useQueryClient();
  const [again, setAgain] = useState(false);
  const [limit, setLimit] = useState(String(job.limit_usd + 10));
  const act = useMutation({
    mutationFn: ({ action, body }: { action: string; body?: object }) =>
      send("POST", `/api/jobs/${job.id}/${action}`, body),
    onSettled: () => queries.invalidateQueries({ queryKey: ["jobs"] }),
  });
  const waiting = ["waiting", "reading", "sending", "batch", "paused"].includes(job.state);
  const resumable = ["paused", "stopped", "failed"].includes(job.state);
  const overLimit = job.reason === "limit";
  return (
    <li aria-label={job.name}>
      <strong>
        {job.name}
        {job.kind === "reread" && " (read again)"}
      </strong>
      <p>{progress(job)}</p>
      {job.reason && (
        <p role="alert">
          {job.state === "paused" ? (PAUSED[job.reason] ?? job.reason) : job.reason}
        </p>
      )}
      {job.failed.length > 0 && (
        <p role="alert">
          Could not read {job.failed.length === 1 ? "page" : "pages"} {job.failed.join(", ")}.
        </p>
      )}
      <p className="spent">
        Spent ${job.spent_usd.toFixed(2)} of ${job.limit_usd.toFixed(2)}
      </p>
      {canManage && (
        <div className="buttons">
          {resumable && overLimit && (
            <label>
              New limit ($)
              <input
                type="number"
                min="0"
                max="1000"
                step="any"
                value={limit}
                onChange={(event) => setLimit(event.target.value)}
              />
            </label>
          )}
          {job.reason === "reconnect" && <ConnectButton label="Reconnect Google Drive" />}
          {resumable && (
            <button
              disabled={act.isPending || (overLimit && !(Number(limit) > 0))}
              onClick={() =>
                act.mutate({
                  action: "resume",
                  body: { limit_usd: overLimit ? Number(limit) : null },
                })
              }
            >
              Resume
            </button>
          )}
          {job.state === "done" && job.failed.length > 0 && (
            <button disabled={act.isPending} onClick={() => act.mutate({ action: "retry" })}>
              Retry failed pages
            </button>
          )}
          {job.state === "done" && job.kind === "add" && !again && (
            <button onClick={() => setAgain(true)}>Read again</button>
          )}
          {waiting && (
            <button disabled={act.isPending} onClick={() => act.mutate({ action: "stop" })}>
              Stop
            </button>
          )}
        </div>
      )}
      {again && <ReadAgain selection={{ job_id: job.id }} close={() => setAgain(false)} />}
      {act.error && <p role="alert">{act.error.message}</p>}
    </li>
  );
}

export function Jobs({ jobs, canManage }: { jobs: Job[]; canManage: boolean }) {
  if (jobs.length === 0) return null;
  return (
    <section>
      <h2>Files</h2>
      <ul className="cards">
        {jobs.map((job) => (
          <JobCard key={job.id} job={job} canManage={canManage} />
        ))}
      </ul>
    </section>
  );
}
