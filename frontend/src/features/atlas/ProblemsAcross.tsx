import { Link } from "react-router";
import type { TopicSummary } from "../../api/types";
import type { ProblemAcross } from "../../data/atlasModel";
import { ContentBlock } from "../../design/ContentBlock";
import { EMPTY_PARAMS, isArxivId, workspaceHref } from "../workspace/workspaceUrl";

const papers = (n: number) => `${String(n)} ${n === 1 ? "paper" : "papers"}`;

const CHIP =
  "inline-flex min-h-[26px] items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[13px] text-ink no-underline";

/**
 * Open problems from every stored map: limitations the papers state about themselves, each the
 * representative member's words exactly as its abstract has them (Research). The filter is a
 * link per landscape, so it is part of the address.
 */
export function ProblemsAcross({
  topics,
  problems,
  filter,
  hrefFor,
  pending,
}: {
  topics: readonly TopicSummary[];
  problems: readonly ProblemAcross[];
  filter: string | null;
  hrefFor: (slug: string | null) => string;
  pending: boolean;
}) {
  const shown = filter === null ? problems : problems.filter((p) => p.slug === filter);
  const count = (slug: string) => problems.filter((p) => p.slug === slug).length;
  return (
    <section aria-labelledby="problems-title" className="grid gap-4">
      <div className="grid gap-2">
        <h2 id="problems-title" className="font-display text-2xl font-semibold">
          What the papers say they cannot do
        </h2>
        <p className="max-w-[70ch] text-[14px] text-muted">
          Limitations stated in the abstracts, grouped by similarity within each landscape. Each is
          a quote from one paper, not a judgement about the field.
        </p>
      </div>
      <nav aria-label="Show open problems from" className="flex flex-wrap gap-2">
        <Link
          to={hrefFor(null)}
          replace
          preventScrollReset
          aria-current={filter === null ? "true" : undefined}
          className={`${CHIP} ${filter === null ? "border-accent bg-accent-soft" : "border-line bg-surface hover:bg-tone-2"}`}
        >
          All <span className="text-muted tabular-nums">{problems.length}</span>
        </Link>
        {topics.map((t) => (
          <Link
            key={t.slug}
            to={hrefFor(t.slug)}
            replace
            preventScrollReset
            aria-current={filter === t.slug ? "true" : undefined}
            className={`${CHIP} ${filter === t.slug ? "border-accent bg-accent-soft" : "border-line bg-surface hover:bg-tone-2"}`}
          >
            {t.topic} <span className="text-muted tabular-nums">{count(t.slug)}</span>
          </Link>
        ))}
      </nav>
      {pending && problems.length === 0 && (
        <p role="status" className="text-sm text-muted">
          Loading open problems…
        </p>
      )}
      {!pending && shown.length === 0 && (
        <p className="text-sm text-muted">No open problems are stored for this choice.</p>
      )}
      {shown.length > 0 && (
        <ol className="grid items-start gap-3 md:grid-cols-2">
          {shown.map((p) => (
            <ContentBlock key={`${p.slug}:${String(p.rank)}`} kind="research" as="li">
              <figure className="m-0 grid gap-2">
                <blockquote className="m-0 text-[15px] leading-relaxed text-ink">
                  {p.quote}
                </blockquote>
                <figcaption className="flex flex-wrap gap-x-3 gap-y-1 text-[13px] text-muted">
                  <Link to={workspaceHref(p.slug, "problems", EMPTY_PARAMS)}>{p.topic}</Link>
                  {isArxivId(p.paperId) && (
                    <Link
                      to={workspaceHref(p.slug, "problems", { ...EMPTY_PARAMS, paper: p.paperId })}
                      className="font-mono"
                      aria-label={`arXiv:${p.paperId}, open the paper in ${p.topic}`}
                    >
                      arXiv:{p.paperId}
                    </Link>
                  )}
                  <span>
                    Problem {p.rank} · {papers(p.frequency)}
                  </span>
                </figcaption>
              </figure>
            </ContentBlock>
          ))}
        </ol>
      )}
    </section>
  );
}
