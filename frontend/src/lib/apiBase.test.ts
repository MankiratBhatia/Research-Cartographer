import { describe, expect, it } from "vitest";
import { InvalidApiBaseUrl, parseApiBaseUrl } from "./apiBase";

describe("parseApiBaseUrl", () => {
  it("treats empty or missing as same origin", () => {
    expect(parseApiBaseUrl(undefined)).toBe("");
    expect(parseApiBaseUrl("   ")).toBe("");
  });

  it("accepts https origins and loopback http, without a trailing slash", () => {
    expect(parseApiBaseUrl("https://api.example.org/")).toBe("https://api.example.org");
    expect(parseApiBaseUrl("http://127.0.0.1:8000")).toBe("http://127.0.0.1:8000");
    expect(parseApiBaseUrl("http://localhost:8000")).toBe("http://localhost:8000");
  });

  it.each([
    "not a url",
    "ftp://api.example.org",
    // eslint-disable-next-line no-script-url -- the value under test is a hostile URL
    "javascript:alert(1)",
    "http://api.example.org",
    "https://user:pass@api.example.org",
    "https://api.example.org/api",
    "https://api.example.org/?x=1",
    "https://api.example.org/#x",
  ])("rejects %s", (value) => {
    expect(() => parseApiBaseUrl(value)).toThrow(InvalidApiBaseUrl);
  });
});
