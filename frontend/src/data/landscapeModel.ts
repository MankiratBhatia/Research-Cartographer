/**
 * The landscape document, indexed for the screens: papers by id, themes by id and rank, each
 * theme's papers in theme order, and the years. Pure and derived only from `LandscapeDTO`; it
 * adds no fact the document does not state.
 */
import type { Landscape, LandscapePaper, Theme } from "../api/types";

/** Theme colours: the eight `--t1`…`--t8` tokens, by theme rank, cycling after eight. */
export const THEME_TOKENS = ["t1", "t2", "t3", "t4", "t5", "t6", "t7", "t8"] as const;
export type ThemeToken = (typeof THEME_TOKENS)[number];

export function themeToken(rank: number): ThemeToken {
  return THEME_TOKENS[(((rank - 1) % 8) + 8) % 8] ?? "t1";
}

export interface YearCount {
  year: number;
  count: number;
}

export interface LandscapeModel {
  doc: Landscape;
  /** Themes in rank order. */
  themes: Theme[];
  themeById: Map<number, Theme>;
  themeByRank: Map<number, Theme>;
  paperById: Map<string, LandscapePaper>;
  /** Each theme's papers (by theme id) in `theme_rank` order. */
  papersByTheme: Map<number, LandscapePaper[]>;
  /** Papers per publication year, ascending; undated papers are counted apart. */
  years: YearCount[];
  undated: number;
  /** What the rail shows for each theme (see `shortThemeTitles`), by theme id. */
  shortTitle: Map<number, string>;
}

/**
 * Fallback theme titles all start with the topic's own words ("retrieval-augmented generation
 * & GraphRAG", "retrieval-augmented generation & BM25"…), so in a narrow rail they look alike.
 * When every theme is a fallback and every title shares a leading "<words> & ", the rail shows
 * what follows it; the full title stays in the theme's own view and tooltip. A model-written
 * title is never shortened.
 */
export function shortThemeTitles(themes: readonly Theme[]): Map<number, string> {
  const full = new Map(themes.map((t) => [t.id, t.title]));
  if (themes.length < 2 || themes.some((t) => t.label_source !== "fallback")) return full;
  const prefixes = themes.map((t) => {
    const at = t.title.indexOf(" & ");
    return at > 0 ? t.title.slice(0, at + 3) : null;
  });
  const first = prefixes[0];
  if (first == null || prefixes.some((p) => p !== first)) return full;
  return new Map(
    themes.map((t) => {
      const rest = t.title.slice(first.length).trim();
      return [t.id, rest === "" ? t.title : rest];
    }),
  );
}

export function buildLandscapeModel(doc: Landscape): LandscapeModel {
  const themes = [...doc.themes].sort((a, b) => a.rank - b.rank);
  const papersByTheme = new Map<number, LandscapePaper[]>(themes.map((t) => [t.id, []]));
  for (const paper of doc.papers) papersByTheme.get(paper.theme_id)?.push(paper);
  for (const list of papersByTheme.values()) list.sort((a, b) => a.theme_rank - b.theme_rank);

  const counts = new Map<number, number>();
  let undated = 0;
  for (const paper of doc.papers) {
    if (paper.year === null) undated += 1;
    else counts.set(paper.year, (counts.get(paper.year) ?? 0) + 1);
  }

  return {
    doc,
    themes,
    themeById: new Map(themes.map((t) => [t.id, t])),
    themeByRank: new Map(themes.map((t) => [t.rank, t])),
    paperById: new Map(doc.papers.map((p) => [p.paper_id, p])),
    papersByTheme,
    years: [...counts].map(([year, count]) => ({ year, count })).sort((a, b) => a.year - b.year),
    undated,
    shortTitle: shortThemeTitles(themes),
  };
}
