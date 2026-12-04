import type { ReactNode } from "react";
import { CONTENT_LABELS, CONTENT_ORDER, type ContentKind } from "./labels";

/** Border, ground and label colour per kind. Static class names, so Tailwind sees them. */
const STYLE: Record<ContentKind, { block: string; name: string; key: string }> = {
  research: {
    block: "border-l-lab-research bg-raised border border-line",
    name: "text-lab-research",
    key: "border-l-lab-research",
  },
  general: {
    block: "border-l-lab-general border border-dashed border-line bg-transparent",
    name: "text-lab-general",
    key: "border-l-lab-general",
  },
  example: {
    block: "border-l-lab-example bg-nova-soft border border-transparent",
    name: "text-lab-example",
    key: "border-l-lab-example",
  },
  app: {
    block: "border-l-lab-app bg-tone border border-transparent",
    name: "text-lab-app",
    key: "border-l-lab-app",
  },
  gap: {
    block: "border-l-lab-gap bg-warn-soft border border-transparent",
    name: "text-lab-gap",
    key: "border-l-lab-gap",
  },
};

/** The label's name as a small caps tag, in the label's colour. */
export function ContentName({ kind }: { kind: ContentKind }) {
  return (
    <span
      className={`text-[11px] leading-tight font-semibold tracking-[0.06em] uppercase ${STYLE[kind].name}`}
    >
      {CONTENT_LABELS[kind].name}
    </span>
  );
}

/**
 * One labelled block of teaching content. The label is the block's first text, so a screen
 * reader reaches "Example" or "Gap" before the content, as a sighted reader sees it.
 * Children are rendered as given; callers pass API text as React text only.
 */
export function ContentBlock({
  kind,
  children,
  as: Tag = "section",
}: {
  kind: ContentKind;
  children: ReactNode;
  as?: "section" | "div" | "li";
}) {
  return (
    <Tag
      data-kind={kind}
      className={`grid min-w-0 gap-1.5 rounded-r-card border-l-[3px] px-3.5 py-2.5 ${STYLE[kind].block}`}
    >
      <ContentName kind={kind} />
      <div className="min-w-0 [overflow-wrap:anywhere]">{children}</div>
    </Tag>
  );
}

/** The five labels with their meanings, for a legend. `counts` adds a number to each shown. */
export function ContentLegend({
  kinds = CONTENT_ORDER,
  counts,
}: {
  kinds?: readonly ContentKind[];
  counts?: Partial<Record<ContentKind, number>>;
}) {
  return (
    <ul aria-label="What the labels mean" className="flex flex-wrap gap-x-4 gap-y-2 text-[13px]">
      {kinds.map((kind) => (
        <li key={kind} className={`grid gap-0.5 border-l-[3px] pl-2 ${STYLE[kind].key}`}>
          <span className="flex items-baseline gap-1.5">
            <ContentName kind={kind} />
            {counts?.[kind] !== undefined && (
              <span className="text-muted tabular-nums">{counts[kind]}</span>
            )}
          </span>
          <span className="max-w-[34ch] text-muted">{CONTENT_LABELS[kind].meaning}</span>
        </li>
      ))}
    </ul>
  );
}
