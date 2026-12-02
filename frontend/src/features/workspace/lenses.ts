import {
  BarChart3,
  CalendarRange,
  Compass,
  FileText,
  Grid3x3,
  Layers3,
  Network,
  TriangleAlert,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import type { Lens } from "./workspaceUrl";

export interface LensInfo {
  id: Lens;
  label: string;
  /** One sentence for the placeholder until the lens exists. */
  summary: string;
  icon: LucideIcon;
}

export const LENS_INFO: readonly LensInfo[] = [
  { id: "overview", label: "Overview", summary: "The cited summary of the field.", icon: Compass },
  { id: "map", label: "Map", summary: "The idea graph of papers and concepts.", icon: Network },
  {
    id: "themes",
    label: "Themes",
    summary: "The themes, one by one, with their papers.",
    icon: Layers3,
  },
  {
    id: "timeline",
    label: "Timeline",
    summary: "How the field developed by year.",
    icon: CalendarRange,
  },
  { id: "matrix", label: "Matrix", summary: "Papers against concepts.", icon: Grid3x3 },
  { id: "papers", label: "Papers", summary: "The selected papers, as a table.", icon: FileText },
  {
    id: "problems",
    label: "Open problems",
    summary: "Problems the papers leave open.",
    icon: TriangleAlert,
  },
  {
    id: "coverage",
    label: "Coverage",
    summary: "What this landscape does and does not cover.",
    icon: BarChart3,
  },
];

export function lensLabel(lens: Lens): string {
  return LENS_INFO.find((l) => l.id === lens)?.label ?? lens;
}
