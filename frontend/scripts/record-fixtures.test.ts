// @vitest-environment node
import { describe, expect, it } from "vitest";
import {
  assertLoopback,
  fileName,
  landscapeRecordings,
  coursePaperIds,
  paperIds,
  RECORDINGS,
} from "./record-fixtures.ts";

const READ_ONLY =
  /^\/api\/(health|topics|landscapes\/[^/?]+(\/(graph|course))?|papers\/[^/?]+)(\?|$)/;

describe("fixture recorder safety", () => {
  it("records from loopback addresses only", () => {
    expect(assertLoopback("http://127.0.0.1:8000").hostname).toBe("127.0.0.1");
    expect(assertLoopback("http://localhost:8000").hostname).toBe("localhost");
    expect(() => assertLoopback("https://api.example.org")).toThrow(/only a local API/);
    expect(() => assertLoopback("http://10.0.0.5:8000")).toThrow(/only a local API/);
  });

  it("only ever requests read endpoints", () => {
    for (const path of Object.values(RECORDINGS)) expect(path).toMatch(READ_ONLY);
    for (const path of Object.values(landscapeRecordings("rag"))) expect(path).toMatch(READ_ONLY);
  });
});

describe("landscape reading set", () => {
  it("names the document, graph and course of a landscape", () => {
    expect(landscapeRecordings("text-to-motion")).toEqual({
      "landscape-text-to-motion": "/api/landscapes/text-to-motion",
      "graph-text-to-motion": "/api/landscapes/text-to-motion/graph",
      "course-text-to-motion": "/api/landscapes/text-to-motion/course",
    });
  });

  it("takes each paper id once, in document order, and ignores anything else", () => {
    const doc = {
      papers: [
        { paper_id: "2005.11401" },
        { paper_id: 7 },
        { paper_id: "2005.11401" },
        { paper_id: "1706.03762" },
      ],
    };
    expect(paperIds(doc)).toEqual(["2005.11401", "1706.03762"]);
    expect(paperIds({})).toEqual([]);
  });

  it("collects every paper a course quotes, each once", () => {
    const course = {
      lessons: [
        { levels: [{ evidence: [{ paper_id: "2005.11401" }] }, { evidence: [] }] },
        { levels: [{ evidence: [{ paper_id: "1706.03762" }, { paper_id: "2005.11401" }] }] },
      ],
      concepts: [{ evidence: [{ paper_id: "cs/0112017" }, { paper_id: 7 }] }],
    };
    expect(coursePaperIds(course)).toEqual(["2005.11401", "1706.03762", "cs/0112017"]);
    expect(coursePaperIds({})).toEqual([]);
  });

  it("makes an old-style arXiv id a safe file name", () => {
    expect(fileName("paper-cs/0112017")).toBe("paper-cs_0112017.json");
    expect(fileName("paper-2005.11401")).toBe("paper-2005.11401.json");
  });
});
