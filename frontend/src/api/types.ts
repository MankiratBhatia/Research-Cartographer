/**
 * Short names for the generated API types. These are aliases only: every shape comes from
 * schema.gen.ts, which is generated from the API contract and never written by hand.
 */
import type { components, paths } from "./schema.gen";

export type { components, paths };

type Schemas = components["schemas"];

export type HealthResponse = Schemas["HealthResponse"];
export type GenerationInfo = Schemas["GenerationInfo"];
export type TopicSummary = Schemas["TopicSummary"];
export type ProblemDetail = Schemas["ProblemDetail"];
export type CreateLandscapeRequest = Schemas["CreateLandscapeRequest"];
export type LandscapeCached = Schemas["LandscapeCached"];
export type JobAccepted = Schemas["JobAccepted"];
export type JobStatus = Schemas["JobStatusDTO"];
export type JobError = Schemas["JobErrorDTO"];
