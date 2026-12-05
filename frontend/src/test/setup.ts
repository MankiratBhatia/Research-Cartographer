import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, expect } from "vitest";
import { clearBlock } from "../features/atlas/rateLimit";
import { forgetAllBuilds } from "../features/build/buildSessions";
import { server, unhandled } from "./server";
import { forgetVisit } from "../lib/storage";

// jsdom lacks three browser features the shell uses. These stand-ins are for tests only; the
// browser tests (e2e/) run the real ones.
if (typeof window !== "undefined") {
  if (typeof HTMLDialogElement !== "undefined") {
    HTMLDialogElement.prototype.showModal = function showModal(this: HTMLDialogElement) {
      this.setAttribute("open", "");
      // Browsers move focus into the dialog (its first focusable control).
      this.querySelector<HTMLElement>("input, button, [href]")?.focus();
    };
    HTMLDialogElement.prototype.close = function close(this: HTMLDialogElement) {
      if (!this.hasAttribute("open")) return;
      this.removeAttribute("open");
      this.dispatchEvent(new Event("close"));
    };
  }
  // Width queries are answered against window.innerWidth (jsdom: 1024 px, a tablet-sized
  // window), so a test can set innerWidth to try the phone or the wide layout.
  window.matchMedia = (query: string): MediaQueryList => {
    const min = /\(min-width:\s*(\d+)px\)/.exec(query);
    const matches = min?.[1] !== undefined && window.innerWidth >= Number(min[1]);
    return {
      matches,
      media: query,
      onchange: null,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      addListener: () => undefined,
      removeListener: () => undefined,
      dispatchEvent: () => false,
    };
  };
  globalThis.ResizeObserver ??= class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
  Object.defineProperty(Element.prototype, "scrollIntoView", {
    value: () => undefined,
    configurable: true,
  });
}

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
  forgetAllBuilds();
  clearBlock();
  // Local progress and history must not leak from one test into the next.
  if (typeof window !== "undefined") window.localStorage.clear();
  forgetVisit();
  server.resetHandlers();
  const seen = unhandled.splice(0, unhandled.length);
  expect(seen, "requests no MSW handler answered").toEqual([]);
});
afterAll(() => server.close());
