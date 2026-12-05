import { describe, expect, it } from "vitest";
import { parseProgress, serialiseProgress } from "./progress";

describe("lesson progress record", () => {
  it("round-trips, sorted", () => {
    const done = new Set(["what", "before"]);
    expect(serialiseProgress(done)).toBe('{"done":["before","what"]}');
    expect(parseProgress(serialiseProgress(done))).toEqual(done);
  });

  it("treats anything malformed as nothing done, and keeps only lesson ids", () => {
    for (const raw of [null, "", "not json", "null", "42", '"done"', "{}", '{"done":"what"}']) {
      expect(parseProgress(raw)).toEqual(new Set());
    }
    expect(parseProgress('{"done":["what","<b>",7,null,"A","-x","ok-2"]}')).toEqual(
      new Set(["what", "ok-2"]),
    );
  });

  it("bounds what it reads", () => {
    const many = Array.from({ length: 500 }, (_, i) => `l${String(i)}`);
    expect(parseProgress(JSON.stringify({ done: many })).size).toBe(200);
  });
});
