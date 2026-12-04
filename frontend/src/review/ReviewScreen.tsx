import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { getJson, send } from "../api/client";
import type { Boxed, ProposalDetail } from "../api/types";
import { useDrive } from "../drive/useDrive";
import { typeName } from "../format";
import { named } from "./useProposals";

const percent = (fraction: number) => `${fraction * 100}%`;
const FIELDS: Record<string, string> = {
  title: "title",
  alt_titles: "other titles",
  composer: "composer",
  arranger: "arranger",
  tune_type: "type",
  time_signature: "time signature",
};

function value(field: string, found: string): string {
  if (!found) return "nothing";
  return `"${field === "tune_type" ? typeName(found) : found}"`;
}

function PageView({ label, image, boxes }: { label: string; image: string; boxes: Boxed[] }) {
  return (
    <figure aria-label={label}>
      <figcaption>{label}</figcaption>
      <div className="compared">
        <img src={image} alt="" />
        {boxes.map(({ title, box: [x0, y0, x1, y1] }, index) => (
          <div
            key={index}
            className="outline"
            style={{
              left: percent(x0),
              top: percent(y0),
              width: percent(x1 - x0),
              height: percent(y1 - y0),
            }}
          >
            <span>{title}</span>
          </div>
        ))}
      </div>
    </figure>
  );
}

function Differences({ found }: { found: ProposalDetail }) {
  return (
    <ul className="differences">
      {found.added.map((tune, index) => (
        <li key={`a${index}`}>New tune: {tune.title}</li>
      ))}
      {found.removed.map((tune) => (
        <li key={`r${tune.id}`}>Removed: {tune.title}</li>
      ))}
      {found.changed.map((tune) => (
        <li key={`c${tune.id}`}>
          {tune.title}:{" "}
          {tune.differences.length === 0
            ? "its place on the page changes"
            : tune.differences
                .map(
                  (d) =>
                    `${FIELDS[d.field] ?? d.field} changes from ${value(d.field, d.old)} to ${value(d.field, d.new)}`,
                )
                .join("; ")}
        </li>
      ))}
    </ul>
  );
}

export function ReviewScreen({ id, back }: { id: number; back: () => void }) {
  const queries = useQueryClient();
  const { data: drive } = useDrive();
  const [remove, setRemove] = useState<number[]>([]);
  const found = useQuery({
    queryKey: ["proposal", id],
    queryFn: () => getJson<ProposalDetail>(`/api/proposals/${id}`),
  });
  const decide = useMutation({
    mutationFn: (action: "accept" | "discard") =>
      send(
        "POST",
        `/api/proposals/${id}/${action}`,
        action === "accept" ? { remove_tune_ids: remove } : undefined,
      ),
    onSuccess: () => {
      queries.removeQueries({ queryKey: ["proposal", id] });
      for (const key of ["proposals", "search", "facets", "books", "tune", "flags"]) {
        void queries.invalidateQueries({ queryKey: [key] });
      }
      back();
    },
  });
  const detail = found.data;
  return (
    <div className="add review">
      <button onClick={back}>Back to the list to review</button>
      <h1>{detail ? named(detail) : "Review"}</h1>
      {found.isPending && <p role="status">Preparing the pages...</p>}
      {found.error && <p role="alert">{found.error.message}</p>}
      {detail && (
        <>
          <Differences found={detail} />
          {detail.kept_by_person.length > 0 && (
            <div className="kept" role="group" aria-labelledby="kept">
              <p id="kept">
                You edited or checked these, and the new reading does not have them. They are kept
                unless you tick them.
              </p>
              {detail.kept_by_person.map((tune) => (
                <label key={tune.id} className="tick">
                  <input
                    type="checkbox"
                    checked={remove.includes(tune.id)}
                    onChange={(event) =>
                      setRemove(
                        event.target.checked
                          ? [...remove, tune.id]
                          : remove.filter((other) => other !== tune.id),
                      )
                    }
                  />
                  Remove {tune.title}
                </label>
              ))}
            </div>
          )}
        </>
      )}
      {drive &&
        (drive.can_manage ? (
          <div className="buttons">
            {detail && (
              <button
                className="primary"
                disabled={decide.isPending}
                onClick={() => decide.mutate("accept")}
              >
                Accept
              </button>
            )}
            <button disabled={decide.isPending} onClick={() => decide.mutate("discard")}>
              Discard
            </button>
          </div>
        ) : (
          <p>Accept or discard on the computer.</p>
        ))}
      {decide.error && <p role="alert">{decide.error.message}</p>}
      {detail?.pages.map((page) => (
        <div key={page.page_id} className="side-by-side">
          <PageView
            label={`Page ${page.source_page} now`}
            image={`/api/pages/${page.page_id}/image`}
            boxes={page.old_boxes}
          />
          <PageView
            label={`Page ${page.source_page} as read again`}
            image={`/api/proposals/${id}/pages/${page.page_id}/image`}
            boxes={page.new_boxes}
          />
        </div>
      ))}
    </div>
  );
}
