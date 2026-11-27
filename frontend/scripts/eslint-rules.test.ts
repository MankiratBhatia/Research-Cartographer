// @vitest-environment node
import { ESLint } from "eslint";
import { beforeAll, describe, expect, it } from "vitest";

// With CI=true, typescript-eslint infers a "single run" and type-checks the files on disk once,
// ignoring the snippet passed to lintText, so type-aware rules would see the wrong code in CI.
const eslint = new ESLint({
  cwd: new URL("..", import.meta.url).pathname,
  overrideConfig: {
    languageOptions: { parserOptions: { disallowAutomaticSingleRunInference: true } },
  },
});

/** Lints `code` as if it were src/main.tsx and returns the rules it broke. */
async function brokenRules(code: string, filePath = "src/main.tsx"): Promise<string[]> {
  const [result] = await eslint.lintText(code, { filePath });
  return (result?.messages ?? []).map((m) => m.ruleId ?? "");
}

describe("unsafe HTML and environment rules are active", () => {
  // The first type-aware lint builds the TypeScript program, which is slow on a busy machine.
  beforeAll(async () => {
    await brokenRules("export {};\n");
  }, 120_000);

  it.each([
    [
      "dangerouslySetInnerHTML",
      "export const X = () => <div dangerouslySetInnerHTML={{ __html: 'x' }} />;\n",
    ],
    ["innerHTML", "document.body.innerHTML = 'x';\n"],
    ["outerHTML", "document.body.outerHTML = 'x';\n"],
    ["insertAdjacentHTML", "document.body.insertAdjacentHTML('beforeend', 'x');\n"],
    ["document.write", "document.write('x');\n"],
    ["window.open", "window.open('https://example.org');\n"],
    ["assigning location.href", "location.href = String(Math.random());\n"],
    ["setAttribute href", "document.body.setAttribute('href', 'x');\n"],
    ["location.assign", "location.assign('x');\n"],
    ["JSX srcDoc", "export const X = () => <iframe srcDoc={String(1)} />;\n"],
    ["destructuring import.meta.env", "export const { VITE_X } = import.meta.env;\n"],
    ["aliasing import.meta.env", "const e = import.meta.env;\nexport const k = e.MODE;\n"],
    ["passing import.meta.env", "console.log(import.meta.env);\n"],
    ["a VITE_ variable outside env.ts", "export const k = import.meta.env.VITE_SECRET;\n"],
  ])("rejects %s", async (_name, code) => {
    expect(await brokenRules(code)).toContain("no-restricted-syntax");
  });

  it("rejects eval and string-built functions", async () => {
    expect(await brokenRules("eval('1');\n")).toContain("no-eval");
    expect(await brokenRules("export const f = new Function('return 1');\n")).toContain(
      "no-new-func",
    );
  });

  it("allows text rendering", async () => {
    expect(await brokenRules("export const X = ({ t }: { t: string }) => <p>{t}</p>;\n")).toEqual(
      [],
    );
  });
});
