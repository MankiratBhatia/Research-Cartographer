/**
 * Recorded API responses (fixtures/api/, written by scripts/record-fixtures.ts from the local
 * API in Development Mode). Tests replay these instead of hand-writing API bodies.
 *
 * The three health-* variants (generation available, worker stopped, fixture replies) are
 * recorded from the real app in process, GET only, zero spend, with
 * `python -m scripts.record_health_variants frontend/fixtures/api` (backend side, not the
 * loopback recorder in scripts/record-fixtures.ts).
 */
import health from "../../fixtures/api/health.json";
import healthAvailable from "../../fixtures/api/health-generation-available.json";
import healthLlmFixtures from "../../fixtures/api/health-llm-fixtures.json";
import healthWorkerStopped from "../../fixtures/api/health-worker-stopped.json";
import invalidVersion from "../../fixtures/api/invalid-version.json";
import landscapeNotFound from "../../fixtures/api/landscape-not-found.json";
import paperInvalidId from "../../fixtures/api/paper-invalid-id.json";
import topics from "../../fixtures/api/topics.json";

export interface Recorded {
  name: string;
  request: { method: string; path: string };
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
} satisfies Record<string, Recorded>;
