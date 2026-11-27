/**
 * The API base URL rule, shared by the build (vite.config.ts, for the CSP) and the app.
 * Pure and import-free so both can use it.
 */

export class InvalidApiBaseUrl extends Error {
  override name = "InvalidApiBaseUrl";
}

const LOOPBACK = new Set(["localhost", "127.0.0.1", "[::1]"]);

/**
 * `""` (call the page's own origin) or an absolute origin, returned without a trailing slash.
 *
 * Only an origin is accepted (the API's paths already start with `/api`): no path, query,
 * fragment or credentials. Plain `http:` is allowed for a loopback host only.
 */
export function parseApiBaseUrl(raw: string | undefined): string {
  const value = (raw ?? "").trim();
  if (value === "") return "";
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw new InvalidApiBaseUrl("VITE_API_BASE_URL is not a URL.");
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") {
    throw new InvalidApiBaseUrl("VITE_API_BASE_URL must use https (or http for localhost).");
  }
  if (url.protocol === "http:" && !LOOPBACK.has(url.hostname)) {
    throw new InvalidApiBaseUrl("VITE_API_BASE_URL may use plain http only for localhost.");
  }
  if (url.username !== "" || url.password !== "") {
    throw new InvalidApiBaseUrl("VITE_API_BASE_URL must not contain credentials.");
  }
  if (url.pathname !== "/" || url.search !== "" || url.hash !== "") {
    throw new InvalidApiBaseUrl("VITE_API_BASE_URL must be an origin only, with no path.");
  }
  return url.origin;
}
