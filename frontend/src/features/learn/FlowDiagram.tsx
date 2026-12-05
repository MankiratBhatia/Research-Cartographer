import { Fragment } from "react";
import type { Diagram, DiagramNode } from "../../api/types";

/** Box and title colours per tone: two data colours for a comparison, the accent for a result. */
const TONE: Record<DiagramNode["tone"], { box: string; title: string }> = {
  plain: { box: "border-line bg-bg", title: "text-ink" },
  first: { box: "border-first bg-first-soft", title: "text-first" },
  second: { box: "border-second bg-second-soft", title: "text-second" },
  result: { box: "border-accent bg-accent-soft", title: "text-ink" },
};

/** Centre of box `i` of `n` along a 0–100 axis: each box sits in an equal share of the column. */
const centre = (i: number, n: number) => (100 * (i + 0.5)) / n;

/**
 * Curves from every box of one column to every box of the next. Wide screens draw them left to
 * right, phones top to bottom; the boxes' equal shares put each curve's end at a box's centre.
 * Decorative: the figure's description says what the flow is.
 */
function Connector({ from, to }: { from: number; to: number }) {
  const pairs = Array.from({ length: from }, (_, i) =>
    Array.from({ length: to }, (_, j) => [centre(i, from), centre(j, to)] as const),
  ).flat();
  return (
    <>
      <svg
        aria-hidden="true"
        viewBox="0 0 32 100"
        preserveAspectRatio="none"
        className="hidden w-8 flex-none self-stretch sm:block"
      >
        {pairs.map(([a, b], k) => (
          <path
            key={k}
            d={`M0 ${String(a)} C 16 ${String(a)}, 16 ${String(b)}, 32 ${String(b)}`}
            className="fill-none stroke-muted"
            strokeWidth={1.3}
            vectorEffect="non-scaling-stroke"
          />
        ))}
      </svg>
      <svg
        aria-hidden="true"
        viewBox="0 0 100 28"
        preserveAspectRatio="none"
        className="block h-7 w-full sm:hidden"
      >
        {pairs.map(([a, b], k) => (
          <path
            key={k}
            d={`M${String(a)} 0 C ${String(a)} 14, ${String(b)} 14, ${String(b)} 28`}
            className="fill-none stroke-muted"
            strokeWidth={1.3}
            vectorEffect="non-scaling-stroke"
          />
        ))}
      </svg>
    </>
  );
}

/**
 * A lesson's diagram (primer `diagram`): columns of boxes, each column leading to the next. The
 * boxes are HTML, so long titles wrap instead of overflowing. Read as one image whose name is
 * the primer's description of the flow.
 */
export function FlowDiagram({ diagram }: { diagram: Diagram }) {
  return (
    <figure className="m-0 rounded-card border border-line-2 bg-surface p-4 sm:p-5">
      <div
        role="img"
        aria-label={diagram.description}
        className="flex flex-col items-stretch sm:flex-row"
      >
        {diagram.columns.map((column, c) => (
          <Fragment key={c}>
            {c > 0 && <Connector from={diagram.columns[c - 1]?.length ?? 1} to={column.length} />}
            <div className="flex min-w-0 flex-row sm:flex-1 sm:flex-col">
              {column.map((node, n) => (
                <div key={n} className="flex min-w-0 flex-1 items-center justify-center p-1">
                  <div
                    className={`grid w-full gap-0.5 rounded-control border px-3 py-2.5 text-center ${TONE[node.tone].box}`}
                  >
                    <span
                      className={`text-[14.5px] leading-snug font-medium ${TONE[node.tone].title}`}
                    >
                      {node.title}
                    </span>
                    {node.sub !== null && (
                      <span className="text-[13px] leading-snug text-muted">{node.sub}</span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </Fragment>
        ))}
      </div>
    </figure>
  );
}
