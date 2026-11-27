// @vitest-environment node
import { describe, expect, it } from "vitest";
import { assertLoopback, RECORDINGS } from "./record-fixtures.ts";

describe("fixture recorder safety", () => {
  it("records from loopback addresses only", () => {
    expect(assertLoopback("http://127.0.0.1:8000").hostname).toBe("127.0.0.1");
    expect(assertLoopback("http://localhost:8000").hostname).toBe("localhost");
    expect(() => assertLoopback("https://api.example.org")).toThrow(/only a local API/);
    expect(() => assertLoopback("http://10.0.0.5:8000")).toThrow(/only a local API/);
  });

  it("only ever requests read endpoints", () => {
    for (const path of Object.values(RECORDINGS)) {
      expect(path).toMatch(/^\/api\/(health|topics|landscapes\/[^/?]+|papers\/[^/?]+)(\?|$)/);
    }
  });
});
