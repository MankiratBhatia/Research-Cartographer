import { useId, useState } from "react";
import { LabelTag } from "../../../design/ContentBlock";
import { PAGES, WALKS } from "./data";
import { fuse, sumText } from "./rrf";

const K = 60;

function Column({
  title,
  dot,
  items,
  note,
  wanted,
}: {
  title: string;
  dot: string;
  items: [string, string][];
  note?: string;
  wanted: string;
}) {
  return (
    <div className="grid min-w-0 content-start gap-2 rounded-card border border-line-2 bg-surface p-3">
      <p className="flex items-center gap-2 text-[14px] font-medium">
        <span aria-hidden="true" className={`size-2.5 rounded-full ${dot}`} />
        {title}
      </p>
      <ol aria-label={title} className="grid gap-1.5">
        {items.map(([page, why]) => (
          <li
            key={page}
            className={`grid gap-0.5 rounded-control bg-bg px-2.5 py-2 text-[14px] leading-snug ${
              page === wanted ? "outline-[1.5px] outline-accent outline-solid" : ""
            }`}
          >
            <span>{PAGES[page]}</span>
            {page === wanted && (
              <span className="text-[13px] font-medium text-accent">The page you wanted</span>
            )}
            <span
              className={
                why.startsWith("1/") ? "font-mono text-[13px] text-muted" : "text-[13px] text-muted"
              }
            >
              {why}
            </span>
          </li>
        ))}
      </ol>
      {note !== undefined && <p className="font-reading text-[14px] text-muted italic">{note}</p>}
    </div>
  );
}

/**
 * The "hybrid-walkthrough" model (L1): one made-up question through keyword search, meaning
 * search and their merge, on four made-up help pages. The lists are written by hand to show
 * how each search fails; the merged list is computed by reciprocal rank fusion (k = 60).
 */
export function HybridWalkthrough() {
  const id = useId();
  const [index, setIndex] = useState(0);
  const walk = WALKS[index] ?? WALKS[0]!;
  const fused: [string, string][] = fuse(
    [walk.keyword.map(([p]) => p), walk.meaning.map(([p]) => p)],
    K,
  ).map((f) => [f.id, `${sumText(f, K)} = ${f.score.toFixed(4)}`]);

  return (
    <section aria-labelledby={`${id}-h`} className="grid gap-3">
      <h4 id={`${id}-h`} className="text-[24px] leading-tight font-normal">
        Follow one question through both searches
      </h4>
      <p className="flex flex-wrap gap-1.5">
        <LabelTag kind="example" />
      </p>
      <p className="text-[14px] text-muted">
        Four made-up help pages. Pick a question and see which pages each search returns.
      </p>
      <div role="radiogroup" aria-label="Example question" className="flex flex-wrap gap-2">
        {WALKS.map((w, i) => (
          <button
            key={w.question}
            type="button"
            role="radio"
            aria-checked={i === index}
            tabIndex={i === index ? 0 : -1}
            onClick={() => {
              setIndex(i);
            }}
            onKeyDown={(event) => {
              const step =
                event.key === "ArrowRight" || event.key === "ArrowDown"
                  ? 1
                  : event.key === "ArrowLeft" || event.key === "ArrowUp"
                    ? -1
                    : 0;
              if (step === 0) return;
              event.preventDefault();
              const next = (i + step + WALKS.length) % WALKS.length;
              setIndex(next);
              const group = event.currentTarget.parentElement;
              (group?.children[next] as HTMLElement | undefined)?.focus();
            }}
            className="cursor-pointer rounded-full border border-line bg-surface px-3.5 py-1.5 text-left text-[14px] hover:border-muted aria-checked:border-accent aria-checked:bg-accent-soft"
          >
            {w.question}
          </button>
        ))}
      </div>
      <div className="grid gap-3 md:grid-cols-3">
        <Column
          title="Keyword search"
          dot="bg-first"
          items={walk.keyword}
          note={walk.keywordNote}
          wanted={walk.wanted}
        />
        <Column title="Meaning search" dot="bg-second" items={walk.meaning} wanted={walk.wanted} />
        <Column
          title={`Merged, k = ${String(K)}`}
          dot="bg-accent"
          items={fused}
          wanted={walk.wanted}
        />
      </div>
      <p aria-live="polite" className="max-w-[66ch] font-reading text-[17px] leading-relaxed">
        {walk.caption}
      </p>
    </section>
  );
}
