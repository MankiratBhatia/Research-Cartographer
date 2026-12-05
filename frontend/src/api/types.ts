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

export type Landscape = Schemas["LandscapeDTO"];
export type LandscapePaper = Schemas["LandscapePaperDTO"];
export type Theme = Schemas["ThemeDTO"];
export type TimelineBucket = Schemas["TimelineBucketDTO"];
export type Graph = Schemas["GraphDTO"];
export type PaperDetail = Schemas["PaperDetailDTO"];
export type Course = Schemas["CourseDTO"];
export type Lesson = Schemas["LessonDTO"];
export type LessonLevel = Schemas["LevelDTO"];
export type Level = LessonLevel["level"];
export type Block = Schemas["BlockDTO"];
export type Check = Schemas["CheckDTO"];
export type SentenceEvidence = Schemas["SentenceEvidenceDTO"];
export type CourseCoverage = Schemas["CourseCoverageDTO"];
export type PrimerInfo = Schemas["PrimerInfoDTO"];
export type Diagram = Schemas["DiagramDTO"];
export type DiagramNode = Schemas["DiagramNodeDTO"];
export type TryIt = Schemas["TryItDTO"];
export type TryQuery = Schemas["TryQueryDTO"];
export type TryHit = Schemas["TryHitDTO"];
export type ModelName = Lesson["models"][number];
