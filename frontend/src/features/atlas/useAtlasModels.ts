import { useQueries, type UseQueryResult } from "@tanstack/react-query";
import { useMemo } from "react";
import { landscapeQuery } from "../../api/queries";
import type { Landscape, TopicSummary } from "../../api/types";
import { buildLandscapeModel, type LandscapeModel } from "../../data/landscapeModel";

export interface AtlasDoc {
  model: LandscapeModel | undefined;
  pending: boolean;
  error: unknown;
  retry: () => void;
}

interface Slim {
  data: Landscape | undefined;
  pending: boolean;
  error: unknown;
  retry: () => void;
}

/** Stable, so TanStack Query keeps the combined value while no query changed. */
function combine(results: UseQueryResult<Landscape>[]): Slim[] {
  return results.map((r) => ({
    data: r.data,
    pending: r.isPending,
    error: r.isError ? r.error : null,
    retry: () => void r.refetch(),
  }));
}

/**
 * Each stored landscape's current document (R4 5.1: the Atlas reads `/api/topics`, then each
 * document; four today). The current version is asked for without `?version`, so the workspace
 * reuses the same cache entry when one is opened. A document that fails leaves only its row's
 * `/api/topics` fields; the rest of the page is unaffected.
 */
export function useAtlasModels(topics: readonly TopicSummary[]) {
  const slim = useQueries({
    queries: topics.map((t) => landscapeQuery(t.slug, null)),
    combine,
  });
  return useMemo(() => {
    const docs = new Map<string, AtlasDoc>();
    const models = new Map<string, LandscapeModel>();
    topics.forEach((t, i) => {
      const r = slim[i];
      const model = r?.data === undefined ? undefined : buildLandscapeModel(r.data);
      if (model !== undefined) models.set(t.slug, model);
      docs.set(t.slug, {
        model,
        pending: r?.pending ?? true,
        error: r?.error ?? null,
        retry: r?.retry ?? (() => undefined),
      });
    });
    return { docs, models };
  }, [topics, slim]);
}
