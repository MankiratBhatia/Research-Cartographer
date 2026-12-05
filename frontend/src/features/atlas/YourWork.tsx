import { HardDrive } from "lucide-react";
import { Link } from "react-router";
import type { TopicSummary } from "../../api/types";
import type { RecentEntry } from "../../lib/recent";
import { EMPTY_PARAMS, workspaceHref } from "../workspace/workspaceUrl";

const lessons = (n: number) => `${String(n)} ${n === 1 ? "lesson" : "lessons"} marked done`;

/**
 * What this browser remembers: the landscapes opened most recently and the lessons marked done.
 * Nothing here leaves the browser; an entry for a landscape that is no longer stored is left out.
 */
export function YourWork({
  topics,
  recent,
  progress,
  persisted,
}: {
  topics: readonly TopicSummary[];
  recent: readonly RecentEntry[];
  /** Lessons marked done, by slug (stored landscapes only). */
  progress: ReadonlyMap<string, number>;
  /** False when the browser refuses storage: then nothing outlives this visit. */
  persisted: boolean;
}) {
  const bySlug = new Map(topics.map((t) => [t.slug, t]));
  const opened = recent.flatMap((e) => {
    const t = bySlug.get(e.slug);
    return t === undefined ? [] : [t];
  });
  const learning = topics.filter((t) => (progress.get(t.slug) ?? 0) > 0);
  return (
    <section aria-labelledby="work-title" className="grid gap-4">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h2 id="work-title" className="font-display text-2xl font-semibold">
          Your work
        </h2>
        <p className="flex items-center gap-1.5 text-[13px] text-muted">
          <HardDrive size={14} aria-hidden="true" />
          {persisted
            ? "Kept in this browser only; nothing leaves it."
            : "This browser would not save it, so it lasts for this visit only."}
        </p>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="grid content-start gap-2 rounded-card border border-line bg-surface p-4">
          <h3 className="font-semibold">Recently opened</h3>
          {opened.length === 0 ? (
            <p className="text-[14px] text-muted">The landscapes you open appear here.</p>
          ) : (
            <ul className="grid gap-1.5 text-[14px]">
              {opened.map((t) => (
                <li key={t.slug}>
                  <Link to={workspaceHref(t.slug, "learn", EMPTY_PARAMS)}>{t.topic}</Link>
                </li>
              ))}
            </ul>
          )}
        </div>
        <div className="grid content-start gap-2 rounded-card border border-line bg-surface p-4">
          <h3 className="font-semibold">Learning</h3>
          {learning.length === 0 ? (
            <p className="text-[14px] text-muted">
              Mark a lesson done in a course and your progress appears here.
            </p>
          ) : (
            <ul className="grid gap-1.5 text-[14px]">
              {learning.map((t) => (
                <li key={t.slug} className="flex flex-wrap gap-x-2">
                  <Link to={workspaceHref(t.slug, "learn", EMPTY_PARAMS)}>{t.topic}</Link>
                  <span className="text-muted">{lessons(progress.get(t.slug) ?? 0)}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </section>
  );
}
