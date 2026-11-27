/**
 * Recorded API responses (fixtures/api/, written by scripts/record-fixtures.ts from the local
 * API in Development Mode). Tests replay these instead of hand-writing API bodies.
 */
import health from "../../fixtures/api/health.json";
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
  topics,
  landscapeNotFound,
  invalidVersion,
  paperInvalidId,
} satisfies Record<string, Recorded>;
