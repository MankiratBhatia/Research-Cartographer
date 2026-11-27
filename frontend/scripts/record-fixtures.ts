/**
 * Records API responses from a locally running backend into fixtures/api/ for tests.
 *
 *   node scripts/record-fixtures.ts [--base http://127.0.0.1:8000]
 *
 * GET requests only, to a loopback address only, so a recording can never create a job or
 * spend anything. The fixtures are real responses: tests replay them (MSW in Vitest,
 * page.route in Playwright) instead of hand-writing API bodies.
 */
import { mkdir, writeFile } from "node:fs/promises";

export interface RecordedResponse {
  name: string;
  recorded_at: string;
  request: { method: "GET"; path: string };
  status: number;
  content_type: string;
  headers: Record<string, string>;
  body: unknown;
}

/** name → path. Each one is a plain GET; expected statuses are noted for the reader. */
export const RECORDINGS: Record<string, string> = {
  health: "/api/health", // 200, Development Mode: generation unavailable
  topics: "/api/topics", // 200, the stored landscapes
  "landscape-not-found": "/api/landscapes/no-such-topic-recorded", // 404 LANDSCAPE_NOT_FOUND
  "invalid-version": "/api/landscapes/rag?version=0", // 422 INVALID_REQUEST
  "paper-invalid-id": "/api/papers/not-an-arxiv-id", // 404 or 422, whatever the API says
};

const KEPT_HEADERS = ["retry-after"];
const LOOPBACK = new Set(["127.0.0.1", "localhost", "[::1]"]);

export function assertLoopback(base: string): URL {
  const url = new URL(base);
  if (!LOOPBACK.has(url.hostname)) {
    throw new Error(`refusing to record from ${url.origin}: only a local API may be recorded`);
  }
  return url;
}

async function record(base: URL, name: string, path: string): Promise<RecordedResponse> {
  const response = await fetch(new URL(path, base), {
    method: "GET",
    // A redirect could lead off the loopback host; refuse instead of following it.
    redirect: "error",
    headers: { Accept: "application/json, application/problem+json" },
  });
  const headers: Record<string, string> = {};
  for (const key of KEPT_HEADERS) {
    const value = response.headers.get(key);
    if (value !== null) headers[key] = value;
  }
  return {
    name,
    recorded_at: new Date().toISOString(),
    request: { method: "GET", path },
    status: response.status,
    content_type: (response.headers.get("content-type") ?? "").split(";")[0] ?? "",
    headers,
    body: (await response.json()) as unknown,
  };
}

async function main(): Promise<void> {
  const flag = process.argv.indexOf("--base");
  const base = assertLoopback(flag >= 0 ? (process.argv[flag + 1] ?? "") : "http://127.0.0.1:8000");
  const outDir = new URL("../fixtures/api/", import.meta.url);
  await mkdir(outDir, { recursive: true });
  for (const [name, path] of Object.entries(RECORDINGS)) {
    const recorded = await record(base, name, path);
    await writeFile(new URL(`${name}.json`, outDir), JSON.stringify(recorded, null, 2) + "\n");
    console.log(`${String(recorded.status)}  ${path}  →  fixtures/api/${name}.json`);
  }
}

if (import.meta.url === `file://${process.argv[1] ?? ""}`) {
  await main();
}
