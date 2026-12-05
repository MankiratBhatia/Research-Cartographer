import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import type { ReactNode } from "react";
import { describe, expect, it } from "vitest";
import { paperQuery } from "../api/queries";
import type { Course, Landscape, Lesson, Theme } from "../api/types";
import { landscapeRecording, paperRecording, reading } from "../test/fixtures";
import { replay, server } from "../test/server";
import {
  buildCourseModel,
  countContent,
  levelOf,
  nextLesson,
  prerequisites,
  progress,
} from "./courseModel";
import { buildLandscapeModel, shortThemeTitles, themeToken } from "./landscapeModel";
import { PAPER_DETAIL_CONCURRENCY } from "./limit";
import { usePaperDetails } from "./paperDetails";

const SLUGS = [...reading.landscapes.keys()]
  .filter((name) => name.startsWith("landscape-"))
  .map((name) => name.slice("landscape-".length));

const landscape = (slug: string) => landscapeRecording("landscape", slug).body as Landscape;
const course = (slug: string) => landscapeRecording("course", slug).body as Course;

describe("landscape model (recorded landscapes)", () => {
  it("has the four stored landscapes to test against", () => {
    expect(SLUGS.sort()).toEqual([
      "hyperspectral-image-fusion",
      "rag",
      "text-to-motion-diffusion-model",
      "transformers",
    ]);
  });

  it.each(SLUGS)("%s: indexes every paper once, in its theme, in theme order", (slug) => {
    const doc = landscape(slug);
    const model = buildLandscapeModel(doc);
    expect(model.paperById.size).toBe(doc.papers.length);
    const listed = [...model.papersByTheme.values()].flat();
    expect(listed).toHaveLength(doc.papers.length);
    for (const [themeId, papers] of model.papersByTheme) {
      expect(papers.every((p) => p.theme_id === themeId)).toBe(true);
      const ranks = papers.map((p) => p.theme_rank);
      expect(ranks).toEqual([...ranks].sort((a, b) => a - b));
    }
    expect(model.themes.map((t) => t.rank)).toEqual(
      [...doc.themes].map((t) => t.rank).sort((a, b) => a - b),
    );
    const dated = model.years.reduce((n, y) => n + y.count, 0);
    expect(dated + model.undated).toBe(doc.papers.length);
  });

  it("shortens shared fallback prefixes in the rail, and only those", () => {
    const rag = buildLandscapeModel(landscape("rag"));
    const first = rag.themes[0];
    expect(first?.title).toMatch(/^retrieval-augmented generation & /);
    expect(rag.shortTitle.get(first?.id ?? -1)).toBe(
      first?.title.slice("retrieval-augmented generation & ".length),
    );
    const theme = (id: number, title: string, source: Theme["label_source"]): Theme => ({
      ...(first as Theme),
      id,
      title,
      label_source: source,
    });
    const mixed = shortThemeTitles([theme(1, "a & b", "fallback"), theme(2, "a & c", "llm")]);
    expect([...mixed.values()]).toEqual(["a & b", "a & c"]);
    const different = shortThemeTitles([
      theme(1, "a & b", "fallback"),
      theme(2, "x & c", "fallback"),
    ]);
    expect([...different.values()]).toEqual(["a & b", "x & c"]);
  });

  it("cycles the eight theme colours by rank", () => {
    expect([1, 2, 8, 9, 16].map(themeToken)).toEqual(["t1", "t2", "t8", "t1", "t8"]);
  });
});

describe("course model (recorded courses)", () => {
  it.each(SLUGS)("%s: lessons keep the primer order and their needs point backwards", (slug) => {
    const model = buildCourseModel(course(slug));
    expect(model.lessons.map((l) => l.id)).toEqual(course(slug).lessons.map((l) => l.id));
    for (const lesson of model.lessons) {
      for (const need of prerequisites(model, lesson)) {
        expect(model.number.get(need.id) ?? 0).toBeLessThan(model.number.get(lesson.id) ?? 0);
      }
    }
  });

  it.each(SLUGS)("%s: counts match the course's own coverage", (slug) => {
    const c = course(slug);
    const counts = countContent(c.lessons);
    expect(counts.gap).toBe(c.coverage.gaps.length);
    expect(counts.research).toBe(
      c.lessons.flatMap((l) => l.levels).reduce((n, l) => n + l.evidence.length, 0),
    );
  });

  it("rag: walks the path in order of prerequisites", () => {
    const model = buildCourseModel(course("rag"));
    expect(nextLesson(model, new Set())?.id).toBe("before");
    expect(nextLesson(model, new Set(["before"]))?.id).toBe("what");
    // "retrieval" needs both vector search and chunking.
    const done = new Set(["before", "what", "why", "embeddings", "vectorsearch"]);
    expect(nextLesson(model, done)?.id).toBe("chunking");
    expect(progress(model, new Set([...done, "gone-from-this-course"]))).toEqual({
      done: 5,
      total: model.lessons.length,
    });
    expect(nextLesson(model, new Set(model.lessons.map((l) => l.id)))).toBeNull();
  });

  it("rag: the technical level of 'why' is a gap, shown as such", () => {
    const model = buildCourseModel(course("rag"));
    const why = model.lessonById.get("why") as Lesson;
    const technical = levelOf(why, "technical");
    expect(technical?.fellBack).toBe(false);
    expect(technical?.content.gap).toBe(true);
    expect(technical?.content.evidence).toEqual([]);
  });

  it("falls back to the nearest easier level when one is missing", () => {
    const why = buildCourseModel(course("rag")).lessonById.get("why") as Lesson;
    const partial: Lesson = { ...why, levels: why.levels.filter((l) => l.level !== "technical") };
    expect(levelOf(partial, "technical")).toEqual({ content: partial.levels[1], fellBack: true });
    expect(levelOf({ ...why, levels: [] }, "beginner")).toBeNull();
  });
});

describe("usePaperDetails", () => {
  function wrapper({ children }: { children: ReactNode }) {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
  }

  it(`loads a landscape's details with at most ${String(PAPER_DETAIL_CONCURRENCY)} in flight`, async () => {
    const ids = landscape("rag").papers.map((p) => p.paper_id);
    let inFlight = 0;
    let peak = 0;
    server.use(
      http.get("*/api/papers/:id", async ({ params }) => {
        inFlight += 1;
        peak = Math.max(peak, inFlight);
        await new Promise((r) => setTimeout(r, 5));
        inFlight -= 1;
        return replay(paperRecording(String(params.id)));
      }),
    );
    const { result } = renderHook(() => usePaperDetails(ids), { wrapper });
    // 40 requests, 6 at a time: allow for a loaded machine running the whole suite.
    await waitFor(
      () => {
        expect(result.current.loaded).toBe(ids.length);
      },
      { timeout: 5000 },
    );
    expect(result.current.failed).toBe(0);
    expect(result.current.pending).toBe(false);
    expect(peak).toBeGreaterThan(1);
    expect(peak).toBeLessThanOrEqual(PAPER_DETAIL_CONCURRENCY);
    const first = ids[0] ?? "";
    expect(result.current.byId.get(first)?.paper.id).toBe(first);
  });

  it("counts a paper that cannot be loaded as failed and stops waiting for it", async () => {
    const ids = landscape("rag")
      .papers.slice(0, 3)
      .map((p) => p.paper_id);
    const broken = ids[1] ?? "";
    server.use(
      http.get("*/api/papers/:id", ({ params }) =>
        params.id === broken ? HttpResponse.error() : replay(paperRecording(String(params.id))),
      ),
    );
    const { result } = renderHook(() => usePaperDetails(ids), { wrapper });
    await waitFor(() => {
      expect(result.current.pending).toBe(false);
    });
    expect(result.current).toMatchObject({ loaded: 2, failed: 1, total: 3 });
    expect(result.current.byId.has(broken)).toBe(false);
  });

  it("asks for a named insight, and keeps it apart from the newest one", async () => {
    const id = landscape("rag").papers[0]?.paper_id ?? "";
    const asked: string[] = [];
    server.use(
      http.get("*/api/papers/:id", ({ request, params }) => {
        asked.push(new URL(request.url).search);
        return replay(paperRecording(String(params.id)));
      }),
    );
    const named = paperQuery(id, { insightId: 42 });
    const newest = paperQuery(id);
    expect(named.queryKey).not.toEqual(newest.queryKey);
    const a = renderHook(() => useQuery(named), { wrapper });
    const b = renderHook(() => useQuery(newest), { wrapper });
    await waitFor(() => {
      expect(a.result.current.isSuccess && b.result.current.isSuccess).toBe(true);
    });
    expect(asked.sort()).toEqual(["", "?insight_id=42"]);
  });

  it("asks for nothing while disabled", () => {
    const { result } = renderHook(() => usePaperDetails(["2005.11401"], { enabled: false }), {
      wrapper,
    });
    expect(result.current).toMatchObject({ loaded: 0, pending: false, total: 1 });
  });
});
