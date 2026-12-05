/**
 * The landscapes this browser opened most recently, newest first (the Atlas's "Your work" and
 * its featured plate). Local only: nothing is sent anywhere. R5.9's Library takes this over in
 * its schema-versioned store.
 *
 * The record holds slugs and times only. A read keeps an entry only if its slug is well formed
 * and its time is a plain number, so a hand-edited or foreign value is dropped, never shown.
 */
import { BROWSER, type Store } from "./storage";

const KEY = "novara:recent:v1";
export const RECENT_MAX = 6;
/** The workspace's slug rule (workspaceUrl.isValidSlug), restated to keep lib/ free of features. */
const SLUG = /^[\p{Ll}\p{N}]+(?:-[\p{Ll}\p{N}]+)*$/u;

export interface RecentEntry {
  slug: string;
  /** `Date.now()` when it was opened. */
  at: number;
}

export function parseRecent(raw: string | null): RecentEntry[] {
  if (raw === null) return [];
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    return [];
  }
  const list = (value as { opened?: unknown } | null)?.opened;
  if (!Array.isArray(list)) return [];
  const seen = new Set<string>();
  const out: RecentEntry[] = [];
  for (const item of list as unknown[]) {
    const { slug, at } = (item ?? {}) as { slug?: unknown; at?: unknown };
    if (typeof slug !== "string" || slug.length > 1000 || !SLUG.test(slug)) continue;
    if (typeof at !== "number" || !Number.isFinite(at) || at < 0) continue;
    if (seen.has(slug)) continue;
    seen.add(slug);
    out.push({ slug, at });
    if (out.length === RECENT_MAX) break;
  }
  return out;
}

export function readRecent(store: Store = BROWSER): RecentEntry[] {
  return parseRecent(store.read(KEY));
}

/** Puts `slug` first; returns the new list. A malformed slug is ignored. */
export function rememberOpened(
  slug: string,
  store: Store = BROWSER,
  now: number = Date.now(),
): RecentEntry[] {
  const current = readRecent(store);
  if (!SLUG.test(slug) || slug.length > 1000) return current;
  if (current[0]?.slug === slug) return current;
  const next = [{ slug, at: now }, ...current.filter((e) => e.slug !== slug)].slice(0, RECENT_MAX);
  store.write(KEY, JSON.stringify({ opened: next }));
  return next;
}
