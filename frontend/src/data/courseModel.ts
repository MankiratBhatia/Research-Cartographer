/**
 * The concept course (B0, `GET /api/landscapes/{slug}/course`), arranged for the Learn lens:
 * lessons in the primer's order with their prerequisites, a level picker with a fixed fallback,
 * progress against completed lessons, and counts per content label. Pure: nothing here adds,
 * rewrites or shortens course text.
 */
import type { Course, Lesson, LessonLevel, Level, SentenceEvidence } from "../api/types";

export const LEVELS: readonly Level[] = ["beginner", "intermediate", "technical"];

export const LEVEL_NAMES: Record<Level, string> = {
  beginner: "Beginner",
  intermediate: "Intermediate",
  technical: "Technical",
};

export interface CourseModel {
  course: Course;
  lessons: Lesson[];
  lessonById: Map<string, Lesson>;
  /** Position of each lesson in the path, from 1. */
  number: Map<string, number>;
  /** Content counts across all lessons and levels (see `countContent`). */
  counts: ContentCounts;
}

export interface ContentCounts {
  /** Verbatim evidence sentences (Research), counted per level shown. */
  research: number;
  general: number;
  example: number;
  app: number;
  /** Levels that were searched and found too little (Gap). */
  gap: number;
}

export function countContent(lessons: readonly Lesson[]): ContentCounts {
  const counts: ContentCounts = { research: 0, general: 0, example: 0, app: 0, gap: 0 };
  for (const lesson of lessons) {
    for (const level of lesson.levels) {
      counts.research += level.evidence.length;
      if (level.gap) counts.gap += 1;
      for (const block of level.background) counts[block.kind] += 1;
    }
  }
  return counts;
}

export function buildCourseModel(course: Course): CourseModel {
  const lessons = [...course.lessons];
  return {
    course,
    lessons,
    lessonById: new Map(lessons.map((l) => [l.id, l])),
    number: new Map(lessons.map((l, i) => [l.id, i + 1])),
    counts: countContent(lessons),
  };
}

/**
 * The lesson's content at `level`. A lesson always carries the three levels in order; if one
 * were missing, the nearest easier level is shown rather than nothing, and `fellBack` says so.
 */
export function levelOf(
  lesson: Lesson,
  level: Level,
): { content: LessonLevel; fellBack: boolean } | null {
  const exact = lesson.levels.find((l) => l.level === level);
  if (exact !== undefined) return { content: exact, fellBack: false };
  const order = LEVELS.slice(0, LEVELS.indexOf(level)).reverse();
  for (const candidate of order) {
    const found = lesson.levels.find((l) => l.level === candidate);
    if (found !== undefined) return { content: found, fellBack: true };
  }
  const any = lesson.levels[0];
  return any === undefined ? null : { content: any, fellBack: true };
}

/** The lessons a lesson builds on, in path order; unknown ids are left out. */
export function prerequisites(model: CourseModel, lesson: Lesson): Lesson[] {
  return lesson.needs
    .map((id) => model.lessonById.get(id))
    .filter((l): l is Lesson => l !== undefined)
    .sort((a, b) => (model.number.get(a.id) ?? 0) - (model.number.get(b.id) ?? 0));
}

/** True when every lesson this one needs is done (a lesson with no needs is always ready). */
export function isReady(lesson: Lesson, done: ReadonlySet<string>): boolean {
  return lesson.needs.every((id) => done.has(id));
}

/** The first lesson in path order that is not done and whose prerequisites are; else the first not done. */
export function nextLesson(model: CourseModel, done: ReadonlySet<string>): Lesson | null {
  const open = model.lessons.filter((l) => !done.has(l.id));
  return open.find((l) => isReady(l, done)) ?? open[0] ?? null;
}

/** Completed lessons that still exist in this course (stale ids from an older course drop out). */
export function progress(
  model: CourseModel,
  done: ReadonlySet<string>,
): { done: number; total: number } {
  const count = model.lessons.filter((l) => done.has(l.id)).length;
  return { done: count, total: model.lessons.length };
}

/** Evidence groups in reading order: what it is, why, how, where it breaks, what was measured. */
export const ROLE_GROUPS: readonly { role: SentenceEvidence["role"]; title: string }[] = [
  { role: "definition", title: "What it is" },
  { role: "motivation", title: "Why people built it" },
  { role: "mechanism", title: "How systems do it" },
  { role: "limitation", title: "Where it breaks" },
  { role: "result", title: "What was measured" },
  { role: "other", title: "Other sentences" },
];

/**
 * A level's evidence grouped by role (L1), empty groups left out. Within a group the course's
 * own order (its ranking) is kept; nothing is added or dropped.
 */
export function groupByRole(
  evidence: readonly SentenceEvidence[],
): { role: SentenceEvidence["role"]; title: string; quotes: SentenceEvidence[] }[] {
  return ROLE_GROUPS.map((g) => ({
    ...g,
    quotes: evidence.filter((e) => e.role === g.role),
  })).filter((g) => g.quotes.length > 0);
}
