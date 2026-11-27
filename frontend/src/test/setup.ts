import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, expect } from "vitest";
import { server, unhandled } from "./server";

// A request without a handler is rejected (never sent to a real network), recorded, and fails
// the test in afterEach.
beforeAll(() =>
  server.listen({
    onUnhandledFrame({ frame, defaults }) {
      const request = (frame.data as { request?: Request } | undefined)?.request;
      unhandled.push(request ? `${request.method} ${request.url}` : frame.protocol);
      defaults.error();
    },
  }),
);
afterEach(() => {
  cleanup();
  server.resetHandlers();
  const seen = unhandled.splice(0, unhandled.length);
  expect(seen, "requests no MSW handler answered").toEqual([]);
});
afterAll(() => server.close());
