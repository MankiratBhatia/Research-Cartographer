import { ExternalLink } from "lucide-react";
import type { SentenceEvidence } from "../../api/types";
import { ContentBlock } from "../../design/ContentBlock";
import { Button } from "../../design/primitives";
import { arxivUrl } from "../workspace/workspaceUrl";

/** Decimals, percentages and "@10"-style cut-offs: the numbers a result sentence reports. */
const NUMBER = /\d+\.\d+%?|\d+%|@\d+/g;

/**
 * The sentence with its numbers set apart, so a reader sees what was measured. The text is
 * unchanged: only spans are added, so the quote's text content equals the stored sentence.
 */
export function NumberedText({ text }: { text: string }) {
  const parts: (string | { n: string; at: number })[] = [];
  let last = 0;
  for (const match of text.matchAll(NUMBER)) {
    const at = match.index;
    parts.push(text.slice(last, at), { n: match[0], at });
    last = at + match[0].length;
  }
  parts.push(text.slice(last));
  return parts.map((part, i) =>
    typeof part === "string" ? (
      part
    ) : (
      <span
        key={`${String(part.at)}-${String(i)}`}
        className="rounded-mark bg-nova-soft px-1 font-mono text-[0.84em]"
      >
        {part.n}
      </span>
    ),
  );
}

/**
 * One evidence sentence (Research): quoted exactly as stored, with its paper, year, whether the
 * paper is on this map, and two ways to read further: the sentence in its abstract (the
 * Inspector, the sentence highlighted) and the arXiv page, linked from the validated id only.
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
        <blockquote className="m-0 font-reading text-[18px] leading-relaxed text-ink">
          <NumberedText text={evidence.text} />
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
              aria-label={`Read it in its abstract: ${evidence.title}`}
              onClick={() => {
                onOpen(evidence);
              }}
            >
              Read it in its abstract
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
