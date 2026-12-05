/**
 * What the Atlas derives from `/api/topics` and the stored landscape documents (R4 5.1). Pure:
 * no request, no store, no clock. It adds no fact the API does not state.
 */
import type { Landscape, TopicSummary } from "../api/types";
import type { LandscapeModel } from "./landscapeModel";

export const ATLAS_SORTS = ["recent", "size", "oldest", "name"] as const;
export type AtlasSort = (typeof ATLAS_SORTS)[number];
export const DEFAULT_SORT: AtlasSort = "recent";

export const SORT_LABELS: Record<AtlasSort, string> = {
  recent: "Recent",
  size: "Size",
  oldest: "Oldest first",
  name: "Name",
};

/** `?sort=`; anything else is the default (never echoed). */
export function parseSort(value: string | null): AtlasSort {
  return (ATLAS_SORTS as readonly (string | null)[]).includes(value)
    ? (value as AtlasSort)
    : DEFAULT_SORT;
}

function time(iso: string): number {
  const t = new Date(iso).getTime();
  return Number.isNaN(t) ? 0 : t;
}

/** First and last publication year of a landscape's papers, or null when none is dated. */
export function yearSpan(model: LandscapeModel): [number, number] | null {
  const first = model.years[0];
  const last = model.years[model.years.length - 1];
  return first === undefined || last === undefined ? null : [first.year, last.year];
}

/**
 * The stored landscapes in the chosen order. "Oldest first" needs each document's years; a
 * landscape whose document is not loaded (or has no dated paper) goes last, by name. Ties fall
 * back to the name, so the order never depends on the API's.
 */
export function sortTopics(
  topics: readonly TopicSummary[],
  sort: AtlasSort,
  models: ReadonlyMap<string, LandscapeModel>,
): TopicSummary[] {
  const byName = (a: TopicSummary, b: TopicSummary) =>
    a.topic.localeCompare(b.topic, "en") || a.slug.localeCompare(b.slug, "en");
  const list = [...topics];
  switch (sort) {
    case "recent":
      return list.sort((a, b) => time(b.generated_at) - time(a.generated_at) || byName(a, b));
    case "size":
      return list.sort((a, b) => b.paper_count - a.paper_count || byName(a, b));
    case "name":
      return list.sort(byName);
    case "oldest": {
      const start = (t: TopicSummary) => {
        const model = models.get(t.slug);
        const span = model === undefined ? null : yearSpan(model);
        return span === null ? Number.POSITIVE_INFINITY : span[0];
      };
      return list.sort((a, b) => {
        const sa = start(a);
        const sb = start(b);
        if (sa !== sb) return sa < sb ? -1 : 1;
        return byName(a, b);
      });
    }
  }
}

/**
 * The landscape the plate features: the most recently opened one that is still stored, else
 * the one with the most papers (then the newest, then by name). Null when nothing is stored.
 */
export function featuredTopic(
  topics: readonly TopicSummary[],
  recent: readonly { slug: string }[],
): { topic: TopicSummary; reason: "recent" | "largest" } | null {
  for (const entry of recent) {
    const hit = topics.find((t) => t.slug === entry.slug);
    if (hit !== undefined) return { topic: hit, reason: "recent" };
  }
  const largest = [...topics].sort(
    (a, b) =>
      b.paper_count - a.paper_count ||
      time(b.generated_at) - time(a.generated_at) ||
      a.topic.localeCompare(b.topic, "en"),
  )[0];
  return largest === undefined ? null : { topic: largest, reason: "largest" };
}

/** True when no theme name and no overview sentence on this landscape was written by a model. */
export function builtByRule(doc: Landscape): boolean {
  return (
    doc.overview_source === "template" && doc.themes.every((t) => t.label_source === "fallback")
  );
}

export interface ProblemAcross {
  slug: string;
  topic: string;
  rank: number;
  /** The representative member's words, exactly as the abstract has them. */
  quote: string;
  paperId: string;
  /** How many papers the landscape grouped under this problem. */
  frequency: number;
}

/**
 * Every landscape's open problems, in the given landscape order and each landscape's own rank
 * order. Only landscapes whose document is loaded contribute.
 */
export function problemsAcross(
  topics: readonly TopicSummary[],
  models: ReadonlyMap<string, LandscapeModel>,
): ProblemAcross[] {
  return topics.flatMap((t) => {
    const doc = models.get(t.slug)?.doc;
    if (doc === undefined) return [];
    return [...doc.open_problems]
      .sort((a, b) => a.rank - b.rank)
      .map((p) => ({
        slug: t.slug,
        topic: t.topic,
        rank: p.rank,
        quote: p.representative.quote,
        paperId: p.representative.paper_id,
        frequency: p.frequency,
      }));
  });
}

/** `?problems=<slug>`: a stored landscape's slug, else null (all). Never echoed otherwise. */
export function parseProblemFilter(
  value: string | null,
  topics: readonly TopicSummary[],
): string | null {
  return value !== null && topics.some((t) => t.slug === value) ? value : null;
}

/** Papers whose insight is usable (C3); from the papers themselves, not the coverage record. */
export function usableCount(doc: Landscape): number {
  return doc.papers.filter((p) => p.usable).length;
}

/**
 * The coverage statement, the API's own sentence about what the landscape is built from. The
 * contract types `coverage` loosely, so anything but a non-empty string is treated as absent.
 */
export function coverageStatement(doc: Landscape): string | null {
  const statement = doc.coverage?.statement;
  return typeof statement === "string" && statement.trim() !== "" ? statement : null;
}

const DATE = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeZone: "UTC" });

/** "23 Nov 2026" in UTC, or null for a value that is not a date. */
export function generatedOn(iso: string): string | null {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : DATE.format(date);
}
