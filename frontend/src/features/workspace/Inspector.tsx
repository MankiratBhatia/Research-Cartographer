import { X } from "lucide-react";
import { useEffect, useRef } from "react";
import { Modal } from "../../components/ui/Modal";
import type { LandscapeModel } from "../../data/landscapeModel";
import { Eyebrow, IconButton, Swatch } from "../../design/primitives";
import { themeSwatch } from "../../design/classes";
import type { Selection } from "./workspaceUrl";

interface Described {
  eyebrow: string;
  title: string;
  /** The theme's colour, for a theme. */
  swatch: string | null;
}

/**
 * What the selection is, in words the landscape document supports: a paper's title, a theme's
 * title, a concept's label. Before the document arrives (or for an id it does not hold) the
 * identifier is shown instead; nothing is guessed.
 */
function describe(selection: Selection, model: LandscapeModel | undefined): Described {
  switch (selection.kind) {
    case "paper":
      return {
        eyebrow: `Paper · arXiv:${selection.arxivId}`,
        title: model?.paperById.get(selection.arxivId)?.title ?? `arXiv:${selection.arxivId}`,
        swatch: null,
      };
    case "concept": {
      let label: string | undefined;
      for (const theme of model?.themes ?? []) {
        const at = theme.concept_ids.indexOf(selection.id);
        if (at >= 0) {
          label = theme.concept_labels[at];
          break;
        }
      }
      return {
        eyebrow: "Concept",
        title: label ?? `Concept ${String(selection.id)}`,
        swatch: null,
      };
    }
    case "theme": {
      const theme = model?.themeByRank.get(selection.rank);
      return {
        eyebrow: `Theme ${String(selection.rank)}`,
        title: theme?.title ?? `Theme ${String(selection.rank)}`,
        swatch: theme === undefined ? null : themeSwatch(theme.rank),
      };
    }
  }
}

function Body({
  selection,
  model,
  onClose,
  closeRef,
}: {
  selection: Selection;
  model: LandscapeModel | undefined;
  onClose: () => void;
  closeRef?: React.Ref<HTMLButtonElement>;
}) {
  const { eyebrow, title, swatch } = describe(selection, model);
  return (
    <div className="grid content-start gap-3">
      <div className="flex items-start justify-between gap-3">
        <div className="grid min-w-0 gap-1">
          <Eyebrow>{eyebrow}</Eyebrow>
          <h2 className="flex items-baseline gap-2 text-lg leading-snug font-semibold [overflow-wrap:anywhere]">
            {swatch !== null && <Swatch className={swatch} />}
            <span>{title}</span>
          </h2>
        </div>
        <IconButton ref={closeRef} label="Close inspector" onClick={onClose} data-autofocus="">
          <X size={16} aria-hidden="true" />
        </IconButton>
      </div>
      <p className="text-sm text-muted">
        The detail for this selection is not shown in this version of NOVARA yet. The selection is
        kept in the address, so the link can be shared.
      </p>
    </div>
  );
}

/**
 * The Inspector. As a pane (720 px and wider) it is a non-modal region: the page behind it stays
 * usable, Escape and the close button close it, and focus moves in on open and back on close.
 * Below 720 px it is a bottom sheet on the native dialog: a real focus trap, the page behind it
 * inert, Escape and a drag handle's worth of space to see it is a sheet (R3 finding 5).
 */
export function Inspector({
  selection,
  onClose,
  model,
  variant = "pane",
}: {
  selection: Selection;
  onClose: () => void;
  model?: LandscapeModel;
  variant?: "pane" | "sheet";
}) {
  const closeRef = useRef<HTMLButtonElement>(null);
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  });

  // Pane only: move focus in on open, give it back on close (if the opener is still there).
  useEffect(() => {
    if (variant !== "pane") return;
    const opener = document.activeElement;
    closeRef.current?.focus();
    return () => {
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  }, [variant]);

  useEffect(() => {
    if (variant !== "pane") return;
    function onKeyDown(event: KeyboardEvent) {
      // A modal dialog (the palette, a sheet) has its own Escape.
      if (event.key !== "Escape" || event.defaultPrevented) return;
      if (document.querySelector("dialog[open]") !== null) return;
      onCloseRef.current();
    }
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [variant]);

  if (variant === "sheet") {
    return (
      <Modal open onClose={onClose} label="Inspector" placement="bottom">
        <div className="grid max-h-[75dvh] gap-2 overflow-y-auto px-4 pt-2 pb-5">
          <span aria-hidden="true" className="mx-auto h-1 w-10 rounded-full bg-line" />
          <Body selection={selection} model={model} onClose={onClose} />
        </div>
      </Modal>
    );
  }

  return (
    <aside
      aria-label="Inspector"
      className="fixed inset-y-0 right-0 z-40 w-[360px] overflow-y-auto border-l border-line bg-raised p-4 shadow-raised min-[1100px]:static min-[1100px]:z-auto min-[1100px]:w-auto min-[1100px]:shadow-none"
    >
      <Body selection={selection} model={model} onClose={onClose} closeRef={closeRef} />
    </aside>
  );
}
