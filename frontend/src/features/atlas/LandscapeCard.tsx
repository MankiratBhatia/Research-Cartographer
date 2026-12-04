import { Link } from "react-router";
import type { TopicSummary } from "../../api/types";
import { DEFAULT_LENS, EMPTY_PARAMS, workspaceHref } from "../workspace/workspaceUrl";

const DATE = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeZone: "UTC" });

function generatedOn(iso: string): string | null {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? null : DATE.format(date);
}

/**
 * One stored landscape, from `/api/topics` only: its topic, paper count, version and date. The
 * whole card is the link (the heading's link stretches over it), so there is one tab stop.
 */
export function LandscapeCard({ topic }: { topic: TopicSummary }) {
  const date = generatedOn(topic.generated_at);
  return (
    <li className="relative grid content-start gap-2 rounded-card border border-line bg-surface p-5 transition-colors focus-within:border-accent hover:border-accent">
      <h3 className="text-lg font-semibold">
        <Link
          to={workspaceHref(topic.slug, DEFAULT_LENS, EMPTY_PARAMS)}
          className="no-underline after:absolute after:inset-0 after:content-['']"
        >
          {topic.topic}
        </Link>
      </h3>
      <p className="font-mono text-[12.5px] text-muted tabular-nums">
        {topic.paper_count} papers · version {topic.version}
      </p>
      {date !== null && (
        <p className="text-[13px] text-muted">
          Generated <time dateTime={topic.generated_at}>{date}</time>
        </p>
      )}
    </li>
  );
}
