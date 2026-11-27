/**
 * The Content Security Policy of the built app, injected as a <meta> tag by vite.config.ts.
 *
 * Scripts, styles and fonts come only from the app's own origin (fonts are self-hosted and
 * nothing is inlined), the page talks only to itself and the API origin, and nothing may be
 * framed, posted or used as a base URL. `frame-ancestors` cannot be set from a <meta> tag:
 * the host must send it as a header (Phase 10).
 */
export function buildCsp(apiOrigin: string): string {
  const connect = ["'self'", ...(apiOrigin === "" ? [] : [apiOrigin])].join(" ");
  return [
    "default-src 'none'",
    "script-src 'self'",
    "style-src 'self'",
    "img-src 'self'",
    "font-src 'self'",
    `connect-src ${connect}`,
    "manifest-src 'self'",
    "base-uri 'none'",
    "form-action 'none'",
    "object-src 'none'",
  ].join("; ");
}

export const CSP_PLACEHOLDER = "<!--novara:csp-->";

/** Replaces the placeholder in index.html (build) or removes it (dev server: HMR needs inline). */
export function applyCsp(html: string, csp: string | null): string {
  if (!html.includes(CSP_PLACEHOLDER)) {
    throw new Error(`index.html has no ${CSP_PLACEHOLDER} placeholder`);
  }
  const tag = csp === null ? "" : `<meta http-equiv="Content-Security-Policy" content="${csp}" />`;
  return html.replace(CSP_PLACEHOLDER, tag);
}
