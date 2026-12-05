import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { courseQuery } from "../../api/queries";
import type { Level, SentenceEvidence } from "../../api/types";
import { Failure } from "../../components/ui/Failure";
import { buildCourseModel, nextLesson, progress } from "../../data/courseModel";
import { ContentLegend } from "../../design/ContentBlock";
import { useMediaQuery } from "../../lib/useMediaQuery";
import type { Lens, Selection, WorkspaceParams } from "../workspace/workspaceUrl";
import { LessonPath } from "./LessonPath";
import { LessonView } from "./LessonView";
import { useLessonProgress } from "./progress";

/** Two columns (path beside the lesson) only where the lesson keeps a comfortable measure. */
const TWO_COLUMNS = "(min-width: 1280px)";
const TWO_COLUMNS_WITH_INSPECTOR = "(min-width: 1440px)";

/**
 * The Learn lens (R5.2): the topic's concept course (B0), lesson by lesson, at three levels.
 * The course notice (how the course was made, AI-drafted primer, review state) is always shown.
 * The open lesson and level live in the URL (`?lesson=…&level=…`); without a lesson, the
 * course opens where the reader left off (the first lesson not marked done whose prerequisites
 * are), fixed for the visit so marking a lesson done never moves the page.
 */
export function LearnLens({
  slug,
  params,
  href,
  selection,
  select,
}: {
  slug: string;
  params: WorkspaceParams;
  href: (patch?: Partial<WorkspaceParams>, lens?: Lens) => string;
  selection: Selection | null;
  select: (selection: Selection) => void;
}) {
  const course = useQuery(courseQuery(slug));
  const model = useMemo(
    () => (course.data === undefined ? undefined : buildCourseModel(course.data)),
    [course.data],
  );
  const { done, toggle, persisted } = useLessonProgress(slug);
  const twoColumns = useMediaQuery(TWO_COLUMNS);
  const roomy = useMediaQuery(TWO_COLUMNS_WITH_INSPECTOR);
  // undefined until the course arrives; then fixed for the visit.
  const [start, setStart] = useState<string | null | undefined>(undefined);

  if (model === undefined) {
    return course.error !== null && !course.isPending ? (
      <Failure error={course.error} onRetry={() => void course.refetch()} />
    ) : (
      <p role="status" className="text-muted">
        Loading the course…
      </p>
    );
  }

  // Where the course opens: the next lesson to read, else (every lesson done) the first one.
  const opening =
    start === undefined ? (nextLesson(model, done)?.id ?? model.lessons[0]?.id ?? null) : start;
  if (start === undefined) setStart(opening);
  const requested = params.lesson === null ? undefined : model.lessonById.get(params.lesson);
  const lesson =
    requested ?? (opening === null ? undefined : model.lessonById.get(opening)) ?? model.lessons[0];
  if (lesson === undefined) {
    // An empty course: B0 refuses to build one, so this is only a guard.
    return <p className="text-muted">This course has no lessons.</p>;
  }
  // The course follows the topic's current landscape; an older version's map can differ.
  const otherVersion =
    params.version !== null &&
    model.course.landscape_version !== null &&
    params.version !== model.course.landscape_version;
  const level: Level = params.level ?? "beginner";
  const counted = progress(model, done);
  const lessonHref = (lessonId: string, l: Level = level) =>
    href({ lesson: lessonId, level: l === "beginner" ? null : l });
  const side = twoColumns && (selection === null || roomy);

  const path = (
    <LessonPath model={model} open={lesson} done={done} hrefFor={(id) => lessonHref(id)} />
  );

  return (
    <div className="grid min-w-0 gap-5">
      <div className="grid gap-3">
        <p
          role="note"
          aria-label="About this course"
          className="max-w-3xl rounded-card border border-line bg-surface px-4 py-3 text-sm leading-relaxed"
        >
          <span className="font-semibold">{model.course.title}. </span>
          {model.course.notice}
        </p>
        {otherVersion && (
          <p className="max-w-3xl text-sm text-muted">
            This course was built with version {model.course.landscape_version} of the landscape;
            &ldquo;On the map&rdquo; on its quotes refers to that version, not the one requested.
          </p>
        )}
        <p className="text-sm text-muted">
          {counted.done} of {counted.total} lessons marked done ·{" "}
          {persisted
            ? "saved in this browser only"
            : "this browser would not save it, so it lasts for this visit only"}
        </p>
        <details className="text-sm">
          <summary className="cursor-pointer text-accent">What the labels mean</summary>
          <div className="pt-2">
            <ContentLegend />
          </div>
        </details>
      </div>

      <div className={`grid min-w-0 gap-6 ${side ? "grid-cols-[15rem_minmax(0,1fr)]" : ""}`}>
        {side ? (
          <div className="min-w-0">{path}</div>
        ) : (
          <details className="rounded-card border border-line bg-surface px-3 py-2">
            <summary className="cursor-pointer text-sm font-medium">
              All lessons ({counted.done} of {counted.total} done)
            </summary>
            <div className="pt-2">{path}</div>
          </details>
        )}
        <LessonView
          model={model}
          lesson={lesson}
          level={level}
          done={done}
          onToggleDone={() => {
            toggle(lesson.id);
          }}
          hrefFor={lessonHref}
          mapHref={href({}, "map")}
          onOpenQuote={(evidence: SentenceEvidence) => {
            select({
              kind: "paper",
              arxivId: evidence.paper_id,
              span: { start: evidence.char_start, end: evidence.char_end },
            });
          }}
        />
      </div>
    </div>
  );
}
