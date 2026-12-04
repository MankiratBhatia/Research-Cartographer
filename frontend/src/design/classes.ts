/**
 * Class builders shared by components (kept apart from the components so fast refresh works).
 * Static class names only, so Tailwind sees every one.
 */
import { themeToken, type ThemeToken } from "../data/landscapeModel";

export type ButtonVariant = "primary" | "secondary" | "ghost";
export type ButtonSize = "md" | "sm";

const BASE =
  "inline-flex cursor-pointer items-center justify-center gap-1.5 rounded-control border font-medium whitespace-nowrap no-underline transition-colors duration-(--dur-hover) disabled:cursor-not-allowed disabled:opacity-60";
const VARIANT: Record<ButtonVariant, string> = {
  primary: "border-accent bg-accent text-accent-ink hover:brightness-110",
  secondary: "border-line bg-surface text-ink hover:bg-tone-2",
  ghost: "border-transparent bg-transparent text-ink hover:bg-tone-2",
};
const SIZE: Record<ButtonSize, string> = {
  md: "h-[34px] px-3 text-sm",
  sm: "h-7 px-2.5 text-[13px]",
};

/** A button's classes, also for a link that looks like a button (it stays a link). */
export function buttonClass(variant: ButtonVariant = "secondary", size: ButtonSize = "md"): string {
  return `${BASE} ${VARIANT[variant]} ${SIZE[size]}`;
}

const SWATCH: Record<ThemeToken, string> = {
  t1: "bg-t1",
  t2: "bg-t2",
  t3: "bg-t3",
  t4: "bg-t4",
  t5: "bg-t5",
  t6: "bg-t6",
  t7: "bg-t7",
  t8: "bg-t8",
};

/** The background class of a theme's colour, by theme rank. */
export function themeSwatch(rank: number): string {
  return SWATCH[themeToken(rank)];
}

const FILL: Record<ThemeToken, string> = {
  t1: "fill-t1",
  t2: "fill-t2",
  t3: "fill-t3",
  t4: "fill-t4",
  t5: "fill-t5",
  t6: "fill-t6",
  t7: "fill-t7",
  t8: "fill-t8",
};

/** The SVG fill class of a theme's colour, by theme rank. */
export function themeFill(rank: number): string {
  return FILL[themeToken(rank)];
}
