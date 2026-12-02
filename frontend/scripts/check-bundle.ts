/**
 * Builds the app into dist/ and fails if the output could leak a secret or weaken the CSP.
 *
 *   node scripts/check-bundle.ts
 *
 * The build runs with planted canary values (a fake provider key, a non-VITE secret and an
 * unused VITE_ variable) that must not appear anywhere in dist/. dist/ is also scanned for
 * well-known key formats, for backend setting names, and for the values of any secret-looking
 * variable in this shell or in the repository's .env (only names are ever printed). index.html
 * must carry the strict CSP and no inline script, and no source map or mock worker may ship.
 */
import { randomUUID } from "node:crypto";
import { readdir, readFile } from "node:fs/promises";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { parseApiBaseUrl } from "../src/lib/apiBase.ts";
import { buildCsp } from "./csp.ts";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
const DIST = join(ROOT, "dist");
/** Dotenv files the backend reads (repository root first, then backend/). */
const DOTENV_FILES = [join(ROOT, "..", ".env"), join(ROOT, "..", "backend", ".env")];

export const SECRET_PATTERNS: [string, RegExp][] = [
  ["Anthropic key", /sk-ant-[A-Za-z0-9_-]{6,}/],
  ["private key", /-----BEGIN [A-Z ]*PRIVATE KEY-----/],
  ["AWS access key", /\bAKIA[0-9A-Z]{16}\b/],
  ["GitHub token", /\bgh[pousr]_[A-Za-z0-9]{30,}\b/],
  ["Google API key", /\bAIza[0-9A-Za-z_-]{35}\b/],
  [
    "backend setting name",
    /\b(ANTHROPIC_API_KEY|GEMINI_API_KEY|DATABASE_URL|USD_TO_INR|LLM_FIXTURES_DIR)\b/,
  ],
];

const SECRET_NAME = /(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL)/i;

/** Values of secret-looking variables, keyed by name; short values are too noisy to scan. */
export function secretValues(env: Record<string, string | undefined>): Map<string, string> {
  const found = new Map<string, string>();
  for (const [name, value] of Object.entries(env)) {
    if (value !== undefined && value.trim().length >= 12 && SECRET_NAME.test(name)) {
      found.set(name, value.trim());
    }
  }
  return found;
}

export function parseDotEnv(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const line of text.split(/\r?\n/)) {
    const m = /^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/.exec(line);
    if (m?.[1] === undefined) continue;
    const raw = (m[2] ?? "").trim();
    const quoted = /^(['"])(.*)\1$/.exec(raw);
    // Unquoted values end at an inline comment (" #"), as in python-dotenv.
    out[m[1]] = quoted ? (quoted[2] ?? "") : raw.replace(/\s+#.*$/, "");
  }
  return out;
}

/** Problems in one output file; `values` maps a label to a string that must not appear. */
export function scanText(file: string, text: string, values: Map<string, string>): string[] {
  const problems: string[] = [];
  for (const [label, pattern] of SECRET_PATTERNS) {
    if (pattern.test(text)) problems.push(`${file}: contains a ${label}`);
  }
  for (const [label, value] of values) {
    if (text.includes(value)) problems.push(`${file}: contains the value of ${label}`);
  }
  return problems;
}

/** Problems in the built index.html; its CSP must be exactly `expectedCsp`. */
export function checkIndexHtml(html: string, expectedCsp: string): string[] {
  const problems: string[] = [];
  const csp = /<meta http-equiv="Content-Security-Policy" content="([^"]+)"/.exec(html)?.[1];
  if (csp === undefined) {
    problems.push("index.html: no Content-Security-Policy meta tag");
  } else if (csp !== expectedCsp) {
    problems.push("index.html: CSP differs from scripts/csp.ts buildCsp()");
  }
  if (/unsafe-inline|unsafe-eval/.test(csp ?? "")) problems.push("index.html: CSP allows unsafe-*");
  for (const tag of html.match(/<script\b[^>]*>/g) ?? []) {
    if (!/\bsrc=/.test(tag)) problems.push("index.html: inline <script>");
  }
  if (/\son[a-z]+=/i.test(html)) problems.push("index.html: inline event handler");
  return problems;
}

/**
 * The no-flash theme bootstrap (public/theme-init.js) must ship, and be the first script of the
 * page and blocking (no `defer`, `async` or `type="module"`), or the first paint comes before
 * `data-theme` is set. It is external, so the CSP stays free of inline script.
 */
export function checkThemeBootstrap(html: string, shipped: boolean): string[] {
  const problems: string[] = [];
  if (!shipped) problems.push("theme-init.js: not in the build output");
  const first = (html.match(/<script\b[^>]*>/g) ?? [])[0];
  if (first === undefined || !/\bsrc="\/theme-init\.js"/.test(first)) {
    problems.push("index.html: theme-init.js is not the first script");
  } else if (/\b(defer|async)\b|type="module"/.test(first)) {
    problems.push("index.html: theme-init.js must be a blocking script");
  }
  return problems;
}

async function files(dir: string): Promise<string[]> {
  const entries = await readdir(dir, { withFileTypes: true, recursive: true });
  return entries.filter((e) => e.isFile()).map((e) => join(e.parentPath, e.name));
}

const TEXT = /\.(html|js|mjs|css|json|svg|txt|webmanifest)$/;

async function main(): Promise<void> {
  const canaries = new Map<string, string>([
    ["canary ANTHROPIC_API_KEY", `sk-ant-canary-${randomUUID()}`],
    ["canary NOVARA_CANARY_SECRET", `novara-canary-${randomUUID()}`],
    ["canary VITE_NOVARA_CANARY", `novara-vite-canary-${randomUUID()}`],
  ]);
  const values = new Map([...secretValues(process.env)].map(([k, v]) => [`$${k}`, v]));
  for (const file of DOTENV_FILES) {
    let text: string;
    try {
      text = await readFile(file, "utf8");
    } catch {
      continue; // No such .env: nothing to compare against.
    }
    for (const [k, v] of secretValues(parseDotEnv(text))) {
      values.set(`${relative(join(ROOT, ".."), file)} ${k}`, v);
    }
  }

  process.env.ANTHROPIC_API_KEY = canaries.get("canary ANTHROPIC_API_KEY");
  process.env.NOVARA_CANARY_SECRET = canaries.get("canary NOVARA_CANARY_SECRET");
  process.env.VITE_NOVARA_CANARY = canaries.get("canary VITE_NOVARA_CANARY");

  const { build, loadEnv } = await import("vite");
  const apiOrigin = parseApiBaseUrl(loadEnv("production", ROOT, "VITE_").VITE_API_BASE_URL);
  const expectedCsp = buildCsp(apiOrigin);
  await build({ root: ROOT, configFile: join(ROOT, "vite.config.ts"), logLevel: "warn" });

  const problems: string[] = [];
  const all = await files(DIST);
  for (const path of all) {
    const file = relative(DIST, path);
    if (file.endsWith(".map")) problems.push(`${file}: source map shipped`);
    if (/mockServiceWorker/i.test(file)) problems.push(`${file}: mock worker shipped`);
    if (!TEXT.test(file)) continue;
    const text = await readFile(path, "utf8");
    problems.push(...scanText(file, text, new Map([...canaries, ...values])));
    if (file === "index.html") {
      problems.push(...checkIndexHtml(text, expectedCsp));
      problems.push(
        ...checkThemeBootstrap(
          text,
          all.some((f) => relative(DIST, f) === "theme-init.js"),
        ),
      );
    }
  }

  if (problems.length > 0) {
    console.error(`Bundle check failed:\n  ${problems.join("\n  ")}`);
    process.exit(1);
  }
  console.log(
    `Bundle check passed: ${String(all.length)} files, no secret, strict CSP, no inline script.`,
  );
}

if (import.meta.url === `file://${process.argv[1] ?? ""}`) {
  await main();
}
