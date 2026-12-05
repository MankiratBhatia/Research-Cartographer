import { ArrowLeft, ArrowRight, Check, Map as MapIcon } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link } from "react-router";
import type { Lesson, Level, SentenceEvidence } from "../../api/types";
import {
  LEVEL_NAMES,
  LEVELS,
  isReady,
  levelOf,
  prerequisites,
  type CourseModel,
} from "../../data/courseModel";
import { buttonClass } from "../../design/classes";
import { ContentBlock } from "../../design/ContentBlock";
import { Button, Eyebrow } from "../../design/primitives";
import { CheckQuestion } from "./CheckQuestion";
import { QuoteCard } from "./QuoteCard";

/**
 * One lesson at one level (R4 section 1, decision R4-3): the primer's background and examples
 * first, each under its label, then "What the papers say": the selected sentences themselves,
 * quoted exactly, each with its paper. A level the papers do not cover says so as a Gap block
 * and is never filled in. B0 writes no connecting sentences; B1 would add them in this layout.
 */
export function LessonView({
  model,
  lesson,
  level,
  done,
  onToggleDone,
  hrefFor,
  mapHref,
  onOpenQuote,
}: {
  model: CourseModel;
  lesson: Lesson;
  level: Level;
  done: ReadonlySet<string>;
  onToggleDone: () => void;
  hrefFor: (lessonId: string, level: Level) => string;
  mapHref: string;
  onOpenQuote: (evidence: SentenceEvidence) => void;
}) {
  const number = model.number.get(lesson.id) ?? 0;
  const total = model.lessons.length;
  const previous = model.lessons[number - 2];
  const next = model.lessons[number];
  const needs = prerequisites(model, lesson);
  const shown = levelOf(lesson, level);
  const isDone = done.has(lesson.id);

  // A new lesson moves focus to its title (not on first render), so keyboard and screen-reader
  // users land where the content changed.
  // The previous lesson id, not a first-render flag, so a repeated effect run changes nothing.
  const heading = useRef<HTMLHeadingElement>(null);
  const previousId = useRef(lesson.id);
  useEffect(() => {
    if (previousId.current === lesson.id) return;
    previousId.current = lesson.id;
    heading.current?.focus();
  }, [lesson.id]);

  return (
    <article aria-labelledby="lesson-title" className="grid min-w-0 content-start gap-5">
      <header className="grid gap-1.5">
        <Eyebrow>
          Lesson {number} of {total}
        </Eyebrow>
        <h3
          id="lesson-title"
          ref={heading}
          tabIndex={-1}
          className="text-2xl leading-tight font-semibold outline-none [overflow-wrap:anywhere]"
        >
          {lesson.title}
        </h3>
        <p className="text-muted">{lesson.short}</p>
        {needs.length > 0 && (
          <p className="text-sm">
            Builds on{" "}
            {needs.map((need, i) => (
              <span key={need.id}>
                {i > 0 && ", "}
                <Link to={hrefFor(need.id, level)} className="text-accent underline">
                  {need.title}
                </Link>
              </span>
            ))}
            {!isReady(lesson, done) && (
              <span className="text-muted">. Not marked done yet; you can read on anyway.</span>
            )}
          </p>
        )}
      </header>

      <div role="group" aria-label="Reading level" className="flex flex-wrap gap-1.5">
        {LEVELS.map((l) => (
          <Link
            key={l}
            to={hrefFor(lesson.id, l)}
            aria-current={l === level ? "true" : undefined}
            className={`rounded-full border px-3 py-1 text-[13px] no-underline ${
              l === level
                ? "border-accent bg-accent-soft text-ink"
                : "border-line bg-surface text-ink hover:bg-tone-2"
            }`}
          >
            {LEVEL_NAMES[l]}
          </Link>
        ))}
      </div>

      {shown === null ? (
        <p className="text-muted">This lesson has no content at any level.</p>
      ) : (
        <>
          {shown.fellBack && (
            <p className="text-sm text-muted">
              This lesson has no {LEVEL_NAMES[level].toLowerCase()} level; the{" "}
              {LEVEL_NAMES[shown.content.level].toLowerCase()} level is shown.
            </p>
          )}

          {shown.content.background.length > 0 && (
            <section aria-label="Background" className="grid gap-2.5">
              {shown.content.background.map((block, i) => (
                <ContentBlock key={i} kind={block.kind}>
                  <p className="leading-relaxed">{block.text}</p>
                </ContentBlock>
              ))}
            </section>
          )}

          <section aria-labelledby="papers-title" className="grid gap-2.5">
            <h4 id="papers-title" className="text-lg font-semibold">
              What the papers say
            </h4>
            {!lesson.searched ? (
              <p className="text-sm text-muted">
                This lesson is background only: it does not search the stored papers.
              </p>
            ) : (
              <>
                {shown.content.evidence.length > 0 && (
                  <ol className="grid gap-2.5">
                    {shown.content.evidence.map((evidence) => (
                      <QuoteCard
                        key={`${evidence.paper_id}:${String(evidence.char_start)}`}
                        evidence={evidence}
                        onOpen={onOpenQuote}
                      />
                    ))}
                  </ol>
                )}
                {shown.content.gap && (
                  <ContentBlock kind="gap">
                    <p>The stored papers do not cover this level.</p>
                    {lesson.gap_note !== null && <p className="mt-1">{lesson.gap_note}</p>}
                  </ContentBlock>
                )}
              </>
            )}
          </section>
        </>
      )}

      {lesson.check !== null && <CheckQuestion key={lesson.id} check={lesson.check} />}

      <footer className="grid gap-3 border-t border-line pt-4">
        <p>
          {/* A toggle keeps one name; its state is aria-pressed (and the filled style). */}
          <Button
            aria-pressed={isDone}
            variant={isDone ? "primary" : "secondary"}
            onClick={onToggleDone}
          >
            <Check size={15} aria-hidden="true" />
            Lesson done
          </Button>
        </p>
        <nav aria-label="Lesson by lesson" className="flex flex-wrap gap-2">
          {previous !== undefined && (
            <Link to={hrefFor(previous.id, level)} className={buttonClass("ghost")}>
              <ArrowLeft size={15} aria-hidden="true" />
              <span>
                <span className="sr-only">Previous lesson: </span>
                {previous.title}
              </span>
            </Link>
          )}
          {next !== undefined && (
            <Link to={hrefFor(next.id, level)} className={buttonClass("primary")}>
              <span>
                <span className="sr-only">Next lesson: </span>
                {next.title}
              </span>
              <ArrowRight size={15} aria-hidden="true" />
            </Link>
          )}
          <Link to={mapHref} className={buttonClass("secondary")}>
            <MapIcon size={15} aria-hidden="true" />
            Continue in the map
          </Link>
        </nav>
      </footer>
    </article>
  );
}
