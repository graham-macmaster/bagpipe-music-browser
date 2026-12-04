import { useQuery } from "@tanstack/react-query";

import { getJson } from "../api/client";
import type { Proposal } from "../api/types";

export const useProposals = () =>
  useQuery({ queryKey: ["proposals"], queryFn: () => getJson<Proposal[]>("/api/proposals") });

export const named = (proposal: Proposal) =>
  `${proposal.source_name}, ${proposal.source_pages.length === 1 ? "page" : "pages"} ${proposal.source_pages.join(", ")}`;
