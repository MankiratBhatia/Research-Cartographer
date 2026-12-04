import { useCallback, useSyncExternalStore } from "react";

/** Whether a CSS media query matches now, updated when it changes. False where unsupported. */
export function useMediaQuery(query: string): boolean {
  const subscribe = useCallback(
    (onChange: () => void) => {
      if (typeof window.matchMedia !== "function") return () => undefined;
      const list = window.matchMedia(query);
      list.addEventListener("change", onChange);
      return () => {
        list.removeEventListener("change", onChange);
      };
    },
    [query],
  );
  return useSyncExternalStore(
    subscribe,
    () => typeof window.matchMedia === "function" && window.matchMedia(query).matches,
    () => false,
  );
}

/** The workspace's breakpoints (also used as Tailwind `min-[…]` variants). */
export const WIDE = "(min-width: 720px)";
export const WIDEST = "(min-width: 1100px)";
