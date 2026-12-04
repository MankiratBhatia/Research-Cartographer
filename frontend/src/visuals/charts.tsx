/**
 * The first SVG visuals (R5.1 "visuals/ basics"; the rest of R4 section 3's list comes with the
 * screens that use them). SVG only, no chart library, no style attribute: geometry from
 * `scale.ts` in viewBox units, colour from token classes. Each figure's drawing is hidden from
 * assistive technology and its numbers are given as a list instead, so nothing is shown that
 * cannot be read.
 */
import type { LandscapeModel } from "../data/landscapeModel";
import { themeFill } from "../design/classes";
import { columns, contiguousYears, shares } from "./scale";

const papers = (n: number) => `${String(n)} ${n === 1 ? "paper" : "papers"}`;

function DataList({ items }: { items: { key: string | number; text: string }[] }) {
  return (
    <ul className="sr-only">
      {items.map((item) => (
        <li key={item.key}>{item.text}</li>
      ))}
    </ul>
  );
}

function themeRows(model: LandscapeModel) {
  return model.themes.map((theme) => ({
    theme,
    name: model.shortTitle.get(theme.id) ?? theme.title,
    count: model.papersByTheme.get(theme.id)?.length ?? 0,
  }));
}

/** One bar split by theme, each theme's share of the papers in its colour: the map's signature. */
export function SignatureStrip({ model, label }: { model: LandscapeModel; label: string }) {
  const rows = themeRows(model);
  const segments = shares(
    rows.map((r) => r.count),
    100,
  );
  return (
    <figure aria-label={label} className="m-0">
      <svg
        viewBox="0 0 100 4"
        preserveAspectRatio="none"
        aria-hidden="true"
        className="block h-2 w-full overflow-hidden rounded-full"
      >
        {rows.map((row, i) => (
          <rect
            key={row.theme.id}
            x={segments[i]?.start ?? 0}
            y={0}
            width={segments[i]?.size ?? 0}
            height={4}
            className={themeFill(row.theme.rank)}
          />
        ))}
      </svg>
      <DataList
        items={rows.map((r) => ({ key: r.theme.id, text: `${r.name}: ${papers(r.count)}` }))}
      />
    </figure>
  );
}

/** Papers per theme as horizontal bars, longest theme full width, labels in HTML beside them. */
export function ThemeBars({ model, label }: { model: LandscapeModel; label: string }) {
  const rows = themeRows(model);
  const max = Math.max(0, ...rows.map((r) => r.count));
  return (
    <figure aria-label={label} className="m-0">
      <ul aria-hidden="true" className="grid gap-1.5 text-[13px]">
        {rows.map((row) => (
          <li
            key={row.theme.id}
            className="grid grid-cols-[minmax(0,10rem)_1fr_auto] items-center gap-2"
          >
            <span className="truncate text-ink">{row.name}</span>
            <svg viewBox="0 0 100 4" preserveAspectRatio="none" className="block h-2 w-full">
              <rect
                x={0}
                y={0}
                width={max === 0 ? 0 : (row.count / max) * 100}
                height={4}
                className={themeFill(row.theme.rank)}
              />
            </svg>
            <span className="text-muted tabular-nums">{row.count}</span>
          </li>
        ))}
      </ul>
      <DataList
        items={rows.map((r) => ({ key: r.theme.id, text: `${r.name}: ${papers(r.count)}` }))}
      />
    </figure>
  );
}

/**
 * Papers per publication year as columns, with every year in the span shown (an empty year is
 * an empty column, never closed up). Undated papers are counted in the list, not drawn.
 */
export function YearColumns({ model, label }: { model: LandscapeModel; label: string }) {
  const years = contiguousYears(model.years);
  const cols = columns(
    years.map((y) => y.count),
    100,
    40,
    2,
    1.5,
  );
  const first = years[0];
  const last = years[years.length - 1];
  const items: { key: string | number; text: string }[] = years.map((y) => ({
    key: y.year,
    text: `${String(y.year)}: ${papers(y.count)}`,
  }));
  if (model.undated > 0) items.push({ key: "undated", text: `No year: ${papers(model.undated)}` });
  return (
    <figure aria-label={label} className="m-0 grid gap-1">
      <svg
        viewBox="0 0 100 40"
        preserveAspectRatio="none"
        aria-hidden="true"
        className="block h-16 w-full"
      >
        {cols.map((col, i) => (
          <rect
            key={years[i]?.year ?? i}
            x={col.x}
            y={col.y}
            width={col.width}
            height={col.height}
            className="fill-accent"
          />
        ))}
      </svg>
      {first !== undefined && last !== undefined && (
        <div
          aria-hidden="true"
          className="flex justify-between text-[12px] text-muted tabular-nums"
        >
          <span>{first.year}</span>
          {last.year !== first.year && <span>{last.year}</span>}
        </div>
      )}
      <DataList items={items} />
    </figure>
  );
}
