import { readdirSync, readFileSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { test as base, expect, type Page } from "@playwright/test";

interface Recorded {
  name: string;
  request: { method: string; path: string };
  status: number;
  content_type: string;
  headers: Record<string, string>;
  body: unknown;
}

const DIR = new URL("../fixtures/api/", import.meta.url);

const all = readdirSync(DIR)
  .filter((f) => f.endsWith(".json"))
  .map((f) => JSON.parse(readFileSync(new URL(f, DIR), "utf8")) as Recorded);

/**
 * Recorded responses keyed by "GET /api/path?query" (see scripts/record-fixtures.ts). The
 * health-* variants share the health path, so they are served only when a test asks for them
 * by name (`useRecording`), never by default.
 */
export const recorded = new Map<string, Recorded>(
  all
    .filter((r) => !/^health-/.test(r.name))
    .map((r) => [`${r.request.method} ${r.request.path}`, r]),
);

/** Serves a named recording (e.g. "health-worker-stopped") for its path, for this page only. */
export async function useRecording(page: Page, name: string): Promise<void> {
  const r = all.find((x) => x.name === name);
  if (r === undefined) throw new Error(`no recording named ${name}`);
  await page.route(
    (url) => url.pathname === r.request.path,
    (route) =>
      route.fulfill({
        status: r.status,
        headers: { "Content-Type": r.content_type, ...r.headers },
        body: JSON.stringify(r.body),
      }),
  );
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

/** WCAG 2.1 A/AA violations on the current page, as "rule: target" strings. */
export async function a11yViolations(page: Page): Promise<string[]> {
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  return result.violations.flatMap((v) => v.nodes.map((n) => `${v.id}: ${n.target.join(" ")}`));
}

export { expect };
