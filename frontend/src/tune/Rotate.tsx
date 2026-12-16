import { useMutation, useQueryClient } from "@tanstack/react-query";

import { send } from "../api/client";
import type { Segment } from "../api/types";

/**
 * A quarter turn clockwise for each scan the tune is on, for scans that came out sideways.
 * The turn belongs to the page, so every tune on it is turned too.
 */
export function Rotate({ segments }: { segments: Segment[] }) {
  const queries = useQueryClient();
  const turn = useMutation({
    mutationFn: ({ page, rotation }: { page: number; rotation: number }) =>
      send("PUT", `/api/pages/${page}/rotation`, { rotation }),
    onSuccess: () =>
      // Tunes and books both show the page.
      Promise.all(
        ["tune", "book"].map((key) => queries.invalidateQueries({ queryKey: [key] })),
      ),
  });
  const pages = [...new Map(segments.map((s) => [s.page_id, s.rotation])).entries()];
  return (
    <>
      {pages.map(([page, rotation], index) => (
        <button
          key={page}
          disabled={turn.isPending}
          title="Turn the sheet music a quarter turn clockwise"
          onClick={() => {
            turn.reset();
            turn.mutate({ page, rotation: (rotation + 90) % 360 });
          }}
        >
          {pages.length > 1 ? `Rotate page ${index + 1}` : "Rotate"}
        </button>
      ))}
      {turn.error && <p role="alert">{turn.error.message}</p>}
    </>
  );
}
