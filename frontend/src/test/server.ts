import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";
import { recorded, type Recorded } from "./fixtures";

/** A response exactly as recorded: status, content type, kept headers and body. */
export function replay(r: Recorded): HttpResponse<string> {
  return new HttpResponse(JSON.stringify(r.body), {
    status: r.status,
    headers: { "Content-Type": r.content_type, ...r.headers },
  });
}

/** Default handlers: the happy path of the recorded API. Override per test with server.use. */
export const handlers = [
  http.get("*/api/health", () => replay(recorded.health)),
  http.get("*/api/topics", () => replay(recorded.topics)),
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
