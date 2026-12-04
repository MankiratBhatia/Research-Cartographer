import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import { reading, recorded, type Recorded } from "./fixtures";

/** A response exactly as recorded: status, content type, kept headers and body. */
export function replay(r: Recorded): HttpResponse<string> {
  // A 204 carries no body (and no content type); everything else was recorded as JSON.
  const headers =
    r.content_type === "" ? r.headers : { "Content-Type": r.content_type, ...r.headers };
  return new HttpResponse(r.body === null ? null : JSON.stringify(r.body), {
    status: r.status,
    headers,
  });
}

/** What a recorded-call handler saw: the request body and the cancel token header. */
export interface Seen {
  body: unknown;
  cancelToken: string | null;
}

/**
 * A handler for one recorded call, matched by method and path. A POST is answered only when its
 * body equals the recorded request body (`matchBody: false` for a recording whose input the UI
 * cannot produce, such as the blank topic the client refuses to send); otherwise it is left
 * unhandled, which fails the test. Every request answered is appended to `seen`.
 */
export function recordedHandler(r: Recorded, options: { matchBody?: boolean; seen?: Seen[] } = {}) {
  const { matchBody = true, seen } = options;
  const method = r.request.method.toLowerCase() as "get" | "post" | "delete";
  return http[method](`*${r.request.path}`, async ({ request }) => {
    const text = await request.text();
    const body: unknown = text === "" ? undefined : JSON.parse(text);
    if (matchBody && r.request.body !== undefined) {
      // The generated type makes `force_refresh` explicit; the recordings leave its default out.
      const { force_refresh: refresh, ...rest } = (body ?? {}) as Record<string, unknown>;
      if (refresh === true || JSON.stringify(rest) !== JSON.stringify(r.request.body)) {
        return undefined;
      }
    }
    seen?.push({ body, cancelToken: request.headers.get("X-Cancel-Token") });
    return replay(r);
  });
}

/**
 * Answers GET `path` with the recordings in order, one per request, and repeats the last one
 * after that. `count()` is the number of requests so far.
 */
export function sequenceHandler(path: string, steps: Recorded[]) {
  let served = 0;
  const handler = http.get(`*${path}`, () => {
    const step = steps[Math.min(served, steps.length - 1)];
    served += 1;
    if (step === undefined) throw new Error("a sequence needs at least one recording");
    return replay(step);
  });
  return { handler, count: () => served };
}

/**
 * Default handlers: the happy path of the recorded API, including every stored landscape's
 * reading set (document, graph, course, paper details). Override per test with server.use.
 */
export const handlers = [
  http.get("*/api/health", () => replay(recorded.health)),
  http.get("*/api/topics", () => replay(recorded.topics)),
  ...[...reading.landscapes.values(), ...reading.papers.values()].map((r) =>
    http.get(`*${r.request.path}`, () => replay(r)),
  ),
];

export const server = setupServer(...handlers);

/**
 * Requests no handler answered during the current test. setup.ts fails the test when this is
 * not empty, so an unrecorded request cannot hide behind an error state the page shows anyway.
 */
export const unhandled: string[] = [];

/** For a test that makes an unhandled request on purpose: returns and clears the list. */
export function takeUnhandled(): string[] {
  return unhandled.splice(0, unhandled.length);
}
