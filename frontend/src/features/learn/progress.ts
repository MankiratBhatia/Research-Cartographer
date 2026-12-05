/**
 * Which lessons a reader has marked done, per topic, kept in this browser only (R4 section 1:
 * "Keep" is local). R5.9's Library takes this over in its schema-versioned store; until then
 * the record is one small JSON value per topic.
 *
 * Storage can be missing, blocked (a private window) or full, and anything in it may have been
 * written by another version or by hand. So every read and write is guarded, a record that does
 * not validate is ignored, and without storage the progress lives in memory for the session.
 */
import { useCallback, useState } from "react";

const KEY_PREFIX = "novara:learn:v1:";
/** Primer lesson ids, as the URL accepts them. */
const LESSON_ID = /^[a-z0-9][a-z0-9-]{0,63}$/;
/** No primer has anywhere near this many lessons. */
const MAX_LESSONS = 200;

export interface Store {
  read: (key: string) => string | null;
  write: (key: string, value: string) => boolean;
  /** Whether a write would be kept (tested once, with a throwaway key). */
  available: () => boolean;
}

const memory = new Map<string, string>();

function browserStore(): Store {
  return {
    read: (key) => {
      try {
        return window.localStorage.getItem(key);
      } catch {
        return memory.get(key) ?? null;
      }
    },
    write: (key, value) => {
      memory.set(key, value);
      try {
        window.localStorage.setItem(key, value);
        return true;
      } catch {
        return false;
      }
    },
    available: () => {
      try {
        const probe = `${KEY_PREFIX}probe`;
        window.localStorage.setItem(probe, "1");
        window.localStorage.removeItem(probe);
        return true;
      } catch {
        return false;
      }
    },
  };
}

/** The done lessons in a stored record; anything malformed counts as nothing done. */
export function parseProgress(raw: string | null): Set<string> {
  if (raw === null) return new Set();
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    return new Set();
  }
  const done = (value as { done?: unknown } | null)?.done;
  if (!Array.isArray(done)) return new Set();
  return new Set(
    done
      .filter((id): id is string => typeof id === "string" && LESSON_ID.test(id))
      .slice(0, MAX_LESSONS),
  );
}

export function serialiseProgress(done: ReadonlySet<string>): string {
  return JSON.stringify({ done: [...done].sort() });
}

export interface LessonProgress {
  done: ReadonlySet<string>;
  toggle: (lessonId: string) => void;
  /** False when the browser refused to store it: progress then lasts for this session only. */
  persisted: boolean;
}

const BROWSER: Store = browserStore();

export function useLessonProgress(slug: string, store: Store = BROWSER): LessonProgress {
  const key = `${KEY_PREFIX}${slug}`;
  const [state, setState] = useState(() => ({
    key,
    done: parseProgress(store.read(key)),
    persisted: store.available(),
  }));
  // A different topic reads its own record (the hook outlives a slug change in one route).
  const current =
    state.key === key
      ? state
      : { key, done: parseProgress(store.read(key)), persisted: store.available() };
  if (current !== state) setState(current);

  // The write happens here, not inside a state updater (which React may call twice).
  const toggle = useCallback(
    (lessonId: string) => {
      if (!LESSON_ID.test(lessonId)) return;
      const done = new Set(current.done);
      if (done.has(lessonId)) done.delete(lessonId);
      else done.add(lessonId);
      const persisted = store.write(key, serialiseProgress(done));
      setState({ key, done, persisted });
    },
    [key, store, current.done],
  );

  return { done: current.done, toggle, persisted: current.persisted };
}
