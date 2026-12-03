import "./styles.css";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { ApiError } from "./api/client";
import { PasscodeGate } from "./auth/PasscodeGate";
import { createAppRouter } from "./router";

const queries = new QueryClient({
  defaultOptions: {
    queries: {
      // Retrying cannot help when the server gave a definite answer.
      retry: (count, error) =>
        count < 2 && !(error instanceof ApiError && error.status >= 400 && error.status < 500),
    },
  },
});
const router = createAppRouter();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queries}>
      <PasscodeGate>
        <RouterProvider router={router} />
      </PasscodeGate>
    </QueryClientProvider>
  </StrictMode>,
);
