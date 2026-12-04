import {
  BarChart3,
  CalendarRange,
  Compass,
  FileText,
  GraduationCap,
  Grid3x3,
  Layers3,
  Network,
  Route,
  TriangleAlert,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import type { Lens } from "./workspaceUrl";

/** The learning stages of R3.2: Learn covers Prepare and Understand; Tour is Connect. */
export type LensStage = "understand" | "connect" | "explore";

export const STAGE_NAMES: Record<LensStage, string> = {
  understand: "Understand",
  connect: "Connect",
  explore: "Explore",
};

export interface LensInfo {
  id: Lens;
  label: string;
  stage: LensStage;
  /** One sentence for the placeholder until the lens exists. */
  summary: string;
  /** The redesign step (R4 plan, section 6) that builds the lens. */
  step: string;
  icon: LucideIcon;
}

export const LENS_INFO: readonly LensInfo[] = [
  {
    id: "learn",
    label: "Learn",
    stage: "understand",
    summary: "The concept course: lessons in order, at three levels, with quotes from the papers.",
    step: "R5.2",
    icon: GraduationCap,
  },
  {
    id: "tour",
    label: "Tour",
    stage: "connect",
    summary: "A guided tour of the field: its themes, history, building blocks and open problems.",
    step: "R5.5",
    icon: Route,
  },
  {
    id: "overview",
    label: "Overview",
    stage: "explore",
    summary: "The cited summary of the field.",
    step: "R5.4",
    icon: Compass,
  },
  {
    id: "map",
    label: "Map",
    stage: "explore",
    summary: "The idea graph of papers and concepts.",
    step: "R5.6",
    icon: Network,
  },
  {
    id: "themes",
    label: "Themes",
    stage: "explore",
    summary: "The themes, one by one, with their papers.",
    step: "R5.6",
    icon: Layers3,
  },
  {
    id: "timeline",
    label: "Timeline",
    stage: "explore",
    summary: "How the field developed by year.",
    step: "R5.6",
    icon: CalendarRange,
  },
  {
    id: "matrix",
    label: "Matrix",
    stage: "explore",
    summary: "Papers against concepts.",
    step: "R5.7",
    icon: Grid3x3,
  },
  {
    id: "papers",
    label: "Papers",
    stage: "explore",
    summary: "The selected papers, as a table.",
    step: "R5.4",
    icon: FileText,
  },
  {
    id: "problems",
    label: "Open problems",
    stage: "explore",
    summary: "Problems the papers leave open.",
    step: "R5.7",
    icon: TriangleAlert,
  },
  {
    id: "coverage",
    label: "Coverage",
    stage: "explore",
    summary: "What this landscape does and does not cover.",
    step: "R5.7",
    icon: BarChart3,
  },
];

export const STAGES: readonly LensStage[] = ["understand", "connect", "explore"];

export function lensLabel(lens: Lens): string {
  return LENS_INFO.find((l) => l.id === lens)?.label ?? lens;
}
