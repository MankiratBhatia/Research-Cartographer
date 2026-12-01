/**
 * Light / dark / system preference. Stored in localStorage (every access guarded: storage can
 * be blocked, full or absent, and the app must still work) and applied as `data-theme` on
 * <html>, which the tokens honour. `system` removes the attribute so the OS decides.
 *
 * `public/theme-init.js` repeats the read in a tiny blocking script so the first paint already
 * has the right theme (the CSP forbids inline scripts); a test keeps the two in step.
 */
export type ThemePreference = "light" | "dark" | "system";

export const THEME_STORAGE_KEY = "novara-theme";
export const THEME_ATTRIBUTE = "data-theme";
export const THEME_PREFERENCES: readonly ThemePreference[] = ["light", "dark", "system"];

/** Anything that is not a known preference (corrupt or hand-edited storage) means `system`. */
export function parsePreference(value: unknown): ThemePreference {
  return value === "light" || value === "dark" ? value : "system";
}

export function readPreference(
  storage: () => Storage = () => window.localStorage,
): ThemePreference {
  try {
    return parsePreference(storage().getItem(THEME_STORAGE_KEY));
  } catch {
    return "system";
  }
}

/** Returns false when the choice could not be stored (it still applies for this visit). */
export function savePreference(
  preference: ThemePreference,
  storage: () => Storage = () => window.localStorage,
): boolean {
  try {
    storage().setItem(THEME_STORAGE_KEY, preference);
    return true;
  } catch {
    return false;
  }
}

export function applyPreference(
  preference: ThemePreference,
  root: HTMLElement = document.documentElement,
): void {
  if (preference === "system") root.removeAttribute(THEME_ATTRIBUTE);
  else root.setAttribute(THEME_ATTRIBUTE, preference);
}
