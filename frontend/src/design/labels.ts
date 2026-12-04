/**
 * The five content labels (R3.2-1): every block of teaching text in NOVARA says what it is.
 * Research is quoted word for word from a stored abstract; General background and Example come
 * from a curated primer; About NOVARA explains the product itself; Gap marks what the stored
 * papers do not cover. The names are fixed and shown everywhere the same way.
 */
import type { Block } from "../api/types";

export type ContentKind = "research" | "general" | "example" | "app" | "gap";

export interface ContentLabel {
  kind: ContentKind;
  name: string;
  /** One sentence for legends and tooltips. */
  meaning: string;
}

export const CONTENT_LABELS: Record<ContentKind, ContentLabel> = {
  research: {
    kind: "research",
    name: "Research",
    meaning: "Quoted word for word from a stored paper's abstract, with its source.",
  },
  general: {
    kind: "general",
    name: "General background",
    meaning: "Background from the curated primer. It is not research evidence.",
  },
  example: {
    kind: "example",
    name: "Example",
    meaning: "An illustration from the curated primer. It is not research evidence.",
  },
  app: {
    kind: "app",
    name: "About NOVARA",
    meaning:
      "How NOVARA builds what you are reading, from the curated primer. It is not research evidence.",
  },
  gap: {
    kind: "gap",
    name: "Gap",
    meaning: "What the stored papers do not cover. Nothing is filled in.",
  },
};

export const CONTENT_ORDER: readonly ContentKind[] = [
  "research",
  "general",
  "example",
  "app",
  "gap",
];

/** The label of a primer block (`BlockDTO.kind`). */
export function blockLabel(block: Pick<Block, "kind">): ContentLabel {
  return CONTENT_LABELS[block.kind];
}
