import { describe, expect, it } from "vitest";
import type { Landscape, TopicSummary } from "../api/types";
import { parseRecent, readRecent, rememberOpened, RECENT_MAX } from "../lib/recent";
import type { Store } from "../lib/storage";
import { landscapeRecording, recorded } from "../test/fixtures";
import {
  builtByRule,
  coverageStatement,
  featuredTopic,
  generatedOn,
  parseProblemFilter,
  parseSort,
  problemsAcross,
  sortTopics,
  usableCount,
  yearSpan,
} from "./atlasModel";
import { buildLandscapeModel, type LandscapeModel } from "./landscapeModel";

const topics = recorded.topics.body as TopicSummary[];
const doc = (slug: string) => landscapeRecording("landscape", slug).body as Landscape;
const models = new Map<string, LandscapeModel>(
  topics.map((t) => [t.slug, buildLandscapeModel(doc(t.slug))]),
);
const slugs = (list: TopicSummary[]) => list.map((t) => t.slug);

describe("atlasModel", () => {
  it("parses ?sort= to a known order, else the default", () => {
    expect(parseSort("size")).toBe("size");
    expect(parseSort("oldest")).toBe("oldest");
    expect(parseSort(null)).toBe("recent");
    expect(parseSort("SIZE")).toBe("recent");
    expect(parseSort("<x>")).toBe("recent");
  });

  it("sorts without depending on the API's order", () => {
    const reversed = [...topics].reverse();
    for (const sort of ["recent", "size", "oldest", "name"] as const) {
      expect(slugs(sortTopics(reversed, sort, models))).toEqual(
        slugs(sortTopics(topics, sort, models)),
      );
    }
    expect(slugs(sortTopics(topics, "oldest", models))).toEqual([
      "transformers",
      "hyperspectral-image-fusion",
      "rag",
      "text-to-motion-diffusion-model",
    ]);
  });

  it("puts a landscape whose document is not loaded last when sorting by age", () => {
    const partial = new Map(models);
    partial.delete("transformers");
    expect(slugs(sortTopics(topics, "oldest", partial)).at(-1)).toBe("transformers");
  });

  it("features the most recent stored landscape, else the largest and newest", () => {
    expect(featuredTopic(topics, [])).toMatchObject({ topic: { slug: "rag" }, reason: "largest" });
    expect(
      featuredTopic(topics, [{ slug: "gone" }, { slug: "text-to-motion-diffusion-model" }]),
    ).toMatchObject({ topic: { slug: "text-to-motion-diffusion-model" }, reason: "recent" });
    expect(featuredTopic([], [{ slug: "rag" }])).toBeNull();
  });

  it("derives spans, usable counts and the coverage statement from the document only", () => {
    const rag = models.get("rag");
    expect(rag && yearSpan(rag)).toEqual([2022, 2026]);
    expect(usableCount(doc("rag"))).toBe(39);
    expect(coverageStatement(doc("rag"))).toMatch(/^Searched arXiv/);
    expect(coverageStatement({ ...doc("rag"), coverage: { statement: 7 } })).toBeNull();
    expect(coverageStatement({ ...doc("rag"), coverage: undefined })).toBeNull();
  });

  it("says text is rule-built only when no theme name or overview came from a model", () => {
    const rag = doc("rag");
    expect(builtByRule(rag)).toBe(true);
    expect(builtByRule({ ...rag, overview_source: "llm" })).toBe(false);
    const [first, ...rest] = rag.themes;
    expect(
      builtByRule({ ...rag, themes: [{ ...first!, label_source: "llm_retry" }, ...rest] }),
    ).toBe(false);
  });

  it("collects open problems in landscape order and rank order, quoting the representative", () => {
    const all = problemsAcross(topics, models);
    expect(all).toHaveLength(16);
    expect(all.filter((p) => p.slug === "rag").map((p) => p.rank)).toEqual([1, 2, 3, 4, 5]);
    const first = doc("rag").open_problems.find((p) => p.rank === 1);
    expect(all[0]).toMatchObject({
      slug: "rag",
      quote: first?.representative.quote,
      paperId: first?.representative.paper_id,
    });
    expect(problemsAcross(topics, new Map())).toEqual([]);
  });

  it("accepts only a stored slug as the problems filter", () => {
    expect(parseProblemFilter("rag", topics)).toBe("rag");
    expect(parseProblemFilter("Rag", topics)).toBeNull();
    expect(parseProblemFilter(null, topics)).toBeNull();
  });

  it("formats a generation date in UTC, or nothing for a bad value", () => {
    expect(generatedOn("2026-11-23T23:59:00Z")).toBe("23 Nov 2026");
    expect(generatedOn("not a date")).toBeNull();
  });
});

function memoryStore(initial: Record<string, string> = {}, available = true): Store {
  const data = new Map(Object.entries(initial));
  return {
    read: (key) => data.get(key) ?? null,
    write: (key, value) => {
      data.set(key, value);
      return available;
    },
    available: () => available,
  };
}

describe("recently opened (local)", () => {
  it("drops malformed records and entries, keeping at most six unique slugs", () => {
    expect(parseRecent(null)).toEqual([]);
    expect(parseRecent("{")).toEqual([]);
    expect(parseRecent(JSON.stringify({ opened: "rag" }))).toEqual([]);
    const many = Array.from({ length: 9 }, (_, i) => ({ slug: `t${String(i)}`, at: i }));
    const raw = JSON.stringify({
      opened: [
        { slug: "Rag", at: 1 },
        { slug: "rag", at: "1" },
        { slug: "rag", at: 2 },
        { slug: "rag", at: 3 },
        null,
        ...many,
      ],
    });
    const parsed = parseRecent(raw);
    expect(parsed).toHaveLength(RECENT_MAX);
    expect(parsed[0]).toEqual({ slug: "rag", at: 2 });
    expect(new Set(parsed.map((e) => e.slug)).size).toBe(parsed.length);
  });

  it("puts the opened landscape first and ignores a malformed slug", () => {
    const store = memoryStore();
    rememberOpened("rag", store, 1);
    rememberOpened("transformers", store, 2);
    rememberOpened("rag", store, 3);
    expect(readRecent(store).map((e) => e.slug)).toEqual(["rag", "transformers"]);
    rememberOpened("../etc", store, 4);
    expect(readRecent(store).map((e) => e.slug)).toEqual(["rag", "transformers"]);
  });
});
