import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, RouterProvider } from "@tanstack/react-router";
import { render } from "@testing-library/react";

import type { TuneDetail } from "../api/types";
import { createAppRouter } from "../router";
import { type Handler, json, stubApi } from "./server";

export function showApp(address = "/") {
  const history = createMemoryHistory({ initialEntries: [address] });
  const router = createAppRouter(history);
  const queries = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={queries}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { router, history, queries };
}

/** The API with one result row per setting list, and the given tune details. */
export function stubLibrary(tunes: TuneDetail[], more: Record<string, Handler> = {}) {
  return stubApi({
    "GET /api/search": () =>
      json({
        total: tunes.length,
        results: tunes.map((t) => ({
          identity_id: t.id,
          title: `Row ${t.title}`,
          composer: t.composer,
          tune_type: t.tune_type,
          setting_count: 1,
          settings: [t],
        })),
      }),
    "GET /api/facets": () =>
      json({ composers: [], tune_types: [], time_signatures: [], parts: [] }),
    "GET /api/books": () => json([]),
    ...Object.fromEntries(tunes.map((t) => [`GET /api/tunes/${t.id}`, () => json(t)])),
    ...Object.fromEntries(tunes.map((t) => [`GET /api/tunes/${t.id}/lists`, () => json([])])),
    ...more,
  });
}
