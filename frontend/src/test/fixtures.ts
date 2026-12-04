/**
 * Recorded API responses (fixtures/api/, written by scripts/record-fixtures.ts from the local
 * API in Development Mode). Tests replay these instead of hand-writing API bodies.
 *
 * The three health-* variants (generation available, worker stopped, fixture replies) are
 * recorded from the real app in process, GET only, zero spend, with
 * `python -m scripts.record_health_variants frontend/fixtures/api` (backend side, not the
 * loopback recorder in scripts/record-fixtures.ts).
 */
import type { JobStatus } from "../api/types";
import cancelAccepted from "../../fixtures/api/build/cancel-accepted.json";
import cancelFinished from "../../fixtures/api/build/cancel-finished.json";
import cancelForbidden from "../../fixtures/api/build/cancel-forbidden.json";
import healthGenerationRunning from "../../fixtures/api/build/health-generation-running.json";
import jobCancelled from "../../fixtures/api/build/job-cancelled.json";
import jobComplete from "../../fixtures/api/build/job-complete.json";
import jobFailingFailed from "../../fixtures/api/build/job-failing-failed.json";
import jobFailingQueued from "../../fixtures/api/build/job-failing-queued.json";
import jobFailingRunningSearch from "../../fixtures/api/build/job-failing-running-search.json";
import jobInvalidId from "../../fixtures/api/build/job-invalid-id.json";
import jobNotFound from "../../fixtures/api/build/job-not-found.json";
import jobQueued from "../../fixtures/api/build/job-queued.json";
import jobRunningExtract from "../../fixtures/api/build/job-running-extract.json";
import jobRunningGraph from "../../fixtures/api/build/job-running-graph.json";
import jobRunningMap from "../../fixtures/api/build/job-running-map.json";
import jobRunningSearch from "../../fixtures/api/build/job-running-search.json";
import jobSecondQueued from "../../fixtures/api/build/job-second-queued.json";
import postCached from "../../fixtures/api/build/post-cached.json";
import postCachedDevelopment from "../../fixtures/api/build/post-cached-development.json";
import postCachedVariant from "../../fixtures/api/build/post-cached-variant.json";
import postCreated from "../../fixtures/api/build/post-created.json";
import postCreatedFailing from "../../fixtures/api/build/post-created-failing.json";
import postCreatedSecond from "../../fixtures/api/build/post-created-second.json";
import postInvalidTopic from "../../fixtures/api/build/post-invalid-topic.json";
import postJoined from "../../fixtures/api/build/post-joined.json";
import postPaused from "../../fixtures/api/build/post-paused.json";
import postRateLimited from "../../fixtures/api/build/post-rate-limited.json";
import topicsAfterBuild from "../../fixtures/api/build/topics-after-build.json";
import topicsEmpty from "../../fixtures/api/build/topics-empty.json";
import health from "../../fixtures/api/health.json";
import healthAvailable from "../../fixtures/api/health-generation-available.json";
import healthLlmFixtures from "../../fixtures/api/health-llm-fixtures.json";
import healthWorkerStopped from "../../fixtures/api/health-worker-stopped.json";
import invalidVersion from "../../fixtures/api/invalid-version.json";
import landscapeNotFound from "../../fixtures/api/landscape-not-found.json";
import paperInvalidId from "../../fixtures/api/paper-invalid-id.json";
import topics from "../../fixtures/api/topics.json";
import courseNotFound from "../../fixtures/api/course-not-found.json";
import courseUnavailable from "../../fixtures/api/course-unavailable.json";

export interface Recorded {
  name: string;
  /** `body` is the request body of a recorded POST. */
  request: { method: string; path: string; body?: unknown };
  /** Set on the build-flow recordings: where they came from. */
  source?: string;
  status: number;
  content_type: string;
  headers: Record<string, string>;
  body: unknown;
}

export const recorded = {
  health,
  healthAvailable,
  healthWorkerStopped,
  healthLlmFixtures,
  topics,
  landscapeNotFound,
  invalidVersion,
  paperInvalidId,
  courseNotFound,
  courseUnavailable,
} satisfies Record<string, Recorded>;

/**
 * The reading set of every stored landscape (fixtures/api/landscapes/ and fixtures/api/papers/,
 * `node scripts/record-fixtures.ts --landscapes` against the local API on `data/app.db`, GET
 * only): each landscape's document, graph and course, and every paper detail on it.
 */
const landscapeFiles = import.meta.glob<Recorded>("../../fixtures/api/landscapes/*.json", {
  eager: true,
  import: "default",
});
const paperFiles = import.meta.glob<Recorded>("../../fixtures/api/papers/*.json", {
  eager: true,
  import: "default",
});

function byName(files: Record<string, Recorded>): Map<string, Recorded> {
  return new Map(Object.values(files).map((r) => [r.name, r]));
}

export const reading = {
  landscapes: byName(landscapeFiles),
  papers: byName(paperFiles),
};

function named(map: Map<string, Recorded>, name: string): Recorded {
  const r = map.get(name);
  if (r === undefined) throw new Error(`no recording named ${name}`);
  return r;
}

/** `landscape-<slug>`, `graph-<slug>` or `course-<slug>`. */
export function landscapeRecording(kind: "landscape" | "graph" | "course", slug: string): Recorded {
  return named(reading.landscapes, `${kind}-${slug}`);
}

/** The recorded `GET /api/papers/<id>`. */
export function paperRecording(arxivId: string): Recorded {
  return named(reading.papers, `paper-${arxivId}`);
}

/**
 * The build-flow recordings (fixtures/api/build/): POST, DELETE and job states, recorded by
 * scripts/record_build_flow.py from a fixture-mode scratch server (recorded arXiv responses and
 * model replies, internet blocked, zero spend). FIXTURE-ONLY: they show the client's handling of
 * each response, never a live build.
 */
export const build = {
  cancelAccepted,
  cancelFinished,
  cancelForbidden,
  healthGenerationRunning,
  jobCancelled,
  jobComplete,
  jobFailingFailed,
  jobFailingQueued,
  jobFailingRunningSearch,
  jobInvalidId,
  jobNotFound,
  jobQueued,
  jobRunningExtract,
  jobRunningGraph,
  jobRunningMap,
  jobRunningSearch,
  jobSecondQueued,
  postCached,
  postCachedDevelopment,
  postCachedVariant,
  postCreated,
  postCreatedFailing,
  postCreatedSecond,
  postInvalidTopic,
  postJoined,
  postPaused,
  postRateLimited,
  topicsAfterBuild,
  topicsEmpty,
} satisfies Record<string, Recorded>;

export const allRecorded: Recorded[] = [
  ...Object.values(recorded),
  ...Object.values(build),
  ...reading.landscapes.values(),
  ...reading.papers.values(),
];

/**
 * A recorded job status as the generated type. The JSON import widens the enum strings to
 * `string`; the contract test has already checked each recording against the contract.
 */
export function jobOf(r: Recorded): JobStatus {
  return r.body as JobStatus;
}
