/**
 * One error type for every way an API call can fail, and the rules the UI applies to it.
 *
 * The API answers errors with RFC 7807 problems carrying a stable `code` and a `detail` built
 * only by the API: a fixed sentence, or for INVALID_REQUEST field locations plus pydantic's
 * message templates (never exception text or the rejected input). So a problem's `detail` may
 * be shown to a person. Anything else (a proxy's HTML page, a cut-off body) is never shown:
 * only a fixed sentence and the HTTP status.
 */

/** `app/api/errors.py` `ApiErrorCode`; pinned equal by errors.test.ts. */
export const API_ERROR_CODES = [
  "INVALID_REQUEST",
  "INVALID_TOPIC",
  "NOT_FOUND",
  "METHOD_NOT_ALLOWED",
  "JOB_NOT_FOUND",
  "JOB_NOT_ACTIVE",
  "JOB_NOT_CANCELLED",
  "LANDSCAPE_NOT_FOUND",
  "LANDSCAPE_UNAVAILABLE",
  "PAPER_NOT_FOUND",
  "INSIGHT_NOT_FOUND",
  "COURSE_NOT_FOUND",
  "COURSE_UNAVAILABLE",
  "CURRICULUM_COURSE_NOT_FOUND",
  "CURRICULUM_COURSE_UNAVAILABLE",
  "LESSON_NOT_FOUND",
  "CONCEPT_NOT_FOUND",
  "PASSAGE_NOT_FOUND",
  "TOPIC_BUSY",
  "RATE_LIMITED",
  "CANCEL_FORBIDDEN",
  "NEW_JOBS_DISABLED",
  "WORKER_UNAVAILABLE",
  "SERVICE_UNAVAILABLE",
  "HTTP_ERROR",
  "INTERNAL_ERROR",
] as const;

/** `app/pipeline/errors.py` `PipelineErrorCode` (a failed job's code); pinned by errors.test.ts. */
export const PIPELINE_ERROR_CODES = [
  "TOPIC_TOO_BROAD",
  "NO_PAPERS_FOUND",
  "UPSTREAM_ARXIV_ERROR",
  "UPSTREAM_LLM_ERROR",
  "LLM_BUDGET_EXCEEDED",
  "EXTRACTION_MOSTLY_FAILED",
  "SERVICE_NOT_CONFIGURED",
  "INVALID_TOPIC",
  "JOB_ABANDONED",
  "INTERNAL_ERROR",
] as const;

export type ApiErrorCode = (typeof API_ERROR_CODES)[number];
export type PipelineErrorCode = (typeof PIPELINE_ERROR_CODES)[number];

import type { ProblemDetail } from "./types";

/**
 * - `problem`: the API answered with a well-formed problem body.
 * - `http`: an error status without a readable problem (for example a proxy's page).
 * - `network`: no answer at all (offline, refused, DNS, CORS).
 * - `malformed`: a success status whose body could not be read.
 */
export type ApiErrorKind = "problem" | "http" | "network" | "malformed";

/** The generated ProblemDetail's required fields (optional ones such as `instance` excluded). */
type RequiredProblemField = {
  [K in keyof ProblemDetail]-?: undefined extends ProblemDetail[K] ? never : K;
}[keyof ProblemDetail];

type TypeName<T> = T extends string ? "string" : T extends number ? "number" : never;

/**
 * The runtime shape check, tied to the generated type: renaming, adding or retyping a required
 * ProblemDetail field in the contract makes this object fail to compile after `npm run gen:api`.
 */
const PROBLEM_FIELDS: { [K in RequiredProblemField]: TypeName<ProblemDetail[K]> } = {
  type: "string",
  title: "string",
  status: "number",
  detail: "string",
  code: "string",
};

function isProblemBody(body: unknown): body is ProblemDetail {
  if (typeof body !== "object" || body === null) return false;
  const b = body as Record<string, unknown>;
  return (Object.keys(PROBLEM_FIELDS) as RequiredProblemField[]).every(
    (k) => typeof b[k] === PROBLEM_FIELDS[k] && (k !== "status" || Number.isInteger(b[k])),
  );
}

/** `Retry-After` as whole seconds; an HTTP date or anything else is ignored (null). */
export function parseRetryAfter(value: string | null): number | null {
  if (value === null || !/^\d{1,6}$/.test(value.trim())) return null;
  return Number(value.trim());
}

export class ApiError extends Error {
  override name = "ApiError";
  readonly kind: ApiErrorKind;
  /** HTTP status; null for a network error. */
  readonly status: number | null;
  /** The problem's stable code; null unless `kind` is `problem`. */
  readonly code: string | null;
  /** The problem's fixed title and detail sentence; null unless `kind` is `problem`. */
  readonly title: string | null;
  readonly detail: string | null;
  /** Seconds from a `Retry-After` header, when the API sent one. */
  readonly retryAfter: number | null;

  constructor(init: {
    kind: ApiErrorKind;
    status?: number | null;
    code?: string | null;
    title?: string | null;
    detail?: string | null;
    retryAfter?: number | null;
    cause?: unknown;
  }) {
    super(`API ${init.kind} error${init.status ? ` (HTTP ${String(init.status)})` : ""}`, {
      cause: init.cause,
    });
    this.kind = init.kind;
    this.status = init.status ?? null;
    this.code = init.code ?? null;
    this.title = init.title ?? null;
    this.detail = init.detail ?? null;
    this.retryAfter = init.retryAfter ?? null;
  }

  /** From an error response; `body` is what the client parsed (JSON if it could). */
  static fromResponse(response: Response, body: unknown): ApiError {
    const retryAfter = parseRetryAfter(response.headers.get("Retry-After"));
    if (isProblemBody(body)) {
      return new ApiError({
        kind: "problem",
        status: response.status,
        code: body.code,
        title: body.title,
        detail: body.detail,
        retryAfter,
      });
    }
    return new ApiError({ kind: "http", status: response.status, retryAfter });
  }

  static network(cause: unknown): ApiError {
    return new ApiError({ kind: "network", cause });
  }

  static malformed(status: number, cause: unknown): ApiError {
    return new ApiError({ kind: "malformed", status, cause });
  }

  /** True when the API refused because builds are switched off or the worker is down. */
  get isGenerationUnavailable(): boolean {
    return this.code === "NEW_JOBS_DISABLED" || this.code === "WORKER_UNAVAILABLE";
  }
}

export function isApiError(error: unknown): error is ApiError {
  return error instanceof ApiError;
}

/** By name, not class: the DOMException class differs between realms (browser, Node, jsdom). */
export function isAbortError(error: unknown): boolean {
  return (
    typeof error === "object" &&
    error !== null &&
    (error as { name?: unknown }).name === "AbortError"
  );
}

/** A sentence for a person. Only a problem's own `detail` is ever passed through. */
export function userMessage(error: unknown): string {
  if (!isApiError(error)) return "Something went wrong in NOVARA. Reload the page to try again.";
  switch (error.kind) {
    case "problem":
      return error.detail ?? "The API could not complete the request.";
    case "network":
      return "NOVARA could not reach the API. Check that the backend is running, then try again.";
    case "malformed":
      return "The API sent a response NOVARA could not read.";
    case "http":
      // A gateway status without a problem body comes from a proxy or host in front of the API
      // (the dev proxy answers 502 when the backend is down), not from the API itself. A 503
      // that carries a problem body is the API speaking and keeps its own `detail` above.
      if (error.status === 502 || error.status === 503 || error.status === 504) {
        return `Could not reach the API (HTTP ${String(error.status)}).`;
      }
      return `The API answered with an unexpected error (HTTP ${String(error.status)}).`;
  }
}

const MAX_RETRIES = 2;

/** TanStack Query `retry`: only transient failures, never a refusal the user can't change. */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  if (failureCount >= MAX_RETRIES || !isApiError(error)) return false;
  if (error.kind === "network") return true;
  if (error.kind === "malformed" || error.status === null) return false;
  if (error.isGenerationUnavailable || error.code === "RATE_LIMITED") return false;
  return error.status >= 500;
}
