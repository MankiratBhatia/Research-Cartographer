/**
 * WCAG 2.1 contrast arithmetic and a reader for tokens.css, for the token tests. Plain
 * TypeScript: no dependency. Contrast is measured between opaque `#rrggbb` colours; an alpha
 * tint (`rgb(r g b / a)`, such as `tone`) is first laid over the ground it sits on (`over`).
 */

/** Relative luminance of `#rrggbb` (WCAG 2.1, section 1.4.3 definition). */
export function luminance(hex: string): number {
  const match = /^#([0-9a-f]{6})$/i.exec(hex);
  if (match?.[1] === undefined) throw new Error(`not an opaque #rrggbb colour: ${hex}`);
  const value = Number.parseInt(match[1], 16);
  const channels = [value >> 16, (value >> 8) & 0xff, value & 0xff].map((c) => {
    const s = c / 255;
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  const [r = 0, g = 0, b = 0] = channels;
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** Contrast ratio between two opaque colours, from 1 to 21. */
export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

/** The custom properties declared directly in the first rule whose selector matches. */
export function tokensOf(css: string, selector: string): Record<string, string> {
  const start = css.indexOf(`${selector} {`);
  if (start < 0) throw new Error(`no rule for ${selector}`);
  const open = css.indexOf("{", start);
  const close = css.indexOf("}", open);
  const tokens: Record<string, string> = {};
  for (const m of css.slice(open + 1, close).matchAll(/--([\w-]+):\s*([^;]+);/g)) {
    if (m[1] !== undefined && m[2] !== undefined) tokens[m[1]] = m[2].trim();
  }
  return tokens;
}

/** An `rgb(r g b / a)` tint laid over an opaque ground, as the opaque colour the eye sees. */
export function over(tint: string, ground: string): string {
  const t = /^rgb\((\d+) (\d+) (\d+) \/ ([\d.]+)\)$/.exec(tint);
  const g = /^#([0-9a-f]{6})$/i.exec(ground);
  if (t === null || g?.[1] === undefined) throw new Error(`cannot lay ${tint} over ${ground}`);
  const alpha = Number(t[4]);
  const base = Number.parseInt(g[1], 16);
  const ground3 = [base >> 16, (base >> 8) & 0xff, base & 0xff];
  return `#${[1, 2, 3]
    .map((i, k) => {
      const mixed = Math.round(Number(t[i]) * alpha + (ground3[k] ?? 0) * (1 - alpha));
      return mixed.toString(16).padStart(2, "0");
    })
    .join("")}`;
}
