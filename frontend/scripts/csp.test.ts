// @vitest-environment node
import { describe, expect, it } from "vitest";
import { applyCsp, buildCsp, CSP_PLACEHOLDER } from "./csp.ts";

describe("content security policy", () => {
  it("is exactly the documented policy (any change must update this test and the C2 record)", () => {
    expect(buildCsp("")).toBe(
      "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; " +
        "font-src 'self'; connect-src 'self'; manifest-src 'self'; base-uri 'none'; " +
        "form-action 'none'; object-src 'none'",
    );
  });

  it("allows scripts, styles and fonts from the app's origin only", () => {
    const csp = buildCsp("");
    expect(csp).toContain("default-src 'none'");
    expect(csp).toContain("script-src 'self'");
    expect(csp).toContain("connect-src 'self'");
    expect(csp).not.toMatch(/unsafe-inline|unsafe-eval|data:|\*/);
  });

  it("adds the API origin to connect-src only", () => {
    const csp = buildCsp("https://api.example.org");
    expect(csp).toContain("connect-src 'self' https://api.example.org");
    expect(csp.match(/api\.example\.org/g)).toHaveLength(1);
  });

  it("injects the tag for builds and drops the placeholder for the dev server", () => {
    const html = `<head><meta charset="utf-8" />${CSP_PLACEHOLDER}</head>`;
    expect(applyCsp(html, "default-src 'none'")).toContain(
      `<meta http-equiv="Content-Security-Policy" content="default-src 'none'" />`,
    );
    expect(applyCsp(html, null)).toBe(`<head><meta charset="utf-8" /></head>`);
    expect(() => applyCsp("<head></head>", "x")).toThrow(/placeholder/);
  });
});
