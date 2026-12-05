import { ArrowLeft, ArrowRight, Check, Map as MapIcon } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link } from "react-router";
import type { Lesson, Level, SentenceEvidence } from "../../api/types";
import {
  LEVEL_NAMES,
  LEVELS,
  groupByRole,
  isReady,
  levelOf,
  prerequisites,
  type CourseModel,
} from "../../data/courseModel";
import { buttonClass } from "../../design/classes";
import { ContentBlock, LabelTag } from "../../design/ContentBlock";
import { Button } from "../../design/primitives";
import { CheckQuestion } from "./CheckQuestion";
import { FlowDiagram } from "./FlowDiagram";
import { MODELS } from "./models";
import { MODEL_TITLES } from "./models/data";
import { QuoteCard } from "./QuoteCard";
import { TryIt } from "./TryIt";

/**
 * One lesson at one level (R4-3; page layout L1, approved 2026-12-05): the idea and the
 * explanation for the level, the primer's background and examples, the diagram, the lesson's
 * interactive examples, "Try it on this course's papers", then "What the papers say": the
 * level's sentences quoted exactly, grouped by role, each with its paper. A level the papers do
 * not cover says so as a Gap block and is never filled in. Every section names its source, and
 * the lesson ends with where its text comes from. Nothing here writes connecting sentences about
 * the papers; that is B1's.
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

  const evidence = shown?.content.evidence ?? [];
  const groups = groupByRole(evidence);
  const papersQuoted = new Set(evidence.map((e) => e.paper_id)).size;
  const primer = model.course.primer;
  const coverage = model.course.coverage;
  const hasIdea = shown !== null && (lesson.idea !== null || shown.content.explain.length > 0);
  // [anchor id, heading] of each section shown, for "On this page".
  const contents: [string, string][] = [];
  if (hasIdea) contents.push(["lesson-idea", "The idea"]);
  if (lesson.diagram !== null) contents.push(["lesson-picture", "The idea in a picture"]);
  for (const name of lesson.models) contents.push([`lesson-model-${name}`, MODEL_TITLES[name]]);
  if (lesson.try_it !== null) contents.push(["lesson-try", "Try it on this course’s papers"]);
  if (shown !== null) contents.push(["lesson-papers", "What the papers say"]);
  if (lesson.check !== null) contents.push(["lesson-check", "Check your understanding"]);
  contents.push(["lesson-sources", "Where this lesson’s text comes from"]);

  return (
    <article aria-labelledby="lesson-title" className="grid min-w-0 content-start gap-10">
      <header className="grid gap-3 border-b border-line pb-7">
        <p className="text-[14px] text-muted">
          Lesson {number} of {total} · {lesson.short}
        </p>
        <h3
          id="lesson-title"
          ref={heading}
          tabIndex={-1}
          className="text-[34px] leading-[1.1] font-normal tracking-[-0.015em] outline-none [overflow-wrap:anywhere] sm:text-[44px]"
        >
          {lesson.title}
        </h3>
        {needs.length > 0 && (
          <p className="text-[14px] text-muted">
            Builds on{" "}
            {needs.map((need, i) => (
              <span key={need.id}>
                {i > 0 && (i === needs.length - 1 ? " and " : ", ")}
                <Link to={hrefFor(need.id, level)} className="text-ink underline">
                  {need.title}
                </Link>
              </span>
            ))}
            {!isReady(lesson, done) && <span>. Not marked done yet; you can read on anyway.</span>}
          </p>
        )}
        <div
          role="group"
          aria-label="Reading level"
          className="mt-1 inline-flex w-fit flex-wrap gap-1 rounded-card border border-line bg-surface p-0.5"
        >
          {LEVELS.map((l) => (
            <Link
              key={l}
              to={hrefFor(lesson.id, l)}
              aria-current={l === level ? "true" : undefined}
              className={`rounded-control px-3.5 py-1.5 text-[14px] no-underline ${
                l === level ? "bg-ink font-medium text-bg" : "text-ink hover:bg-tone-2"
              }`}
            >
              {LEVEL_NAMES[l]}
            </Link>
          ))}
        </div>
      </header>

      {/* Only a lesson with the L1 parts is long enough to need it; others render as before. */}
      {contents.length >= 4 && (
        <nav aria-label="On this page" className="grid gap-2">
          <p className="text-[13px] text-muted">On this page</p>
          <ul className="flex flex-wrap gap-x-4 gap-y-1.5 text-[14px]">
            {contents.map(([target, label]) => (
              <li key={target}>
                <a href={`#${target}`}>{label}</a>
              </li>
            ))}
          </ul>
        </nav>
      )}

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

          {(lesson.idea !== null || shown.content.explain.length > 0) && (
            <section id="lesson-idea" aria-label="The idea" className="grid scroll-mt-24 gap-4">
              <p>
                <LabelTag kind="general" />
              </p>
              {lesson.idea !== null && (
                <p className="max-w-[60ch] font-reading text-[21px] leading-[1.45] tracking-[-0.005em] sm:text-[25px]">
                  {lesson.idea}
                </p>
              )}
              {shown.content.explain.length > 0 && (
                <div className="grid max-w-[66ch] gap-3.5 font-reading text-[17.5px] leading-[1.65] sm:text-[18.5px]">
                  {shown.content.explain.map((paragraph, i) => (
                    <p key={i}>{paragraph}</p>
                  ))}
                </div>
              )}
            </section>
          )}

          {shown.content.background.length > 0 && (
            <section aria-label="Background" className="grid gap-2.5">
              {shown.content.background.map((block, i) => (
                <ContentBlock key={i} kind={block.kind}>
                  <p className="max-w-[66ch] font-reading text-[17px] leading-relaxed">
                    {block.text}
                  </p>
                </ContentBlock>
              ))}
            </section>
          )}
        </>
      )}

      {lesson.diagram !== null && (
        <section
          id="lesson-picture"
          aria-labelledby="diagram-title"
          className="grid scroll-mt-24 gap-3"
        >
          <h4 id="diagram-title" className="text-[24px] leading-tight font-normal">
            The idea in a picture
          </h4>
          <p>
            <LabelTag kind="general" />
          </p>
          <FlowDiagram diagram={lesson.diagram} />
        </section>
      )}

      {lesson.models.map((name) => {
        const Model = MODELS[name];
        return (
          <div key={name} id={`lesson-model-${name}`} className="scroll-mt-24">
            <Model />
          </div>
        );
      })}

      {lesson.try_it !== null && (
        <div id="lesson-try" className="scroll-mt-24">
          <TryIt data={lesson.try_it} />
        </div>
      )}

      {shown !== null && (
        <section
          id="lesson-papers"
          aria-labelledby="papers-title"
          className="grid scroll-mt-24 gap-3"
        >
          <h4 id="papers-title" className="text-[24px] leading-tight font-normal">
            What the papers say
          </h4>
          {!lesson.searched ? (
            <p className="text-sm text-muted">
              This lesson is background only: it does not search the stored papers.
            </p>
          ) : (
            <>
              {evidence.length > 0 && (
                <>
                  <p className="max-w-[66ch] text-[15px] text-muted">
                    Sentences from the papers&rsquo; abstracts, exactly as written, grouped by what
                    they do. Open one to read it in its abstract.
                  </p>
                  {groups.map((group) => (
                    <div key={group.role} className="grid gap-2.5 pt-2">
                      <h5 className="flex items-baseline gap-2 text-[16px] font-medium">
                        {group.title}
                        <span className="font-mono text-[13px] font-normal text-muted">
                          {group.quotes.length}
                        </span>
                      </h5>
                      {group.role === "result" && (
                        <p className="rounded-card bg-tone-2 px-3 py-2 text-[14px]">
                          These numbers come from different datasets and setups. Do not compare them
                          with each other.
                        </p>
                      )}
                      <ol className="grid gap-2.5">
                        {group.quotes.map((e) => (
                          <QuoteCard
                            key={`${e.paper_id}:${String(e.char_start)}`}
                            evidence={e}
                            onOpen={onOpenQuote}
                          />
                        ))}
                      </ol>
                    </div>
                  ))}
                  <p className="text-[13px] text-muted">
                    Each sentence&rsquo;s group (what it is, why, how, where it breaks, what was
                    measured) is assigned by NOVARA&rsquo;s rules, not by the authors, and can be
                    wrong.
                  </p>
                </>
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
      )}

      {lesson.check !== null && (
        <div id="lesson-check" className="scroll-mt-24">
          <CheckQuestion key={lesson.id} check={lesson.check} />
        </div>
      )}

      <section
        id="lesson-sources"
        aria-labelledby="sources-title"
        className="grid scroll-mt-24 gap-3 border-t border-line pt-6"
      >
        <h4 id="sources-title" className="text-[22px] leading-tight font-normal">
          Where this lesson&rsquo;s text comes from
        </h4>
        <dl className="grid max-w-3xl gap-x-6 gap-y-2 text-[14px] sm:grid-cols-[12rem_minmax(0,1fr)]">
          {lesson.searched && (
            <>
              <dt className="text-muted">Quotes</dt>
              <dd className="m-0">
                {evidence.length} {evidence.length === 1 ? "sentence" : "sentences"} from{" "}
                {papersQuoted} {papersQuoted === 1 ? "paper" : "papers"} at this level, word for
                word from their abstracts. Chosen by keyword search (BM25) among{" "}
                {coverage.sentences.toLocaleString("en-GB")} sentences of the{" "}
                {coverage.papers_with_abstract.toLocaleString("en-GB")} abstracts in this course,
                then grouped by rule.
              </dd>
            </>
          )}
          <dt className="text-muted">Idea, explanation, background, diagram and question</dt>
          <dd className="m-0">
            From the course primer,{" "}
            {primer.ai_drafted ? "drafted with an AI assistant" : "written by hand"}
            {primer.reviewed ? " and reviewed by the project owner" : " and not reviewed yet"}. It
            is not research evidence.
          </dd>
          {lesson.models.length > 0 && (
            <>
              <dt className="text-muted">Interactive examples</dt>
              <dd className="m-0">
                Made-up pages and ranks, drawn by NOVARA; the merged lists are computed with
                reciprocal rank fusion.
              </dd>
            </>
          )}
          {lesson.try_it !== null && (
            <>
              <dt className="text-muted">Try it</dt>
              <dd className="m-0">
                Computed by NOVARA over this course&rsquo;s abstracts when the course was built. A
                demonstration, not an evaluation.
              </dd>
            </>
          )}
        </dl>
      </section>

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
