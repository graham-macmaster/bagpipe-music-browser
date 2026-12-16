import { type QueryClient, useQuery } from "@tanstack/react-query";

import { ApiError, getJson } from "../api/client";
import type { ListDetail, ListOut, Membership } from "../api/types";

export const useLists = () =>
  useQuery({ queryKey: ["lists"], queryFn: () => getJson<ListOut[]>("/api/lists") });

export const useList = (id: number) =>
  useQuery({
    queryKey: ["list", id],
    queryFn: () => getJson<ListDetail>(`/api/lists/${id}`),
    retry: (failures, error) =>
      !(error instanceof ApiError && error.status === 404) && failures < 2,
  });

export const useMemberships = (tune: number) =>
  useQuery({
    queryKey: ["memberships", tune],
    queryFn: () => getJson<Membership[]>(`/api/tunes/${tune}/lists`),
  });

/** After any change to a list, whatever shows lists or who is in them is out of date. */
export const refreshLists = (queries: QueryClient) =>
  Promise.all(
    ["lists", "list", "memberships"].map((key) => queries.invalidateQueries({ queryKey: [key] })),
  );
