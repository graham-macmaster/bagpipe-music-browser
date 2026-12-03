import { createRootRoute, createRouter } from "@tanstack/react-router";

export function createAppRouter() {
  return createRouter({ routeTree: createRootRoute({ component: () => <main /> }) });
}
