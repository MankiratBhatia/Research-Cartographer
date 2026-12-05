// @vitest-environment node
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { contrast, luminance, over, tokensOf } from "./contrast";

const css = readFileSync(new URL("../styles/tokens.css", import.meta.url), "utf8");
const light = tokensOf(css, ":root");
const darkMedia = tokensOf(css, ':root:not([data-theme="light"])');
const dark = tokensOf(css, ':root[data-theme="dark"]');

/** Grounds that text sits on. */
const GROUNDS = ["bg", "surface", "raised", "sunk", "surface-2"];
/** Text colours: body text, links, status words and the five content labels (WCAG AA, 4.5:1). */
const TEXT = [
  "ink",
  "muted",
  "faint",
  "accent",
  "nova-ink",
  "ok",
  "warn",
  "bad",
  "concept",
  "lab-research",
  "lab-general",
  "lab-example",
  "lab-app",
  "lab-gap",
  "ev-problem-l",
  "ev-method-l",
  "ev-contrib-l",
  "ev-entity-l",
  "first",
  "second",
];
/** Text on a tinted panel of its own kind (notices, chips, highlighted evidence). */
const ON_TINT: [string, string][] = [
  ["ink", "accent-soft"],
  ["ink", "nova-soft"],
  ["ink", "info-soft"],
  ["ink", "ev-problem"],
  ["ink", "ev-method"],
  ["ink", "ev-contrib"],
  ["ink", "ev-entity"],
  ["accent-ink", "accent"],
  ["ok", "ok-soft"],
  ["warn", "warn-soft"],
  ["bad", "bad-soft"],
  ["lab-example", "nova-soft"],
  // The open lesson in the Learn path: its title and what it builds on.
  ["muted", "nova-soft"],
  ["lab-gap", "warn-soft"],
  ["lab-research", "accent-soft"],
  // L1 diagram boxes: a tone's title and the muted subtitle on its tint.
  ["first", "first-soft"],
  ["muted", "first-soft"],
  ["second", "second-soft"],
  ["muted", "second-soft"],
  ["muted", "accent-soft"],
];
/** Theme colours mark swatches, bars and graph nodes: non-text graphics, 3:1 (WCAG 1.4.11). */
const GRAPHICS = ["t1", "t2", "t3", "t4", "t5", "t6", "t7", "t8", "nova", "accent"];
/** Grounds of graphics: the page, panels, and the selected and hovered rows of the theme key. */
const GRAPHIC_GROUNDS = ["bg", "surface", "raised", "nova-soft"];
/** Where the alpha tints sit (the page, panels, the lens canvas) and what each one carries. */
const TINT_GROUNDS = ["bg", "surface", "sunk"];
const THEME_GRAPHICS = ["t1", "t2", "t3", "t4", "t5", "t6", "t7", "t8"];
const TINT_USES: { tint: string; text: string[]; graphics: string[] }[] = [
  // The About NOVARA block: its label and body text.
  { tint: "tone", text: ["ink", "muted", "lab-app"], graphics: [] },
  // Hovered rows of the rail, the theme key and secondary buttons: text and theme swatches.
  { tint: "tone-2", text: ["ink", "muted"], graphics: THEME_GRAPHICS },
];

function failures(tokens: Record<string, string>): string[] {
  const out: string[] = [];
  const check = (fg: string, bg: string, min: number) => {
    const a = tokens[fg];
    const b = tokens[bg];
    if (a === undefined || b === undefined) {
      out.push(`${fg} on ${bg}: token missing`);
      return;
    }
    const ratio = contrast(a, b);
    if (ratio < min) out.push(`${fg} ${a} on ${bg} ${b}: ${ratio.toFixed(2)} < ${String(min)}`);
  };
  for (const fg of TEXT) for (const bg of GROUNDS) check(fg, bg, 4.5);
  for (const [fg, bg] of ON_TINT) check(fg, bg, 4.5);
  for (const fg of GRAPHICS) for (const bg of GRAPHIC_GROUNDS) check(fg, bg, 3);
  // A tint is measured where it can sit: over each ground, as the opaque colour that results.
  for (const { tint, text, graphics } of TINT_USES) {
    for (const ground of TINT_GROUNDS) {
      const t = tokens[tint];
      const g = tokens[ground];
      if (t === undefined || g === undefined) {
        out.push(`${tint} over ${ground}: token missing`);
        continue;
      }
      const seen = { ...tokens, [`${tint}@${ground}`]: over(t, g) };
      const at = (fg: string, min: number) => {
        const a = seen[fg];
        const b = seen[`${tint}@${ground}`] ?? "";
        if (a === undefined) out.push(`${fg}: token missing`);
        else if (contrast(a, b) < min)
          out.push(
            `${fg} on ${tint} over ${ground}: ${contrast(a, b).toFixed(2)} < ${String(min)}`,
          );
      };
      for (const fg of text) at(fg, 4.5);
      for (const fg of graphics) at(fg, 3);
    }
  }
  return out;
}

describe("contrast arithmetic", () => {
  it("matches the WCAG reference values", () => {
    expect(luminance("#ffffff")).toBeCloseTo(1, 6);
    expect(luminance("#000000")).toBe(0);
    expect(over("rgb(0 0 0 / 0.5)", "#ffffff")).toBe("#808080");
    expect(over("rgb(10 20 30 / 1)", "#ffffff")).toBe("#0a141e");
    expect(over("rgb(10 20 30 / 0)", "#123456")).toBe("#123456");
    expect(contrast("#000000", "#ffffff")).toBeCloseTo(21, 6);
    expect(contrast("#ffffff", "#ffffff")).toBe(1);
    // A well-known pair: #767676 on white is the lightest grey that reaches 4.5:1.
    expect(contrast("#767676", "#ffffff")).toBeCloseTo(4.54, 2);
    expect(() => luminance("rgb(0 0 0 / 0.1)")).toThrow(/opaque/);
  });
});

describe("NOVARA tokens", () => {
  it("light theme: every text colour reaches 4.5:1 and every graphic 3:1", () => {
    expect(failures(light)).toEqual([]);
  });

  it("dark theme: every text colour reaches 4.5:1 and every graphic 3:1", () => {
    expect(failures(dark)).toEqual([]);
  });

  it("the OS dark block and the chosen dark block are identical", () => {
    expect(darkMedia).toEqual(dark);
  });

  it("both themes define the same colour tokens", () => {
    const colours = (t: Record<string, string>) =>
      Object.keys(t)
        .filter((k) => !/^(display|body|reading|mono|r|r-sm|r-mark|ease|row|pad)$|^dur-/.test(k))
        .sort();
    expect(colours(dark)).toEqual(colours(light));
  });
});
