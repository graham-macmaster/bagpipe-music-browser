import { useQuery } from "@tanstack/react-query";

import { getJson } from "../api/client";
import type { FlaggedPage } from "../api/types";

export const useFlags = () =>
  useQuery({ queryKey: ["flags"], queryFn: () => getJson<FlaggedPage[]>("/api/flags") });
