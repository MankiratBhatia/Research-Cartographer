import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { recorded } from "../test/fixtures";
import {
  API_ERROR_CODES,
  ApiError,
  PIPELINE_ERROR_CODES,
  shouldRetry,
  userMessage,
} from "./errors";

function enumValues(file: string, className: string): string[] {
  const backend = resolve(dirname(fileURLToPath(import.meta.url)), "../../../backend");
  const source = readFileSync(resolve(backend, file), "utf8");
  const start = source.indexOf(`class ${className}(`);
  expect(start, `${className} in ${file}`).toBeGreaterThanOrEqual(0);
  const body = source.slice(start).split(/\n(?=\S)/)[0] ?? "";
  const members = [...body.matchAll(/^ {4}([A-Z][A-Z0-9_]*)\s*=\s*(.*)$/gm)];
  // Every member must be a plain string literal, or the pin could silently skip one.
  const values = members.map((m) => /^"([^"]+)"/.exec(m[2] ?? "")?.[1]);
  expect(values, `${className} members are all string literals`).not.toContain(undefined);
  return values as string[];
}

function response(status: number, headers: Record<string, string> = {}): Response {
  return new Response(null, { status, headers });
}

describe("error codes are pinned to the backend", () => {
  it("matches ApiErrorCode", () => {
    expect([...API_ERROR_CODES]).toEqual(enumValues("app/api/errors.py", "ApiErrorCode"));
  });
  it("matches PipelineErrorCode", () => {
    expect([...PIPELINE_ERROR_CODES]).toEqual(
      enumValues("app/pipeline/errors.py", "PipelineErrorCode"),
    );
  });
});

describe("ApiError.fromResponse", () => {
  it("reads a recorded problem", () => {
    const r = recorded.landscapeNotFound;
    const error = ApiError.fromResponse(response(r.status), r.body);
    expect(error.kind).toBe("problem");
    expect(error.status).toBe(404);
    expect(error.code).toBe("LANDSCAPE_NOT_FOUND");
    expect(userMessage(error)).toBe(r.body.detail);
  });

  it("keeps a numeric Retry-After and ignores anything else", () => {
    const body = { ...recorded.paperInvalidId.body, status: 429, code: "RATE_LIMITED" };
    expect(ApiError.fromResponse(response(429, { "Retry-After": "12" }), body).retryAfter).toBe(12);
    expect(
      ApiError.fromResponse(response(429, { "Retry-After": "soon" }), body).retryAfter,
    ).toBeNull();
  });

  it("never passes a non-problem body through to the user", () => {
    const page = "<html><body>Bad gateway <script>alert(1)</script></body></html>";
    const error = ApiError.fromResponse(response(502), page);
    expect(error.kind).toBe("http");
    expect(error.detail).toBeNull();
    expect(userMessage(error)).toBe("Could not reach the API (HTTP 502).");
  });

  it.each([502, 503, 504])("says the API could not be reached for a bare %i", (status) => {
    const error = ApiError.fromResponse(response(status), "<html>upstream</html>");
    expect(error.kind).toBe("http");
    expect(userMessage(error)).toBe(`Could not reach the API (HTTP ${String(status)}).`);
  });

  it("keeps the API's own detail for a 503 that carries a problem body", () => {
    const body = { ...recorded.paperInvalidId.body, status: 503, code: "NEW_JOBS_DISABLED" };
    const error = ApiError.fromResponse(response(503), body);
    expect(error.kind).toBe("problem");
    expect(userMessage(error)).toBe(body.detail);
  });

  it("keeps the generic sentence for other statuses without a problem body", () => {
    const error = ApiError.fromResponse(response(500), "<html>oops</html>");
    expect(userMessage(error)).toBe("The API answered with an unexpected error (HTTP 500).");
  });

  it("treats a JSON body without the problem fields as plain HTTP", () => {
    const error = ApiError.fromResponse(response(500), { detail: "Traceback (most recent…)" });
    expect(error.kind).toBe("http");
    expect(userMessage(error)).not.toContain("Traceback");
  });
});

describe("userMessage", () => {
  it("has fixed sentences for network, malformed and unknown errors", () => {
    expect(userMessage(ApiError.network(new TypeError("fetch failed")))).toMatch(
      /could not reach the API/,
    );
    expect(userMessage(ApiError.malformed(200, new SyntaxError("x")))).toMatch(/could not read/);
    expect(userMessage(new Error("secret internals"))).not.toContain("secret");
  });
});

describe("shouldRetry", () => {
  const problem = (status: number, code: string) =>
    ApiError.fromResponse(response(status), { ...recorded.paperInvalidId.body, status, code });

  it("retries network errors and 5xx a bounded number of times", () => {
    expect(shouldRetry(0, ApiError.network(null))).toBe(true);
    expect(shouldRetry(1, problem(500, "INTERNAL_ERROR"))).toBe(true);
    expect(shouldRetry(2, ApiError.network(null))).toBe(false);
  });

  it("never retries refusals", () => {
    expect(shouldRetry(0, problem(404, "LANDSCAPE_NOT_FOUND"))).toBe(false);
    expect(shouldRetry(0, problem(503, "NEW_JOBS_DISABLED"))).toBe(false);
    expect(shouldRetry(0, problem(503, "WORKER_UNAVAILABLE"))).toBe(false);
    expect(shouldRetry(0, problem(429, "RATE_LIMITED"))).toBe(false);
    expect(shouldRetry(0, ApiError.malformed(200, null))).toBe(false);
    expect(shouldRetry(0, new Error("not an API error"))).toBe(false);
  });
});
