import { X } from "lucide-react";
import { useEffect, useRef } from "react";
import type { Selection } from "./workspaceUrl";

function describe(selection: Selection): { eyebrow: string; title: string } {
  switch (selection.kind) {
    case "paper":
      return { eyebrow: "Paper", title: `arXiv:${selection.arxivId}` };
    case "concept":
      return { eyebrow: "Concept", title: `Concept ${String(selection.id)}` };
    case "theme":
      return { eyebrow: "Theme", title: `Theme ${String(selection.rank)}` };
  }
}

/**
 * The Inspector frame. At 1100 px and wider it is the right pane; between 720 and 1100 it slides
 * over the lens; below 720 it is a bottom sheet. It is a non-modal region: the page behind it
 * stays usable, Escape and the close button close it, and focus returns to where it was.
 * What it shows (paper drawer, concept card, theme card) arrives with the lenses.
 */
export function Inspector({ selection, onClose }: { selection: Selection; onClose: () => void }) {
  const closeRef = useRef<HTMLButtonElement>(null);
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  });

  // Move focus in on open, give it back on close (if the opener is still on the page).
  useEffect(() => {
    const opener = document.activeElement;
    closeRef.current?.focus();
    return () => {
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, []);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      // The command palette is a modal dialog with its own Escape.
      if (event.key !== "Escape" || event.defaultPrevented) return;
      if (document.querySelector("dialog[open]") !== null) return;
      onCloseRef.current();
    }
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
    };
  }, []);

  const { eyebrow, title } = describe(selection);
  return (
    <aside
      aria-label="Inspector"
      className="fixed inset-x-0 bottom-0 z-40 grid max-h-[70dvh] content-start gap-3 overflow-y-auto rounded-t-card border border-line bg-surface p-4 shadow-raised min-[720px]:inset-x-auto min-[720px]:top-0 min-[720px]:right-0 min-[720px]:max-h-none min-[720px]:w-[360px] min-[720px]:rounded-none min-[1100px]:static min-[1100px]:z-auto min-[1100px]:w-auto min-[1100px]:border-y-0 min-[1100px]:border-r-0 min-[1100px]:shadow-none"
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="font-display text-[11px] font-semibold tracking-[0.1em] text-muted uppercase">
            {eyebrow}
          </p>
          <h2 className="text-lg font-semibold break-all">{title}</h2>
        </div>
        <button
          ref={closeRef}
          type="button"
          onClick={onClose}
          aria-label="Close inspector"
          className="grid size-8 flex-none cursor-pointer place-items-center rounded-control border border-line bg-surface text-ink"
        >
          <X size={16} aria-hidden="true" />
        </button>
      </div>
      <p className="text-sm text-muted">
        The detail for this selection is not shown in this version of NOVARA yet. The selection is
        kept in the address, so the link can be shared.
      </p>
    </aside>
  );
}
