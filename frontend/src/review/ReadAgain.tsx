import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { send } from "../api/client";
import type { Plan, Selection } from "../api/types";

const pages = (count: number) => (count === 1 ? "1 page" : `${count} pages`);

/** What reading pages again would cost, and the button that starts it. */
export function ReadAgain({ selection, close }: { selection: Selection; close: () => void }) {
  const queries = useQueryClient();
  const [limit, setLimit] = useState("10");
  const plan = useQuery({
    queryKey: ["plan", selection],
    queryFn: () => send<Plan>("POST", "/api/rereads/plan", selection),
    gcTime: 0,
  });
  const start = useMutation({
    mutationFn: () =>
      send("POST", "/api/rereads", { ...selection, limit_usd: Number(limit) }),
    onSuccess: async () => {
      await queries.invalidateQueries({ queryKey: ["jobs"] });
    },
  });
  if (start.isSuccess) {
    return (
      <div className="confirm">
        <p role="status">Reading has started. Nothing changes until you accept it.</p>
        <button onClick={close}>Close</button>
      </div>
    );
  }
  const found = plan.data;
  return (
    <form
      className="confirm"
      onSubmit={(event) => {
        event.preventDefault();
        start.mutate();
      }}
    >
      {found && found.no_source.length > 0 && (
        <p role="alert">
          No copy in Drive, so add again to re-read: {found.no_source.join(", ")}.
        </p>
      )}
      {found &&
        (found.pages === 0 ? (
          <p>There is nothing to read again. Pages already waiting for review are left out.</p>
        ) : found.to_pay === 0 ? (
          <p>Already read by the current method, so it costs nothing.</p>
        ) : (
          <>
            <p>
              {pages(found.to_pay)} to pay for, about ${found.cost_usd.toFixed(2)},{" "}
              {found.batch ? "read as a batch (may take hours)" : "read now"}.
            </p>
            <label>
              Spending limit ($)
              <input
                type="number"
                min="0"
                max="1000"
                step="any"
                required
                value={limit}
                onChange={(event) => setLimit(event.target.value)}
              />
            </label>
          </>
        ))}
      {found && found.to_pay > 0 && !found.can_read && (
        <p role="alert">This server has no Claude credentials, so it cannot read. See the README.</p>
      )}
      <div className="buttons">
        {found && found.pages > 0 && (
          <button
            type="submit"
            disabled={
              start.isPending ||
              (found.to_pay > 0 && (!found.can_read || !(Number(limit) > 0)))
            }
          >
            Start reading
          </button>
        )}
        <button type="button" onClick={close}>
          Cancel
        </button>
      </div>
      {(start.error ?? plan.error) && <p role="alert">{(start.error ?? plan.error)!.message}</p>}
    </form>
  );
}
