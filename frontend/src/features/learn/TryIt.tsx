import { ExternalLink } from "lucide-react";
import { useId, useState } from "react";
import type { TryHit, TryIt as TryItData } from "../../api/types";
import { LabelTag } from "../../design/ContentBlock";
import { arxivUrl } from "../workspace/workspaceUrl";

type Column = "keyword" | "meaning" | "both";
const COLUMNS: { key: Column; name: string; dot: string }[] = [
  { key: "keyword", name: "Keyword", dot: "bg-first" },
  { key: "meaning", name: "Meaning", dot: "bg-second" },
  { key: "both", name: "Both", dot: "bg-accent" },
];

function source(inKeyword: boolean, inMeaning: boolean, top: number): string {
  if (inKeyword && inMeaning) return `in both top ${String(top)}s`;
  if (inKeyword) return `keyword top ${String(top)} only`;
  if (inMeaning) return `meaning top ${String(top)} only`;
  return "lower in both lists, lifted by the merge";
}

function Hit({
  hit,
  rank,
  keyword,
  meaning,
  top,
}: {
  hit: TryHit;
  rank: number;
  keyword: ReadonlySet<string>;
  meaning: ReadonlySet<string>;
  top: number;
}) {
  const url = arxivUrl(hit.paper_id);
  const inK = keyword.has(hit.paper_id);
  const inM = meaning.has(hit.paper_id);
  return (
    <li
      className={`grid gap-1.5 rounded-card border bg-surface px-3 py-2.5 text-[14px] leading-snug ${
        inK && inM ? "border-accent" : "border-line-2"
      }`}
    >
      <span className="[overflow-wrap:anywhere]">
        {rank}. {hit.title}
      </span>
      <span className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[13px] text-muted">
        {url !== null ? (
          <a
            href={url}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={`${hit.paper_id}, arXiv page of ${hit.title} (opens in a new tab)`}
            className="inline-flex items-center gap-1 font-mono"
          >
            {hit.paper_id}
            <ExternalLink size={12} aria-hidden="true" />
          </a>
        ) : (
          <span className="font-mono">{hit.paper_id}</span>
        )}
        <span>{hit.year ?? "Year not stated"}</span>
        <span className="inline-flex items-center gap-1">
          {inK && <span aria-hidden="true" className="size-2 rounded-full bg-first" />}
          {inM && <span aria-hidden="true" className="size-2 rounded-full bg-second" />}
          {source(inK, inM, top)}
        </span>
      </span>
    </li>
  );
}

/**
 * Try it on this course's papers (L1): the lesson's fixed questions, run by NOVARA through
 * keyword search, meaning search and both, over the course's abstracts when the course was
 * built. A demonstration of how the searches differ, never a claim about which is better.
 * On a phone one list shows at a time (tabs); wider, the three sit side by side.
 */
export function TryIt({ data }: { data: TryItData }) {
  const id = useId();
  const [index, setIndex] = useState(0);
  const [column, setColumn] = useState<Column>("both");
  const query = data.queries[index] ?? data.queries[0];
  if (query === undefined) return null;
  const keyword = new Set(query.keyword.map((h) => h.paper_id));
  const meaning = new Set(query.meaning.map((h) => h.paper_id));

  return (
    <section aria-labelledby={`${id}-h`} className="grid gap-3">
      <h4 id={`${id}-h`} className="text-[24px] leading-tight font-normal">
        Try it on this course&rsquo;s papers
      </h4>
      <p className="flex flex-wrap gap-1.5">
        <LabelTag kind="app" />
      </p>
      <p className="max-w-[66ch] font-reading text-[18px] leading-relaxed">
        The same searches, run over the abstracts of this course. Pick a question.
      </p>
      <div role="radiogroup" aria-label="Question" className="flex flex-wrap gap-2">
        {data.queries.map((q, i) => (
          <button
            key={q.query}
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
              const next = (i + step + data.queries.length) % data.queries.length;
              setIndex(next);
              const group = event.currentTarget.parentElement;
              (group?.children[next] as HTMLElement | undefined)?.focus();
            }}
            className="cursor-pointer rounded-full border border-line bg-surface px-3.5 py-1.5 text-left text-[14px] hover:border-muted aria-checked:border-accent aria-checked:bg-accent-soft"
          >
            {q.query}
          </button>
        ))}
      </div>
      <p role="status" className="text-[15px] text-muted">
        Keyword and meaning search share{" "}
        <span className="font-medium text-ink">
          {query.shared} of their top {data.top}
        </span>{" "}
        papers for this question.
      </p>

      <div
        role="tablist"
        aria-label="Search"
        className="inline-flex w-fit gap-1 rounded-card border border-line bg-surface p-0.5 sm:hidden"
      >
        {COLUMNS.map((c) => (
          <button
            key={c.key}
            type="button"
            role="tab"
            id={`${id}-tab-${c.key}`}
            aria-selected={column === c.key}
            aria-controls={`${id}-panel-${c.key}`}
            onClick={() => {
              setColumn(c.key);
            }}
            className="cursor-pointer rounded-control px-3 py-1.5 text-[14px] aria-selected:bg-ink aria-selected:font-medium aria-selected:text-bg"
          >
            {c.name}
          </button>
        ))}
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        {COLUMNS.map((c) => (
          <div
            key={c.key}
            id={`${id}-panel-${c.key}`}
            aria-label={`${c.name}: top ${String(data.top)}`}
            role="group"
            className={`min-w-0 content-start gap-2 ${column === c.key ? "grid" : "hidden sm:grid"}`}
          >
            <p className="hidden items-center gap-2 text-[14px] font-medium sm:flex">
              <span aria-hidden="true" className={`size-2.5 rounded-full ${c.dot}`} />
              {c.name}
              <span className="font-normal text-muted">
                {c.key === "keyword"
                  ? "BM25"
                  : c.key === "meaning"
                    ? "embeddings"
                    : `rank fusion, k = ${String(data.rrf_k)}`}
              </span>
            </p>
            <ol className="grid gap-1.5">
              {query[c.key].map((hit, i) => (
                <Hit
                  key={hit.paper_id}
                  hit={hit}
                  rank={i + 1}
                  keyword={keyword}
                  meaning={meaning}
                  top={data.top}
                />
              ))}
            </ol>
          </div>
        ))}
      </div>
      <p className="max-w-[72ch] text-[13px] leading-relaxed text-muted">
        Computed by NOVARA when this course was built, over the title and abstract of each of its{" "}
        {data.papers} papers that have an abstract: BM25 (k1 {data.bm25_k1}, b {data.bm25_b}),{" "}
        {data.embedding_model} embeddings, and reciprocal rank fusion (k = {data.rrf_k}). This shows
        how the searches differ; it does not show which is better, because no one has judged which
        papers are relevant to each question.
      </p>
    </section>
  );
}
