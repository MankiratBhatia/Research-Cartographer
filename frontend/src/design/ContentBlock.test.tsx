import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Course } from "../api/types";
import { landscapeRecording } from "../test/fixtures";
import { ContentBlock, ContentLegend } from "./ContentBlock";
import { blockLabel, CONTENT_LABELS, CONTENT_ORDER } from "./labels";

describe("content labels", () => {
  it("are the five fixed names, in order", () => {
    expect(CONTENT_ORDER.map((k) => CONTENT_LABELS[k].name)).toEqual([
      "Research",
      "General background",
      "Example",
      "About NOVARA",
      "Gap",
    ]);
  });

  it("cover every primer block kind the recorded courses use", () => {
    const course = landscapeRecording("course", "rag").body as Course;
    const kinds = new Set(
      course.lessons.flatMap((l) => l.levels.flatMap((v) => v.background.map((b) => b.kind))),
    );
    expect([...kinds].sort()).toEqual(["app", "example", "general"]);
    for (const kind of kinds) expect(blockLabel({ kind }).kind).toBe(kind);
  });

  it.each(CONTENT_ORDER)("a %s block shows its label before its text", (kind) => {
    render(<ContentBlock kind={kind}>Some text</ContentBlock>);
    const block = screen.getByText("Some text").closest("[data-kind]");
    expect(block).toHaveAttribute("data-kind", kind);
    expect(block?.textContent).toBe(`${CONTENT_LABELS[kind].name}Some text`);
  });

  it("renders API text as text, never as markup", () => {
    render(<ContentBlock kind="research">{"<b>bold</b>"}</ContentBlock>);
    expect(screen.getByText("<b>bold</b>")).toBeInTheDocument();
    expect(document.querySelector("b")).toBeNull();
  });

  it("the legend explains each label and shows counts when given", () => {
    render(<ContentLegend counts={{ research: 102, gap: 1 }} />);
    const legend = screen.getByRole("list", { name: "What the labels mean" });
    const items = within(legend).getAllByRole("listitem");
    expect(items).toHaveLength(5);
    expect(items[0]).toHaveTextContent(`Research102${CONTENT_LABELS.research.meaning}`);
    expect(items[4]).toHaveTextContent(`Gap1${CONTENT_LABELS.gap.meaning}`);
  });
});
