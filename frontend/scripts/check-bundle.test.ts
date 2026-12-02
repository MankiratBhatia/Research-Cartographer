// @vitest-environment node
import { describe, expect, it } from "vitest";
import {
  checkIndexHtml,
  checkThemeBootstrap,
  parseDotEnv,
  scanText,
  secretValues,
} from "./check-bundle.ts";

describe("bundle secret scan", () => {
  it("finds well-known key formats and backend setting names", () => {
    const none = new Map<string, string>();
    expect(scanText("a.js", 'const k="sk-ant-api03-abcdefgh"', none)).toHaveLength(1);
    expect(scanText("a.js", "-----BEGIN RSA PRIVATE KEY-----", none)).toHaveLength(1);
    expect(scanText("a.js", "process.env.ANTHROPIC_API_KEY", none)).toHaveLength(1);
    expect(scanText("a.js", "const ok = 'harmless text';", none)).toEqual([]);
  });

  it("finds planted values and names only the label", () => {
    const values = new Map([["$MY_TOKEN", "value-that-must-not-ship"]]);
    const problems = scanText("a.js", "x='value-that-must-not-ship'", values);
    expect(problems).toEqual(["a.js: contains the value of $MY_TOKEN"]);
    expect(problems.join()).not.toContain("value-that-must-not-ship");
  });

  it("collects only long values of secret-looking names", () => {
    const found = secretValues({
      ANTHROPIC_API_KEY: "sk-ant-0123456789",
      GITHUB_TOKEN: "short",
      HOME: "/home/someone/very/long/path",
    });
    expect([...found.keys()]).toEqual(["ANTHROPIC_API_KEY"]);
  });

  it("parses a .env file, dropping inline comments from unquoted values", () => {
    const text = "A=1\n# c\nexport B=\"two words\"\nC='x # y'\nD=abc123 # prod key\n";
    expect(parseDotEnv(text)).toEqual({ A: "1", B: "two words", C: "x # y", D: "abc123" });
  });
});

describe("index.html check", () => {
  const policy = "default-src 'none'; script-src 'self'";
  const meta = (p: string) => `<meta http-equiv="Content-Security-Policy" content="${p}" />`;

  it("passes a page with exactly the expected policy", () => {
    expect(
      checkIndexHtml(`${meta(policy)}<script type="module" src="/a.js"></script>`, policy),
    ).toEqual([]);
  });

  it("flags a missing, widened or unsafe CSP", () => {
    expect(checkIndexHtml("<script src='/a.js'></script>", policy)).toEqual([
      "index.html: no Content-Security-Policy meta tag",
    ]);
    expect(checkIndexHtml(meta(`${policy}; connect-src *`), policy)).toEqual([
      "index.html: CSP differs from scripts/csp.ts buildCsp()",
    ]);
    expect(checkIndexHtml(meta("script-src 'self' 'unsafe-inline'"), policy)).toHaveLength(2);
  });

  it("flags inline scripts and inline event handlers", () => {
    expect(checkIndexHtml(`${meta(policy)}<script>alert(1)</script>`, policy)).toHaveLength(1);
    expect(checkIndexHtml(`${meta(policy)}<body onload="x()">`, policy)).toHaveLength(1);
  });
});

describe("theme bootstrap check", () => {
  const ok = '<script src="/theme-init.js"></script><script type="module" src="/a.js"></script>';

  it("passes a blocking first script that shipped", () => {
    expect(checkThemeBootstrap(ok, true)).toEqual([]);
  });

  it("flags a missing file, a late script and a deferred one", () => {
    expect(checkThemeBootstrap(ok, false)).toEqual(["theme-init.js: not in the build output"]);
    expect(checkThemeBootstrap('<script type="module" src="/a.js"></script>', true)).toEqual([
      "index.html: theme-init.js is not the first script",
    ]);
    expect(checkThemeBootstrap('<script defer src="/theme-init.js"></script>', true)).toEqual([
      "index.html: theme-init.js must be a blocking script",
    ]);
    expect(checkThemeBootstrap("<p>no scripts</p>", true)).toHaveLength(1);
  });
});
