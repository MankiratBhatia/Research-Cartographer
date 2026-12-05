import { useQuery } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { useEffect, useRef } from "react";
import { courseQuery, paperQuery } from "../../api/queries";
import type { PaperDetail } from "../../api/types";
import { Failure } from "../../components/ui/Failure";
import { Eyebrow } from "../../design/primitives";
import { quotedInCourse, slicePoints } from "./quotes";
import { arxivUrl, type Span } from "./workspaceUrl";

const AUTHORS_SHOWN = 3;

function authors(list: readonly string[]): string {
  if (list.length === 0) return "Authors not stated";
  const shown = list.slice(0, AUTHORS_SHOWN).join(", ");
  const more = list.length - AUTHORS_SHOWN;
  return more > 0 ? `${shown} and ${String(more)} more` : shown;
}

/**
 * The Inspector's paper evidence (R5.2's part of R5.4's paper tabs): year and authors, the
 * abstract exactly as stored, and, when a quote card opened it, the quoted sentence marked in
 * place. Everything is React text; the arXiv link is built from the validated id.
 */
export function PaperEvidence({
  slug,
  arxivId,
  span,
}: {
  slug: string;
  arxivId: string;
  span: Span | null;
}) {
  const detail = useQuery(paperQuery(arxivId));
  const course = useQuery({ ...courseQuery(slug), enabled: span !== null });
  const mark = useRef<HTMLElement>(null);
  const data: PaperDetail | undefined = detail.data;
  const abstract = data?.paper.abstract ?? "";
  const confirmed =
    span !== null &&
    course.data !== undefined &&
    quotedInCourse(course.data, arxivId, span, abstract);

  useEffect(() => {
    // jsdom has no scrollIntoView; browsers bring the quoted sentence into view.
    mark.current?.scrollIntoView?.({ block: "nearest" });
  }, [confirmed, arxivId, span?.start, span?.end]);

  if (data === undefined) {
    return detail.error !== null && !detail.isPending ? (
      <Failure error={detail.error} onRetry={() => void detail.refetch()} />
    ) : (
      <p role="status" className="text-sm text-muted">
        Loading the paper…
      </p>
    );
  }

  const url = arxivUrl(data.paper.id);
  return (
    <div className="grid gap-3 text-sm">
      <p className="text-muted">
        {data.paper.year ?? "Year not stated"} · {authors(data.paper.authors)}
      </p>
      <section aria-labelledby="paper-evidence" className="grid gap-2">
        <Eyebrow id="paper-evidence">Evidence: the abstract</Eyebrow>
        {span !== null && course.data !== undefined && !confirmed && (
          <p className="text-muted">
            The address names a sentence the course does not quote, so nothing is highlighted.
          </p>
        )}
        {confirmed && (
          <p className="text-muted">The highlighted sentence is the one the course quotes.</p>
        )}
        <p className="leading-relaxed [overflow-wrap:anywhere] text-ink">
          {confirmed ? (
            <>
              {slicePoints(abstract, 0, span.start)}
              <mark
                ref={mark}
                className="rounded-[2px] bg-nova-soft px-0.5 text-ink underline decoration-nova decoration-2 underline-offset-2"
              >
                {slicePoints(abstract, span.start, span.end)}
              </mark>
              {slicePoints(abstract, span.end)}
            </>
          ) : (
            abstract
          )}
        </p>
      </section>
      {url !== null && (
        <p>
          <a
            href={url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1 text-accent"
          >
            arXiv page (opens in a new tab)
            <ExternalLink size={12} aria-hidden="true" />
          </a>
        </p>
      )}
    </div>
  );
}
