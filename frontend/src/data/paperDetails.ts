/**
 * A landscape's paper details, loaded a few at a time (R4-4): each paper is its own cached query
 * (`GET /api/papers/{id}`), at most `PAPER_DETAIL_CONCURRENCY` in flight across the app. Screens
 * render from the landscape document first and fill in as details arrive; the Inspector asks
 * for one paper on its own, which shares the same cache entry.
 */
import { useQueries } from "@tanstack/react-query";
import { paperQuery } from "../api/queries";
import { api, type ApiClient } from "../api/client";
import type { PaperDetail } from "../api/types";
import { paperDetailLimit } from "./limit";

export interface PaperDetails {
  /** Details loaded so far, by arXiv id. */
  byId: Map<string, PaperDetail>;
  loaded: number;
  failed: number;
  total: number;
  /** True while any detail is still loading. */
  pending: boolean;
}

export function usePaperDetails(
  ids: readonly string[],
  options: { enabled?: boolean; client?: ApiClient } = {},
): PaperDetails {
  const { enabled = true, client = api } = options;
  return useQueries({
    queries: ids.map((id) => ({ ...paperQuery(id, { client, limit: paperDetailLimit }), enabled })),
    combine: (results) => {
      const byId = new Map<string, PaperDetail>();
      let failed = 0;
      results.forEach((r, i) => {
        const id = ids[i];
        if (r.data !== undefined && id !== undefined) byId.set(id, r.data);
        if (r.isError) failed += 1;
      });
      return {
        byId,
        loaded: byId.size,
        failed,
        total: ids.length,
        pending: results.some((r) => r.isPending && r.fetchStatus !== "idle"),
      };
    },
  });
}
