import { useQuery } from "@tanstack/react-query";

import { ApiError, getJson } from "../api/client";
import type { BookDetail, BookOut } from "../api/types";

export const useBooks = () =>
  useQuery({ queryKey: ["books"], queryFn: () => getJson<BookOut[]>("/api/books") });

export const useBook = (id: string) =>
  useQuery({
    queryKey: ["book", id],
    queryFn: () => getJson<BookDetail>(`/api/books/${id}`),
    retry: (failures, error) =>
      !(error instanceof ApiError && error.status === 404) && failures < 2,
  });
