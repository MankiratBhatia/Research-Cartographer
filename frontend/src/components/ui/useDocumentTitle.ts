import { useEffect } from "react";

/** Sets the tab title (React text only: the value is assigned to `document.title`). */
export function useDocumentTitle(title: string | null) {
  useEffect(() => {
    document.title = title === null ? "NOVARA" : `${title} · NOVARA`;
  }, [title]);
}
