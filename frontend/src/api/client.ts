/**
 * The typed API client. Paths, parameters and bodies come from the generated contract types;
 * `unwrap` turns every failure into an `ApiError`.
 */
import createClient from "openapi-fetch";
import { apiBaseUrl } from "../lib/env";
import { ApiError, isAbortError, parseRetryAfter } from "./errors";
import type { paths } from "./types";

export type ApiClient = ReturnType<typeof createClient<paths>>;

/** `""` resolves to the page's origin, so relative calls work in browsers and in jsdom alike. */
function resolveBase(base: string): string {
  return base !== "" ? base : (globalThis.location?.origin ?? "");
}

export function makeApiClient(base: string = apiBaseUrl): ApiClient {
  return createClient<paths>({
    baseUrl: resolveBase(base),
    // Looked up per call (not captured at creation), so test interceptors always apply.
    fetch: (request: Request) => globalThis.fetch(request),
    headers: { Accept: "application/json, application/problem+json" },
    // No cookies or credentials: the API needs none.
    credentials: "omit",
  });
}

export const api: ApiClient = makeApiClient();

type Outcome<T> = { data?: T; error?: unknown; response: Response };

/** A successful call: its data, its HTTP status and the `Retry-After` seconds, when sent. */
export interface Answered<T> {
  data: T;
  status: number;
  retryAfter: number | null;
}

/**
 * Runs one call and returns its data with the status and `Retry-After`, or throws an
 * `ApiError`. An abort (a query that was cancelled) is rethrown as it is, so TanStack Query can
 * recognise it.
 */
export async function unwrapAnswer<T>(call: () => Promise<Outcome<T>>): Promise<Answered<T>> {
  let outcome: Outcome<T>;
  try {
    outcome = await call();
  } catch (cause) {
    if (isAbortError(cause)) throw cause;
    // A success status whose body is not JSON makes the client's JSON.parse throw.
    if (cause instanceof SyntaxError) throw ApiError.malformed(200, cause);
    throw ApiError.network(cause);
  }
  if (!outcome.response.ok) throw ApiError.fromResponse(outcome.response, outcome.error);
  return {
    data: outcome.data as T,
    status: outcome.response.status,
    retryAfter: parseRetryAfter(outcome.response.headers.get("Retry-After")),
  };
}

/** Like `unwrapAnswer`, for a caller that needs only the data. */
export async function unwrap<T>(call: () => Promise<Outcome<T>>): Promise<T> {
  return (await unwrapAnswer(call)).data;
}
