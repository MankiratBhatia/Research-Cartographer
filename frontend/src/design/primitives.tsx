/**
 * NOVARA's small building blocks (R5.1). Styles use tokens only. Buttons and links share one
 * class builder so a link that looks like a button is still a link.
 */
import type { ComponentProps, ReactNode } from "react";
import { buttonClass, type ButtonSize, type ButtonVariant } from "./classes";

export function Button({
  variant = "secondary",
  size = "md",
  className = "",
  type = "button",
  ...rest
}: ComponentProps<"button"> & { variant?: ButtonVariant; size?: ButtonSize }) {
  return <button type={type} className={`${buttonClass(variant, size)} ${className}`} {...rest} />;
}

/** A square button holding one icon; `label` is its accessible name (and tooltip). */
export function IconButton({
  label,
  className = "",
  type = "button",
  ...rest
}: ComponentProps<"button"> & { label: string }) {
  return (
    <button
      type={type}
      aria-label={label}
      title={label}
      className={`grid size-8 flex-none cursor-pointer place-items-center rounded-control border border-transparent bg-transparent text-muted hover:bg-tone-2 hover:text-ink aria-pressed:border-line aria-pressed:bg-tone-2 aria-pressed:text-ink ${className}`}
      {...rest}
    />
  );
}

/** A small uppercase heading above a section or a value. */
export function Eyebrow({ children, id }: { children: ReactNode; id?: string }) {
  return (
    <p
      id={id}
      className="text-[11px] leading-tight font-semibold tracking-[0.08em] text-muted uppercase"
    >
      {children}
    </p>
  );
}

/** A keyboard key. */
export function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="rounded-[4px] border border-line bg-bg px-1.5 py-0.5 font-mono text-[12px] leading-none text-muted">
      {children}
    </kbd>
  );
}

/** A colour swatch for a theme or a label; decorative, so hidden from assistive technology. */
export function Swatch({ className }: { className: string }) {
  return (
    <span
      aria-hidden="true"
      className={`inline-block size-2.5 flex-none rounded-mark ${className}`}
    />
  );
}

/** A pill. With `onClick` it is a toggle button (`pressed`), else plain text. */
export function Chip({
  children,
  pressed,
  onClick,
  title,
}: {
  children: ReactNode;
  pressed?: boolean;
  onClick?: () => void;
  title?: string;
}) {
  const cls =
    "inline-flex min-h-[26px] max-w-full items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[13px] leading-snug";
  if (onClick === undefined) {
    return (
      <span title={title} className={`${cls} border-line bg-surface text-ink`}>
        {children}
      </span>
    );
  }
  return (
    <button
      type="button"
      title={title}
      aria-pressed={pressed}
      onClick={onClick}
      className={`${cls} cursor-pointer text-ink ${
        pressed === true ? "border-accent bg-accent-soft" : "border-line bg-surface hover:bg-tone-2"
      }`}
    >
      {children}
    </button>
  );
}
