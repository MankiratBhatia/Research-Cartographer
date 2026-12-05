import { ExternalLink } from "lucide-react";
import type { SentenceEvidence } from "../../api/types";
import { ContentBlock } from "../../design/ContentBlock";
import { Button } from "../../design/primitives";
import { arxivUrl } from "../workspace/workspaceUrl";

/**
 * One evidence sentence (Research): quoted exactly as stored, with its paper, year, whether the
 * paper is on this map, and two ways to read further: the paper in the Inspector (abstract, the
 * sentence highlighted) and its arXiv page, linked from the validated id only.
 */
export function QuoteCard({
  evidence,
  onOpen,
}: {
  evidence: SentenceEvidence;
  onOpen: (evidence: SentenceEvidence) => void;
}) {
  const url = arxivUrl(evidence.paper_id);
  return (
    <ContentBlock kind="research" as="li">
      <figure className="m-0 grid gap-2">
        <blockquote className="m-0 text-[15px] leading-relaxed text-ink">
          {evidence.text}
        </blockquote>
        <figcaption className="grid gap-1.5 text-[13px] text-muted">
          <span className="text-ink">{evidence.title}</span>
          <span>
            {evidence.year ?? "Year not stated"} ·{" "}
            {evidence.on_map ? "On the map" : "Stored, not on the map"} · arXiv:{evidence.paper_id}
          </span>
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <Button
              size="sm"
              aria-label={`Open the paper: ${evidence.title}`}
              onClick={() => {
                onOpen(evidence);
              }}
            >
              Open the paper
            </Button>
            {url !== null && (
              <a
                href={url}
                target="_blank"
                rel="noopener noreferrer"
                aria-label={`arXiv page, ${evidence.title} (opens in a new tab)`}
                className="inline-flex items-center gap-1 text-accent"
              >
                arXiv page
                <ExternalLink size={12} aria-hidden="true" />
              </a>
            )}
          </span>
        </figcaption>
      </figure>
    </ContentBlock>
  );
}
