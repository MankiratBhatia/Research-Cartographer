import { describe, expect, it } from "vitest";
import type { Course } from "../../api/types";
import { quotedInCourse, slicePoints } from "./quotes";

/** Abstract text with a math letter (outside the BMP: two UTF-16 units, one code point). */
const ABSTRACT = "We study 𝒪(n) attention. It scales linearly.";
const SENTENCE = "It scales linearly.";
// B0's offsets are Python indexes: code points.
const START = Array.from(ABSTRACT).indexOf("I");
const END = START + SENTENCE.length;

function courseQuoting(paperId: string, start: number, end: number, text: string): Course {
  const evidence = {
    paper_id: paperId,
    char_start: start,
    char_end: end,
    text,
    title: "A paper",
    year: 2024,
    on_map: false,
    role: "result" as const,
    terms: [],
  };
  return {
    lessons: [
      { levels: [{ level: "beginner", background: [], evidence: [evidence], gap: false }] },
    ],
    concepts: [],
  } as unknown as Course;
}

describe("quoted sentences", () => {
  it("slices by code points, as the backend counts", () => {
    expect(ABSTRACT.slice(START, END)).not.toBe(SENTENCE);
    expect(slicePoints(ABSTRACT, START, END)).toBe(SENTENCE);
    expect(slicePoints(ABSTRACT, 0, 9)).toBe("We study ");
    expect(slicePoints(ABSTRACT, START)).toBe(SENTENCE);
    expect(slicePoints(ABSTRACT, 500, 600)).toBe("");
  });

  it("confirms only the paper, offsets and text the course quotes", () => {
    const course = courseQuoting("2401.00001", START, END, SENTENCE);
    const span = { start: START, end: END };
    expect(quotedInCourse(course, "2401.00001", span, ABSTRACT)).toBe(true);
    expect(quotedInCourse(course, "2401.00002", span, ABSTRACT)).toBe(false);
    expect(quotedInCourse(course, "2401.00001", { start: 0, end: 5 }, ABSTRACT)).toBe(false);
    expect(quotedInCourse(course, "2401.00001", span, "A different abstract altogether.")).toBe(
      false,
    );
  });
});
