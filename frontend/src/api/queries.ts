/**
 * Query definitions: one key and one fetcher per resource, shared by hooks and prefetching.
 */
import { queryOptions } from "@tanstack/react-query";
import { api, unwrap, type ApiClient } from "./client";

export const queryKeys = {
  health: ["health"] as const,
  topics: ["topics"] as const,
};

export function healthQuery(client: ApiClient = api) {
  return queryOptions({
    queryKey: queryKeys.health,
    queryFn: ({ signal }) => unwrap(() => client.GET("/api/health", { signal })),
    // Health can change when the operator flips Generation Mode; keep it fairly fresh.
    staleTime: 15_000,
  });
}

export function topicsQuery(client: ApiClient = api) {
  return queryOptions({
    queryKey: queryKeys.topics,
    queryFn: ({ signal }) => unwrap(() => client.GET("/api/topics", { signal })),
  });
}
