import { createRootRoute, createRouter, Link, type RouterHistory } from "@tanstack/react-router";

import { parseSearch } from "./search/params";
import { SearchScreen } from "./search/SearchScreen";

const root = createRootRoute({ validateSearch: parseSearch, component: SearchScreen });

function NotFound() {
  return (
    <p className="notice">
      There is nothing at this address. <Link to="/">Go to the library</Link>
    </p>
  );
}

export function createAppRouter(history?: RouterHistory) {
  return createRouter({ routeTree: root, history, defaultNotFoundComponent: NotFound });
}

declare module "@tanstack/react-router" {
  interface Register {
    router: ReturnType<typeof createAppRouter>;
  }
  interface HistoryState {
    toList?: number; // history entries between this one and the result list
  }
}
