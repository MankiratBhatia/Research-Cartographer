/**
 * Query definitions: one key and one fetcher per resource, shared by hooks and prefetching.
 */
import { queryOptions } from "@tanstack/react-query";
import { api, unwrap, unwrapAnswer, type ApiClient } from "./client";
import type { JobAccepted, JobStatus, LandscapeCached } from "./types";

export const queryKeys = {
  health: ["health"] as const,
  topics: ["topics"] as const,
  job: (jobId: string) => ["job", jobId] as const,
  landscape: (slug: string, version: number | null) => ["landscape", slug, version] as const,
  graph: (slug: string, version: number | null) => ["graph", slug, version] as const,
  course: (slug: string) => ["course", slug] as const,
  paper: (arxivId: string, insightId: number | null = null) =>
    ["paper", arxivId, insightId] as const,
};

/**
 * Stored documents never change for a given address (a new build is a new version), so reading
 * queries never go stale while the page is open. `version: null` asks for the current version.
 */
const STORED = { staleTime: Infinity, gcTime: 30 * 60_000 } as const;

export function landscapeQuery(slug: string, version: number | null, client: ApiClient = api) {
  return queryOptions({
    queryKey: queryKeys.landscape(slug, version),
    queryFn: ({ signal }) =>
      unwrap(() =>
        client.GET("/api/landscapes/{slug}", {
          params: { path: { slug }, query: version === null ? {} : { version } },
          signal,
        }),
      ),
    ...STORED,
  });
}

export function graphQuery(slug: string, version: number | null, client: ApiClient = api) {
  return queryOptions({
    queryKey: queryKeys.graph(slug, version),
    queryFn: ({ signal }) =>
      unwrap(() =>
        client.GET("/api/landscapes/{slug}/graph", {
          params: { path: { slug }, query: version === null ? {} : { version } },
          signal,
        }),
      ),
    ...STORED,
  });
}

/** The topic's current concept course (B0). There is one per topic; it has no version query. */
export function courseQuery(slug: string, client: ApiClient = api) {
  return queryOptions({
    queryKey: queryKeys.course(slug),
    queryFn: ({ signal }) =>
      unwrap(() =>
        client.GET("/api/landscapes/{slug}/course", { params: { path: { slug } }, signal }),
      ),
    ...STORED,
  });
}

/**
 * One paper's detail, keyed by arXiv id and insight id (R4 5.3). Without an insight id the API
 * answers with the paper's newest usable insight; a quote that names its insight (a graph edge's
 * `evidence_insight_id`, an open problem's `insight_id`) asks for that one and gets its own
 * cache entry. `limit` (see data/paperDetails) bounds how many are in flight at once.
 */
export function paperQuery(
  arxivId: string,
  options: {
    insightId?: number | null;
    client?: ApiClient;
    limit?: <T>(task: () => Promise<T>) => Promise<T>;
  } = {},
) {
  const { insightId = null, client = api, limit = (task) => task() } = options;
  return queryOptions({
    queryKey: queryKeys.paper(arxivId, insightId),
    queryFn: ({ signal }) =>
      limit(() =>
        unwrap(() =>
          client.GET("/api/papers/{arxiv_id}", {
            params: {
              path: { arxiv_id: arxivId },
              ...(insightId === null ? {} : { query: { insight_id: insightId } }),
            },
            signal,
          }),
        ),
      ),
    ...STORED,
  });
}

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

/** A polled job: the status and the `Retry-After` seconds that came with it. */
export interface PolledJob {
  job: JobStatus;
  retryAfter: number | null;
}

/** One poll of `GET /api/jobs/{id}`. The caller owns the interval (see features/build). */
export function jobQuery(jobId: string, client: ApiClient = api) {
  return queryOptions({
    queryKey: queryKeys.job(jobId),
    queryFn: async ({ signal }): Promise<PolledJob> => {
      const answer = await unwrapAnswer(() =>
        client.GET("/api/jobs/{job_id}", { params: { path: { job_id: jobId } }, signal }),
      );
      return { job: answer.data, retryAfter: answer.retryAfter };
    },
    staleTime: 0,
  });
}

/** What `POST /api/landscapes` answered: 200 (a current landscape) or 202 (a job). */
export type CreateOutcome =
  { kind: "cached"; landscape: LandscapeCached } | { kind: "accepted"; job: JobAccepted };

/**
 * Asks for a topic's landscape. The server decides: it answers 200 for a topic (or an alias of
 * one) that already has a current landscape, even while new builds are paused. Never retried.
 * `force_refresh` is always false: the client never asks for a paid rebuild of a stored landscape.
 */
export async function createLandscape(
  topic: string,
  client: ApiClient = api,
): Promise<CreateOutcome> {
  const answer = await unwrapAnswer(() =>
    client.POST("/api/landscapes", { body: { topic, force_refresh: false } }),
  );
  const data = answer.data;
  return answer.status === 200 && "cached" in data
    ? { kind: "cached", landscape: data }
    : { kind: "accepted", job: data as JobAccepted };
}

/** `DELETE /api/jobs/{id}` with the cancel token this tab holds (204 on success). */
export async function cancelJob(
  jobId: string,
  cancelToken: string,
  client: ApiClient = api,
): Promise<void> {
  await unwrap(() =>
    client.DELETE("/api/jobs/{job_id}", {
      params: { path: { job_id: jobId }, header: { "X-Cancel-Token": cancelToken } },
    }),
  );
}
