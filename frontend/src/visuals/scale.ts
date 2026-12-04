/**
 * Geometry for the SVG visuals: plain arithmetic, no chart library (R4 section 3). Everything is
 * in the units of the SVG's own viewBox, so the browser does the scaling and no style attribute
 * is needed (the CSP allows none).
 */

export interface Segment {
  start: number;
  size: number;
}

export interface Column {
  x: number;
  y: number;
  width: number;
  height: number;
}

function usable(value: number): number {
  return Number.isFinite(value) && value > 0 ? value : 0;
}

/**
 * Splits `total` units into consecutive segments in proportion to `values`. A value that is zero,
 * negative or not finite gets a zero-size segment, so indexes still line up with the input.
 */
export function shares(values: readonly number[], total: number): Segment[] {
  const clean = values.map(usable);
  const sum = clean.reduce((a, b) => a + b, 0);
  let start = 0;
  return clean.map((value) => {
    const size = sum === 0 ? 0 : (value / sum) * total;
    const segment = { start, size };
    start += size;
    return segment;
  });
}

/**
 * Year counts with every year between the first and the last present, missing ones at zero, so
 * a column chart never closes a gap the data has.
 */
export function contiguousYears(
  years: readonly { year: number; count: number }[],
): { year: number; count: number }[] {
  if (years.length === 0) return [];
  const byYear = new Map(years.map((y) => [y.year, y.count]));
  const first = Math.min(...byYear.keys());
  const last = Math.max(...byYear.keys());
  const out: { year: number; count: number }[] = [];
  for (let year = first; year <= last; year++) out.push({ year, count: byYear.get(year) ?? 0 });
  return out;
}

/**
 * Lays `values` out as bottom-aligned columns of equal width with `gap` units between them. The
 * tallest value fills `height`; any positive value stays at least `minHeight` tall so it remains
 * visible beside a much larger one.
 */
export function columns(
  values: readonly number[],
  width: number,
  height: number,
  gap: number,
  minHeight = 0,
): Column[] {
  if (values.length === 0) return [];
  const clean = values.map(usable);
  const max = Math.max(...clean);
  const step = (width + gap) / clean.length;
  const columnWidth = Math.max(step - gap, 0);
  return clean.map((value, i) => {
    const scaled = max === 0 ? 0 : (value / max) * height;
    const h = value > 0 ? Math.min(Math.max(scaled, minHeight), height) : 0;
    return { x: i * step, y: height - h, width: columnWidth, height: h };
  });
}
