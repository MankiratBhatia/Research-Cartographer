import { QueryClient } from "@tanstack/react-query";
import { shouldRetry } from "../api/errors";

export function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: shouldRetry,
        staleTime: 60_000,
        refetchOnWindowFocus: false,
      },
      // A mutation (starting or cancelling a build) is never retried automatically.
      mutations: { retry: false },
    },
  });
}
