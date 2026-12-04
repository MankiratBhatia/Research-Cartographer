import { describe, expect, it } from "vitest";
import { ApiError } from "../../api/errors";
import { build, jobOf } from "../../test/fixtures";
import {
  CEILING_MS,
  DEFAULT_POLL_MS,
  detailCounts,
  ERROR_POLL_MS,
  isActive,
  isFinal,
  isJobId,
  MAX_POLL_MS,
  MIN_POLL_MS,
  pollDelay,
  stagePercent,
  stageStates,
} from "./jobStatus";

const queued = { job: jobOf(build.jobQueued), retryAfter: 2 };
const complete = { job: jobOf(build.jobComplete), retryAfter: null };

describe("isJobId", () => {
  it("accepts a UUID and nothing else", () => {
    expect(isJobId(build.jobQueued.body.job_id)).toBe(true);
    expect(isJobId("00000000-0000-4000-8000-000000000000")).toBe(true);
    for (const bad of [undefined, "", "not-a-job-id", "../status", "b44676cc-5e45-4c99-80a3"]) {
      expect(isJobId(bad)).toBe(false);
    }
  });
});

describe("job states", () => {
  it("separates active from final", () => {
    expect(["queued", "running"].every((s) => isActive(s as "queued"))).toBe(true);
    for (const s of ["complete", "failed", "cancelled"] as const) {
      expect(isFinal(s)).toBe(true);
      expect(isActive(s)).toBe(false);
    }
  });
});

describe("stageStates", () => {
  it("marks earlier stages done, the current one active and later ones waiting", () => {
    expect(stageStates(jobOf(build.jobRunningExtract))).toEqual([
      "done",
      "done",
      "active",
      "todo",
      "todo",
    ]);
  });

  it("starts nothing while queued, and finishes everything when complete", () => {
    expect(stageStates(jobOf(build.jobQueued))).toEqual(Array(5).fill("todo"));
    expect(stageStates(jobOf(build.jobComplete))).toEqual(Array(5).fill("done"));
  });

  it("shows where a failed or cancelled build stopped", () => {
    expect(stageStates(jobOf(build.jobFailingFailed))).toEqual([
      "failed",
      "todo",
      "todo",
      "todo",
      "todo",
    ]);
    expect(stageStates(jobOf(build.jobCancelled))[0]).toBe("stopped");
  });
});

describe("detailCounts", () => {
  it("shows labelled numeric counts in a fixed order and ignores anything else", () => {
    const detail = {
      ...build.jobRunningMap.body.stage_detail,
      surprise: 9,
      flag: true,
    };
    const counts = detailCounts(detail);
    expect(counts.map((c) => c.value)).toEqual([52, 52, 40, 0, 40]);
    expect(counts.map((c) => c.label)).not.toContain("surprise");
    expect(detailCounts({ papers_found: true, papers_done: -1 })).toEqual([]);
    expect(detailCounts({})).toEqual([]);
  });

  it("does not read inherited keys", () => {
    expect(detailCounts(JSON.parse('{"__proto__": {"papers_found": 5}}') as never)).toEqual([]);
  });
});

describe("stagePercent", () => {
  it("rounds and clamps", () => {
    expect(stagePercent(0.5)).toBe(50);
    expect(stagePercent(-1)).toBe(0);
    expect(stagePercent(2)).toBe(100);
  });
});

describe("pollDelay", () => {
  it("uses the Retry-After seconds when the API sent one", () => {
    expect(pollDelay({ ...queued, retryAfter: 5 }, null)).toBe(5000);
  });

  it("falls back to 2 seconds without one", () => {
    expect(pollDelay({ ...queued, retryAfter: null }, null)).toBe(DEFAULT_POLL_MS);
    expect(pollDelay(undefined, null)).toBe(DEFAULT_POLL_MS);
  });

  it("keeps the wait within bounds", () => {
    expect(pollDelay({ ...queued, retryAfter: 0 }, null)).toBe(MIN_POLL_MS);
    expect(pollDelay({ ...queued, retryAfter: 3600 }, null)).toBe(MAX_POLL_MS);
  });

  it("stops on every final state", () => {
    expect(pollDelay(complete, null)).toBe(false);
    expect(pollDelay({ job: jobOf(build.jobFailingFailed), retryAfter: null }, null)).toBe(false);
    expect(pollDelay({ job: jobOf(build.jobCancelled), retryAfter: null }, null)).toBe(false);
  });

  it("stops on a refusal but keeps trying after a transient failure", () => {
    const notFound = new ApiError({ kind: "problem", status: 404, code: "JOB_NOT_FOUND" });
    expect(pollDelay(undefined, notFound)).toBe(false);
    expect(pollDelay(queued, ApiError.network(new Error("offline")))).toBe(ERROR_POLL_MS);
    expect(pollDelay(queued, new ApiError({ kind: "http", status: 502 }))).toBe(ERROR_POLL_MS);
    expect(pollDelay(queued, new ApiError({ kind: "http", status: 429, retryAfter: 7 }))).toBe(
      7000,
    );
  });

  it("has a ten minute ceiling", () => {
    expect(CEILING_MS).toBe(600_000);
  });
});
