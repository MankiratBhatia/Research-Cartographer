import { Check } from "lucide-react";
import { Link } from "react-router";
import type { Lesson } from "../../api/types";
import { isReady, prerequisites, type CourseModel } from "../../data/courseModel";

/**
 * The course's lessons in the primer's order: number (or a tick when done), title, and what a
 * lesson still waits for. Each is a real link to `?lesson=<id>`, so the path works with the
 * keyboard, opens in a new tab and survives a reload.
 */
export function LessonPath({
  model,
  open,
  done,
  hrefFor,
}: {
  model: CourseModel;
  open: Lesson;
  done: ReadonlySet<string>;
  hrefFor: (lessonId: string) => string;
}) {
  return (
    <nav aria-label="Lessons">
      <ol className="grid gap-0.5">
        {model.lessons.map((lesson) => {
          const number = model.number.get(lesson.id) ?? 0;
          const isDone = done.has(lesson.id);
          const waiting = isDone || isReady(lesson, done) ? [] : prerequisites(model, lesson);
          const current = lesson.id === open.id;
          return (
            <li key={lesson.id}>
              <Link
                to={hrefFor(lesson.id)}
                aria-current={current ? "step" : undefined}
                className={`grid grid-cols-[1.5rem_minmax(0,1fr)] items-start gap-2 rounded-control px-2 py-1.5 text-sm no-underline ${
                  current ? "bg-nova-soft text-ink" : "text-ink hover:bg-tone-2"
                }`}
              >
                <span
                  aria-hidden="true"
                  className={`mt-px grid h-5 w-5 place-items-center rounded-full border text-[11px] tabular-nums ${
                    isDone ? "border-ok bg-ok-soft text-ok" : "border-line text-muted"
                  }`}
                >
                  {isDone ? <Check size={12} /> : number}
                </span>
                <span className="grid min-w-0 gap-0.5">
                  <span className="[overflow-wrap:anywhere]">
                    <span className="sr-only">Lesson {number}: </span>
                    {lesson.title}
                    {isDone && <span className="sr-only">, done</span>}
                  </span>
                  {waiting.length > 0 && (
                    <span className="text-[12px] text-muted">
                      Builds on {waiting.map((l) => l.title).join(", ")}
                    </span>
                  )}
                </span>
              </Link>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
