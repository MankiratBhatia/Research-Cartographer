/**
 * The browser's local store, guarded (R4 section 3.2: every access in try/catch). Storage can be
 * missing, blocked (a private window) or full; then values live in memory for the session. What
 * is read back may have been written by another version or by hand, so each caller validates it.
 */

export interface Store {
  read: (key: string) => string | null;
  write: (key: string, value: string) => boolean;
  /** Whether a write would be kept (tested once, with a throwaway key). */
  available: () => boolean;
}

/** This visit's copy of every value written; it lasts until the page is reloaded. */
const memory = new Map<string, string>();
/** Keys whose last write the browser refused: their newest value is only in `memory`. */
const unsaved = new Set<string>();
const PROBE = "novara:probe";

/** Forgets this visit's copies (tests start each case from an empty store). */
export function forgetVisit(): void {
  memory.clear();
  unsaved.clear();
}

export function browserStore(): Store {
  return {
    read: (key) => {
      // A value the browser refused to keep is read back from this visit's copy, so pages
      // agree with each other (the Atlas shows what the Learn lens marked) until a reload.
      if (unsaved.has(key)) return memory.get(key) ?? null;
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
        unsaved.delete(key);
        return true;
      } catch {
        unsaved.add(key);
        return false;
      }
    },
    available: () => {
      try {
        window.localStorage.setItem(PROBE, "1");
        window.localStorage.removeItem(PROBE);
        return true;
      } catch {
        return false;
      }
    },
  };
}

/** The one guarded store the app uses; tests pass their own. */
export const BROWSER: Store = browserStore();
