/**
 * Pure rules for showing and polling a build job: what the five stages are, which numeric
 * counts may be shown, and how long to wait between polls. Everything shown comes from the
 * API's job status; nothing is estimated here.
 */
import type { JobStatus } from "../../api/types";
import { isApiError } from "../../api/errors";

export type JobState = JobStatus["status"];
export type StageId = Exclude<JobStatus["stage"], "done">;

export const STAGES: readonly { id: StageId; label: string; note: string }[] = [
  { id: "search", label: "Search arXiv", note: "Running queries and removing duplicates." },
  { id: "rank", label: "Rank and select", note: "Scoring papers and choosing which to read." },
  {
    id: "extract",
    label: "Read papers",
    note: "Extracting claims and checking each one against its abstract.",
  },
  { id: "graph", label: "Link concepts", note: "Merging shared methods, tasks and datasets." },
  {
    id: "map",
    label: "Draw the landscape",
    note: "Grouping papers into themes and assembling the overview.",
  },
];

const FINAL: ReadonlySet<JobState> = new Set(["complete", "failed", "cancelled"]);

/** A job that will not change any more. */
export function isFinal(status: JobState): boolean {
  return FINAL.has(status);
}

/** A job that can still be cancelled. */
export function isActive(status: JobState): boolean {
  return status === "queued" || status === "running";
}

/** `GET /api/jobs/{job_id}` takes a UUID; anything else is not requested at all. */
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
export function isJobId(value: string | undefined): value is string {
  return value !== undefined && UUID.test(value);
}

export type StageState = "done" | "active" | "todo" | "failed" | "stopped";

/** The state of each of the five stages for a job. */
export function stageStates(job: Pick<JobStatus, "status" | "stage">): StageState[] {
  const current = STAGES.findIndex((s) => s.id === job.stage);
  return STAGES.map((_, i): StageState => {
    if (job.status === "complete" || job.stage === "done") return "done";
    if (job.status === "queued") return "todo";
    if (i < current) return "done";
    if (i > current) return "todo";
    if (job.status === "failed") return "failed";
    if (job.status === "cancelled") return "stopped";
    return "active";
  });
}

/** The counts a stage may report, in display order. Any other key is ignored. */
const DETAIL_LABELS: readonly (readonly [string, string])[] = [
  ["papers_found", "Papers found"],
  ["papers_stored", "Papers stored"],
  ["papers_total", "Papers chosen to read"],
  ["papers_cached", "Of those, already read"],
  ["papers_done", "Papers read"],
];

/** Labelled numeric counts from `stage_detail`; unknown keys and non-numbers are dropped. */
export function detailCounts(
  detail: JobStatus["stage_detail"],
): { label: string; value: number }[] {
  const counts: { label: string; value: number }[] = [];
  for (const [key, label] of DETAIL_LABELS) {
    const value = Object.prototype.hasOwnProperty.call(detail, key) ? detail[key] : undefined;
    if (typeof value === "number" && Number.isFinite(value) && value >= 0) {
      counts.push({ label, value });
    }
  }
  return counts;
}

/** Whole percent of the current stage, clamped to 0..100. */
export function stagePercent(progress: number): number {
  return Math.min(100, Math.max(0, Math.round(progress * 100)));
}

/** Polling rule: the API's `Retry-After` when sent, otherwise this interval; kept in bounds. */
export const DEFAULT_POLL_MS = 2_000;
export const MIN_POLL_MS = 1_000;
export const MAX_POLL_MS = 30_000;
/** After a failed poll with no `Retry-After`. */
export const ERROR_POLL_MS = 5_000;
/** Polling stops here and the person is asked to check again. */
export const CEILING_MS = 10 * 60 * 1000;

/**
 * The 1 s floor and 30 s ceiling are deliberate: the API sends `Retry-After: 2`, so the clamp
 * never changes today's behaviour, but a misconfigured or hostile value must not make the page
 * hammer the API (0) or look frozen for minutes (a large number).
 */
function bounded(seconds: number | null, fallback: number): number {
  if (seconds === null) return fallback;
  return Math.min(MAX_POLL_MS, Math.max(MIN_POLL_MS, seconds * 1000));
}

/**
 * Milliseconds to the next poll, or `false` to stop. Stops on a final state and on a refusal
 * (a 4xx problem such as 404: asking again cannot change it); keeps going, more slowly, after
 * a transient failure.
 */
export function pollDelay(
  last: { job: Pick<JobStatus, "status">; retryAfter: number | null } | undefined,
  error: unknown,
): number | false {
  if (last !== undefined && isFinal(last.job.status)) return false;
  if (isApiError(error)) {
    if (
      error.status !== null &&
      error.status >= 400 &&
      error.status < 500 &&
      error.status !== 429
    ) {
      return false;
    }
    return bounded(error.retryAfter, ERROR_POLL_MS);
  }
  if (error !== null && error !== undefined) return ERROR_POLL_MS;
  return bounded(last?.retryAfter ?? null, DEFAULT_POLL_MS);
}
