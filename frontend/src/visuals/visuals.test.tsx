import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Landscape } from "../api/types";
import { buildLandscapeModel } from "../data/landscapeModel";
import { landscapeRecording, reading } from "../test/fixtures";
import { SignatureStrip, ThemeBars, YearColumns } from "./charts";
import { columns, contiguousYears, shares } from "./scale";

const SLUGS = [...reading.landscapes.keys()]
  .filter((name) => name.startsWith("landscape-"))
  .map((name) => name.slice("landscape-".length));
const model = (slug: string) =>
  buildLandscapeModel(landscapeRecording("landscape", slug).body as Landscape);

describe("scale", () => {
  it("splits a total in proportion and keeps indexes for unusable values", () => {
    expect(shares([1, 3], 100)).toEqual([
      { start: 0, size: 25 },
      { start: 25, size: 75 },
    ]);
    expect(shares([2, 0, -1, Number.NaN, 2], 10).map((s) => s.size)).toEqual([5, 0, 0, 0, 5]);
    expect(shares([0, 0], 10).map((s) => s.size)).toEqual([0, 0]);
    expect(shares([], 10)).toEqual([]);
  });

  it("lays out bottom-aligned columns, tallest full height, small ones still visible", () => {
    const cols = columns([10, 0, 1], 100, 40, 2, 3);
    expect(cols.map((c) => c.height)).toEqual([40, 0, 4]);
    expect(cols.map((c) => c.y)).toEqual([0, 40, 36]);
    const step = 102 / 3;
    expect(cols[1]?.x).toBeCloseTo(step);
    expect(cols[0]?.width).toBeCloseTo(step - 2);
    // The last column ends exactly at the width.
    expect((cols[2]?.x ?? 0) + (cols[2]?.width ?? 0)).toBeCloseTo(100);
    expect(columns([1], 100, 40, 2, 50)[0]?.height).toBe(40);
    expect(columns([], 100, 40, 2)).toEqual([]);
  });

  it("fills the years a span skips with zero", () => {
    expect(
      contiguousYears([
        { year: 2024, count: 3 },
        { year: 2021, count: 1 },
      ]),
    ).toEqual([
      { year: 2021, count: 1 },
      { year: 2022, count: 0 },
      { year: 2023, count: 0 },
      { year: 2024, count: 3 },
    ]);
    expect(contiguousYears([])).toEqual([]);
  });
});

describe("visuals (recorded landscapes)", () => {
  it.each(SLUGS)("%s: the signature strip covers the width once, one segment per theme", (slug) => {
    const m = model(slug);
    const { container } = render(<SignatureStrip model={m} label="Papers by theme" />);
    const rects = [...container.querySelectorAll("rect")];
    expect(rects).toHaveLength(m.themes.length);
    const total = rects.reduce((sum, r) => sum + Number(r.getAttribute("width")), 0);
    expect(total).toBeCloseTo(100);
    expect(container.querySelector("[style]")).toBeNull();
    const figure = screen.getByRole("figure", { name: "Papers by theme" });
    const items = within(figure).getAllByRole("listitem");
    expect(items).toHaveLength(m.themes.length);
    const papers = m.themes.reduce((n, t) => n + (m.papersByTheme.get(t.id)?.length ?? 0), 0);
    expect(papers).toBe(m.doc.papers.length);
  });

  it.each(SLUGS)("%s: theme bars state each theme's count, longest full width", (slug) => {
    const m = model(slug);
    const { container } = render(<ThemeBars model={m} label="Themes" />);
    const widths = [...container.querySelectorAll("rect")].map((r) =>
      Number(r.getAttribute("width")),
    );
    expect(Math.max(...widths)).toBe(100);
    const figure = screen.getByRole("figure", { name: "Themes" });
    const spoken = [...figure.querySelectorAll("ul.sr-only li")].map((li) => li.textContent);
    expect(spoken).toEqual(
      m.themes.map((t) => {
        const n = m.papersByTheme.get(t.id)?.length ?? 0;
        return `${m.shortTitle.get(t.id) ?? t.title}: ${String(n)} ${n === 1 ? "paper" : "papers"}`;
      }),
    );
  });

  it.each(SLUGS)(
    "%s: year columns show every year of the span and count undated papers",
    (slug) => {
      const m = model(slug);
      const { container } = render(<YearColumns model={m} label="Papers by year" />);
      const span = contiguousYears(m.years);
      expect(container.querySelectorAll("rect")).toHaveLength(span.length);
      const figure = screen.getByRole("figure", { name: "Papers by year" });
      const spoken = [...figure.querySelectorAll("ul.sr-only li")].map(
        (li) => li.textContent ?? "",
      );
      expect(spoken).toHaveLength(span.length + (m.undated > 0 ? 1 : 0));
      const counted = spoken.reduce((n, s) => n + Number(/: (\d+) /.exec(s)?.[1] ?? 0), 0);
      expect(counted).toBe(m.doc.papers.length);
    },
  );
});
