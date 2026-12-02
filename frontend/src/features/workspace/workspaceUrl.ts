/**
 * The workspace URL is the whole view state: `/l/:slug/:lens?` plus the search parameters
 * `v`, `paper`, `concept`, `theme` and `year`. Everything here is pure. A parameter that does
 * not validate is dropped (never echoed anywhere), so a hostile or stale link degrades to the
 * default view instead of reaching the page.
 */

export const LENSES = [
  "overview",
  "map",
  "themes",
  "timeline",
  "matrix",
  "papers",
  "problems",
  "coverage",
] as const;

export type Lens = (typeof LENSES)[number];
export const DEFAULT_LENS: Lens = "overview";

/**
 * Lens segment of the path. An unknown segment is `null`: the workspace shows its not-found
 * page rather than silently showing another view for a mistyped address.
 */
export function parseLens(segment: string | undefined): Lens | null {
  if (segment === undefined) return DEFAULT_LENS;
  return (LENSES as readonly string[]).includes(segment) ? (segment as Lens) : null;
}

/**
 * Slugs are lowercase tokens joined by hyphens (`app/core/topic.py` `slugify`). The backend sets
 * no length limit (topics run to 1000 characters), so the cap here only bounds absurd input; it
 * is 1000, which no stored slug can exceed.
 */
const SLUG = /^[\p{Ll}\p{N}]+(?:-[\p{Ll}\p{N}]+)*$/u;
export function isValidSlug(slug: string | undefined): slug is string {
  return slug !== undefined && slug.length <= 1000 && SLUG.test(slug);
}

/** The API's paper-id rule (`app/api/routers/papers.py` ARXIV_ID, at most 40 characters). */
const ARXIV_ID = /^(?:\d{4}\.\d{4,5}|[a-z][a-z-]*(?:\.[A-Z]{2})?\/\d{7})$/;
export function isArxivId(value: string): boolean {
  return value.length <= 40 && ARXIV_ID.test(value);
}

const POSITIVE_INT = /^[1-9]\d{0,8}$/;
const YEAR = /^[12]\d{3}$/;

/** What the URL holds besides the lens. `null` means the parameter is absent. */
export interface WorkspaceParams {
  /** Landscape version. */
  version: number | null;
  /** arXiv id of the selected paper. */
  paper: string | null;
  /** Database id of the selected concept (`ThemeDTO.concept_ids`). */
  concept: number | null;
  /** The selected theme's `rank`: the stable identity (the database `id` is volatile). */
  theme: number | null;
  /** A four-digit publication year filter. */
  year: number | null;
}

export const EMPTY_PARAMS: WorkspaceParams = {
  version: null,
  paper: null,
  concept: null,
  theme: null,
  year: null,
};

function positive(value: string | null): number | null {
  return value !== null && POSITIVE_INT.test(value) ? Number(value) : null;
}

export function parseParams(search: URLSearchParams | string): WorkspaceParams {
  const q = typeof search === "string" ? new URLSearchParams(search) : search;
  const paper = q.get("paper");
  const year = q.get("year");
  // One selection only (paper, then concept, then theme), so two URLs never show the same view.
  const selection = withSelection(
    EMPTY_PARAMS,
    selectionOf({
      ...EMPTY_PARAMS,
      paper: paper !== null && isArxivId(paper) ? paper : null,
      concept: positive(q.get("concept")),
      theme: positive(q.get("theme")),
    }),
  );
  return {
    ...selection,
    version: positive(q.get("v")),
    year: year !== null && YEAR.test(year) ? Number(year) : null,
  };
}

/** Canonical order, so equal states always produce equal URLs. */
export function buildSearch(params: WorkspaceParams): string {
  const q = new URLSearchParams();
  if (params.version !== null) q.set("v", String(params.version));
  if (params.paper !== null) q.set("paper", params.paper);
  if (params.concept !== null) q.set("concept", String(params.concept));
  if (params.theme !== null) q.set("theme", String(params.theme));
  if (params.year !== null) q.set("year", String(params.year));
  const text = q.toString();
  return text === "" ? "" : `?${text}`;
}

/** `/l/<slug>[/<lens>][?…]`; the default lens is left out so the shortest address wins. */
export function workspaceHref(slug: string, lens: Lens, params: WorkspaceParams): string {
  const path = `/l/${encodeURIComponent(slug)}${lens === DEFAULT_LENS ? "" : `/${lens}`}`;
  return `${path}${buildSearch(params)}`;
}

export type Selection =
  | { kind: "paper"; arxivId: string }
  | { kind: "concept"; id: number }
  | { kind: "theme"; rank: number };

/** The Inspector's subject: paper, else concept, else theme (parsing keeps only one). */
export function selectionOf(params: WorkspaceParams): Selection | null {
  if (params.paper !== null) return { kind: "paper", arxivId: params.paper };
  if (params.concept !== null) return { kind: "concept", id: params.concept };
  if (params.theme !== null) return { kind: "theme", rank: params.theme };
  return null;
}

/** Params with exactly this selection set (the other two cleared). */
export function withSelection(
  params: WorkspaceParams,
  selection: Selection | null,
): WorkspaceParams {
  const base = { ...params, paper: null, concept: null, theme: null };
  if (selection === null) return base;
  switch (selection.kind) {
    case "paper":
      return { ...base, paper: selection.arxivId };
    case "concept":
      return { ...base, concept: selection.id };
    case "theme":
      return { ...base, theme: selection.rank };
  }
}
