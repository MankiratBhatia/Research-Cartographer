import { useEffect, useRef, type ReactNode } from "react";

/**
 * A modal built on the native <dialog> element (`showModal()`): the browser supplies the focus
 * trap, the inert page behind it, Escape, and returning focus to the opener.
 *
 * Why not Radix Dialog: its scroll lock injects a <style> element, which the build's
 * `style-src 'self'` forbids, and the policy is not to be weakened (docs/PHASE_8_C3_SHELL.md).
 * Children mount only while open, so every opening starts fresh.
 */
export function Modal({
  open,
  onClose,
  label,
  placement,
  children,
}: {
  open: boolean;
  onClose: () => void;
  /** The dialog's accessible name. */
  label: string;
  placement: "top" | "bottom";
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const pressedOnBackdrop = useRef(false);

  useEffect(() => {
    const dialog = ref.current;
    if (dialog === null) return;
    if (open && !dialog.open) {
      dialog.showModal();
      // The browser focuses the first focusable thing; a child can ask to be the one instead.
      dialog.querySelector<HTMLElement>("[data-autofocus]")?.focus();
    } else if (!open && dialog.open) dialog.close();
  }, [open]);

  const position =
    placement === "top"
      ? "mx-auto mt-[10vh] mb-auto w-[min(36rem,calc(100%-2rem))] rounded-card"
      : "mx-0 mt-auto mb-0 w-full max-w-none rounded-t-card";

  return (
    <dialog
      ref={ref}
      aria-label={label}
      onClose={onClose}
      // Escape is handled here too, so closing does not depend on the browser's own handling.
      onKeyDown={(event) => {
        if (event.key === "Escape" && !event.defaultPrevented) {
          event.preventDefault();
          onClose();
        }
      }}
      // A click on the dialog element itself is a click on its backdrop (it has no padding). It
      // closes only when the press and the release both landed there, so a text selection
      // dragged out of the input does not.
      onPointerDown={(event) => {
        pressedOnBackdrop.current = event.target === event.currentTarget;
      }}
      onClick={(event) => {
        const both = pressedOnBackdrop.current && event.target === event.currentTarget;
        pressedOnBackdrop.current = false;
        if (both) onClose();
      }}
      className={`${position} max-h-[80dvh] overflow-hidden border border-line bg-surface p-0 text-ink shadow-raised backdrop:bg-ink/40`}
    >
      {open && children}
    </dialog>
  );
}
