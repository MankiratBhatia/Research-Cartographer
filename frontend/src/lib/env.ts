/**
 * The only module that reads build-time variables (ESLint enforces it).
 *
 * Exactly one variable reaches the browser: VITE_API_BASE_URL. Everything in a VITE_
 * variable is public once built, so it must never hold a secret.
 */
import { parseApiBaseUrl } from "./apiBase";

/** `""` means the page's own origin (the dev server proxies `/api`). */
export const apiBaseUrl: string = parseApiBaseUrl(import.meta.env.VITE_API_BASE_URL);
