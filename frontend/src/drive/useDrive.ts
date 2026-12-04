import { useQuery } from "@tanstack/react-query";

import { getJson } from "../api/client";
import type { DriveState } from "../api/types";

export const useDrive = () =>
  useQuery({ queryKey: ["drive"], queryFn: () => getJson<DriveState>("/api/drive") });
