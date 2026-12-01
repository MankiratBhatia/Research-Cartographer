import type { HealthResponse } from "../../api/types";

export type BadgeTone = "ok" | "warn" | "bad" | "neutral";

export interface GenerationBadgeInfo {
  kind: "checking" | "available" | "paused" | "worker-unavailable" | "unknown";
  label: string;
  tone: BadgeTone;
}

/**
 * The generation badge, derived only from `/api/health`'s `generation` object (the one rule the
 * API also applies to `POST /api/landscapes`). No health answer is never read as "available".
 */
export function generationBadge(
  health: HealthResponse | undefined,
  failed: boolean,
): GenerationBadgeInfo {
  if (health === undefined) {
    return failed
      ? { kind: "unknown", label: "Status unknown", tone: "neutral" }
      : { kind: "checking", label: "Checking status", tone: "neutral" };
  }
  const g = health.generation;
  if (g.available) return { kind: "available", label: "Builds available", tone: "ok" };
  if (g.reason === "WORKER_UNAVAILABLE") {
    return { kind: "worker-unavailable", label: "Worker unavailable", tone: "bad" };
  }
  return { kind: "paused", label: "Builds paused", tone: "warn" };
}

export const TONE_CLASSES: Record<BadgeTone, string> = {
  ok: "bg-ok-soft text-ok",
  warn: "bg-warn-soft text-warn",
  bad: "bg-bad-soft text-bad",
  neutral: "bg-surface-2 text-muted",
};
