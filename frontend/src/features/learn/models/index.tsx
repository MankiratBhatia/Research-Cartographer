import type { ComponentType } from "react";
import type { ModelName } from "../../../api/types";
import { HybridWalkthrough } from "./HybridWalkthrough";
import { RankFusion } from "./RankFusion";

/**
 * The interactive examples a lesson may name (primer `models`, a fixed list checked by the
 * backend). Each is a component with made-up data; none fetches anything.
 */
export const MODELS: Record<ModelName, ComponentType> = {
  "hybrid-walkthrough": HybridWalkthrough,
  "rank-fusion": RankFusion,
};
