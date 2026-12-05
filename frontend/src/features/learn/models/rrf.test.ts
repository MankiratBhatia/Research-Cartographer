// @vitest-environment node
import { describe, expect, it } from "vitest";
import { fuse, sumText } from "./rrf";

describe("reciprocal rank fusion", () => {
  it("adds 1 / (k + rank) over the lists an item appears in, best first", () => {
    const fused = fuse(
      [
        ["a", "b"],
        ["b", "c"],
      ],
      60,
    );
    expect(fused.map((f) => f.id)).toEqual(["b", "a", "c"]);
    expect(fused[0]?.score).toBeCloseTo(1 / 62 + 1 / 61, 12);
    expect(fused[1]?.parts).toEqual([1 / 61, 0]);
    expect(sumText(fused[0]!, 60)).toBe("1/62 + 1/61");
  });

  it("breaks equal scores on the id, so the order never depends on input order", () => {
    expect(fuse([["y"], ["x"]], 60).map((f) => f.id)).toEqual(["x", "y"]);
  });

  it("flips first place versus agreement at k = 9 for ranks (1, 6) and (3, 3)", () => {
    const lists = [
      ["A", "C", "B", "D", "E", "F"],
      ["C", "D", "B", "E", "F", "A"],
    ];
    const order = (k: number) => fuse(lists, k).map((f) => f.id);
    const at = (k: number, id: string) => fuse(lists, k).find((f) => f.id === id)?.score ?? 0;
    expect(order(5).indexOf("A")).toBeLessThan(order(5).indexOf("B"));
    expect(at(9, "A")).toBeCloseTo(at(9, "B"), 12);
    expect(order(60).indexOf("B")).toBeLessThan(order(60).indexOf("A"));
  });
});
