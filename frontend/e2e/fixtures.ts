import { readdirSync, readFileSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { test as base, expect, type Page } from "@playwright/test";

export interface Recorded {
  name: string;
  request: { method: string; path: string; body?: unknown };
  status: number;
  content_type: string;
  headers: Record<string, string>;
  body: unknown;
}

const DIR = new URL("../fixtures/api/", import.meta.url);

const BUILD_DIR = new URL("build/", DIR);

const read = (dir: URL) =>
  readdirSync(dir)
    .filter((f) => f.endsWith(".json"))
    .map((f) => JSON.parse(readFileSync(new URL(f, dir), "utf8")) as Recorded);

/**
 * Every recording: the GET recordings of fixtures/api/ and the build-flow recordings of
 * fixtures/api/build/ (POST, DELETE and job states, FIXTURE-ONLY: recorded from a fixture-mode
 * scratch server with zero spend). The build-flow ones are never served by default; a test asks
 * for them by name.
 */
const all = [
  ...read(DIR),
  ...read(BUILD_DIR),
  // Every stored landscape's reading set (document, graph, course, paper details), GET only.
  ...read(new URL("landscapes/", DIR)),
  ...read(new URL("papers/", DIR)),
];

/**
 * Recorded responses keyed by "GET /api/path?query" (see scripts/record-fixtures.ts). The
 * health-* variants share the health path, so they are served only when a test asks for them
 * by name (`useRecording`), never by default.
 */
const BUILD_DIR_NAMES = new Set(read(BUILD_DIR).map((r) => r.name));

export const recorded = new Map<string, Recorded>(
  all
    .filter((r) => !/^health-/.test(r.name) && !BUILD_DIR_NAMES.has(r.name))
    .map((r) => [`${r.request.method} ${r.request.path}`, r]),
);

function recording(name: string): Recorded {
  const r = all.find((x) => x.name === name);
  if (r === undefined) throw new Error(`no recording named ${name}`);
  return r;
}

/** A recording's body (a build-flow recording is found by name too). */
export function bodyOf<T>(name: string): T {
  return recording(name).body as T;
}

function fulfil(r: Recorded) {
  return {
    status: r.status,
    headers: r.content_type === "" ? r.headers : { "Content-Type": r.content_type, ...r.headers },
    ...(r.body === null ? {} : { body: JSON.stringify(r.body) }),
  };
}

/** The `X-Cancel-Token` values the page sent, so a test can check what was sent where. */
export type Seen = { body: unknown; cancelToken: string | null }[];

/**
 * Serves a named recording for its method and path, for this page only. A POST is answered
 * only when its topic equals the recorded one (`matchBody: false` for a recorded input the page
 * cannot send, such as a blank topic); any other request falls through to the default handler,
 * which fails the test as unrecorded.
 */
export async function useRecording(
  page: Page,
  name: string,
  options: { matchBody?: boolean; seen?: Seen } = {},
): Promise<void> {
  const r = recording(name);
  const { matchBody = true, seen } = options;
  await page.route(
    (url) => url.pathname === r.request.path,
    async (route) => {
      const request = route.request();
      if (request.method() !== r.request.method) return route.fallback();
      const body: unknown = request.postData() === null ? undefined : request.postDataJSON();
      if (matchBody && r.request.body !== undefined) {
        const { force_refresh: refresh, ...rest } = (body ?? {}) as Record<string, unknown>;
        if (refresh === true || JSON.stringify(rest) !== JSON.stringify(r.request.body)) {
          return route.fallback();
        }
      }
      seen?.push({ body, cancelToken: request.headers()["x-cancel-token"] ?? null });
      return route.fulfill(fulfil(r));
    },
  );
}

/**
 * Serves GET `path` with the named recordings in order, one per request, repeating the last.
 * `served()` is the number of requests so far.
 */
export async function useSequence(
  page: Page,
  path: string,
  names: string[],
): Promise<{ served: () => number }> {
  const steps = names.map(recording);
  let served = 0;
  await page.route(
    (url) => url.pathname === path,
    async (route) => {
      if (route.request().method() !== "GET") return route.fallback();
      const step = steps[Math.min(served, steps.length - 1)];
      served += 1;
      if (step === undefined) throw new Error("a sequence needs at least one recording");
      return route.fulfill(fulfil(step));
    },
  );
  return { served: () => served };
}

export function recordedBody<T>(key: string): T {
  const r = recorded.get(key);
  if (r === undefined) throw new Error(`no recording for ${key}`);
  return r.body as T;
}

interface Guard {
  /** Requests the recordings could not answer, and requests that tried to leave the origin. */
  unexpected: string[];
  /** Console errors and uncaught page errors. */
  errors: string[];
}

async function guard(page: Page, baseURL: string): Promise<Guard> {
  const g: Guard = { unexpected: [], errors: [] };
  const origin = new URL(baseURL).origin;
  page.on("console", (m) => {
    if (m.type() === "error") g.errors.push(m.text());
  });
  page.on("pageerror", (e) => g.errors.push(e.message));

  // Registered first, so matched last: anything leaving the preview origin is aborted.
  await page.route(
    (url) => url.origin !== origin,
    async (route) => {
      g.unexpected.push(`external ${route.request().url()}`);
      await route.abort("blockedbyclient");
    },
  );
  await page.route(
    (url) => url.origin === origin && url.pathname.startsWith("/api/"),
    async (route) => {
      const url = new URL(route.request().url());
      const key = `${route.request().method()} ${url.pathname}${url.search}`;
      const r = recorded.get(key);
      if (r === undefined) {
        g.unexpected.push(`unrecorded ${key}`);
        await route.abort("failed");
        return;
      }
      await route.fulfill({
        status: r.status,
        headers: { "Content-Type": r.content_type, ...r.headers },
        body: JSON.stringify(r.body),
      });
    },
  );
  return g;
}

export const test = base.extend<{ guard: Guard }>({
  guard: async ({ page, baseURL }, use) => {
    const g = await guard(page, baseURL ?? "");
    await use(g);
    expect(g.unexpected, "requests outside the recordings").toEqual([]);
  },
});

/**
 * WCAG 2.1 A/AA violations on the current page, as "rule: target" strings. Waits first for any
 * running transition or animation to end: after a theme switch a card's background fades while
 * its text changes at once, and axe measuring mid-fade reports contrast the page never settles on.
 */
export async function a11yViolations(page: Page): Promise<string[]> {
  await page.evaluate(async () => {
    // getAnimations() flushes style first, so transitions the switch just started are included.
    await Promise.all(document.getAnimations().map((a) => a.finished.catch(() => undefined)));
  });
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  return result.violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.target.join(" ")}`));
}

export { expect };
