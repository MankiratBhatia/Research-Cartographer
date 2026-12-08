/**
 * GENERATED from docs/api/openapi.json by `npm run gen:api`. Do not edit by hand.
 * `npm run check:api` fails when this file and the contract disagree.
 */

export interface paths {
    "/api/concepts/{slug}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** A library concept: prerequisites, its lesson and the courses that use it */
        get: operations["get_concept_api_concepts__slug__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/courses/{slug}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** A topic's course: outline, lesson summaries and coverage */
        get: operations["get_course_outline_api_courses__slug__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/courses/{slug}/lessons/{scope}/{lesson_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** One lesson of a topic's course (its key is `{scope}/{lesson_id}`) */
        get: operations["get_lesson_api_courses__slug__lessons__scope___lesson_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/health": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Liveness, readiness and whether new landscapes can be built
         * @description Return process liveness, subsystem readiness and the generation switch's state.
         */
        get: operations["health_api_health_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/jobs/{job_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Poll a job */
        get: operations["get_job_api_jobs__job_id__get"];
        put?: never;
        post?: never;
        /**
         * Cancel a queued or running job (needs its cancel token)
         * @description Cancelling twice is fine (204); a finished job cannot be cancelled (409). A running
         *     job's worker notices within one poll and stops; it writes nothing more.
         */
        delete: operations["cancel_job_api_jobs__job_id__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/landscapes": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create (or fetch) the landscape of a topic */
        post: operations["create_landscape_api_landscapes_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/landscapes/{slug}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** The full landscape document */
        get: operations["get_landscape_api_landscapes__slug__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/landscapes/{slug}/course": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** The topic's concept course (built by fixed rules; no model text) */
        get: operations["get_course_api_landscapes__slug__course_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/landscapes/{slug}/graph": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** The landscape's graph only (lazy load) */
        get: operations["get_graph_api_landscapes__slug__graph_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/landscapes/{slug}/papers": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** The landscape's ranked papers */
        get: operations["get_papers_api_landscapes__slug__papers_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/papers/{arxiv_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** A paper with its insight and evidence spans */
        get: operations["get_paper_api_papers__arxiv_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/papers/{arxiv_id}/passages/{passage_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** What current lessons quote of one passage of a paper's full text */
        get: operations["get_passage_api_papers__arxiv_id__passages__passage_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/topics": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Recently built landscapes, newest first */
        get: operations["list_topics_api_topics_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /** BlockDTO */
        BlockDTO: {
            /**
             * Kind
             * @enum {string}
             */
            kind: "general" | "example" | "app";
            /** Text */
            text: string;
        };
        /** CheckDTO */
        CheckDTO: {
            /**
             * Answer
             * @description Index of the right option.
             */
            answer: number;
            /** Options */
            options: string[];
            /** Question */
            question: string;
            /** Why */
            why: string;
        };
        /**
         * ClusteringDTO
         * @description How the themes were found. Ward linkage on the unit vectors; silhouettes use cosine
         *     distance and are computed on the assignment after singleton clusters were merged.
         *
         *     For every k in [3, 8] (k <= papers - 1) the dendrogram is cut at k and singletons are
         *     merged. The chosen k has the best silhouette among the candidates that leave at least
         *     3 themes (among all candidates if none does); ties within 1e-9 go to the smallest k.
         *     A single remaining theme has silhouette 0.0 by convention.
         */
        ClusteringDTO: {
            /** Candidate Silhouettes */
            candidate_silhouettes: {
                [key: string]: number;
            };
            /** Candidate Themes */
            candidate_themes: {
                [key: string]: number;
            };
            /** K */
            k: number;
            /** K Before Merge */
            k_before_merge: number;
            /** Silhouette */
            silhouette: number;
        };
        /** ComputeRecord */
        ComputeRecord: {
            /**
             * Function
             * @enum {string}
             */
            function: "dot" | "norm" | "cosine" | "bm25" | "rrf" | "recall_at_k" | "precision_at_k" | "reciprocal_rank" | "ndcg_at_k" | "chunk_spans" | "softmax" | "attention_weights";
            /** Inputs */
            inputs: {
                [key: string]: unknown;
            };
            /** Outputs */
            outputs: unknown;
            /** Precision */
            precision: number;
        };
        /** ConceptCourseUseDTO */
        ConceptCourseUseDTO: {
            /**
             * Lessons
             * @description That course's lesson keys that teach the concept, in course order.
             */
            lessons: string[];
            /**
             * Topic
             * @description The slug of a topic whose current course uses the concept.
             */
            topic: string;
        };
        /**
         * ConceptDTO
         * @description `GET /api/concepts/{slug}`: an entry of the concept library.
         */
        ConceptDTO: {
            /** Aliases */
            aliases: string[];
            /**
             * Courses
             * @description The current courses with a lesson that teaches it, by topic slug.
             */
            courses: components["schemas"]["ConceptCourseUseDTO"][];
            /**
             * Kind
             * @description foundation, technique, architecture, evaluation or application.
             */
            kind: string;
            /** Label */
            label: string;
            /**
             * Lesson
             * @description `library/<slug>`, the shared lesson that teaches it, when a current course shows that lesson; else null.
             */
            lesson: string | null;
            /**
             * Level
             * @description 1 beginner, 2 intermediate, 3 advanced.
             */
            level: number;
            /**
             * Prerequisites
             * @description The slugs of the library concepts it directly requires.
             */
            prerequisites: string[];
            /** Slug */
            slug: string;
        };
        /** ConceptEvidenceDTO */
        ConceptEvidenceDTO: {
            /** Concept Id */
            concept_id: number;
            /** Evidence */
            evidence: components["schemas"]["SentenceEvidenceDTO"][];
            /** Kind */
            kind: string;
            /** Label */
            label: string;
            /**
             * Papers
             * @description Distinct papers with a matching sentence.
             */
            papers: number;
        };
        /** ConceptRefDTO */
        ConceptRefDTO: {
            /** Id */
            id: number;
            /** Label */
            label: string;
        };
        /** CourseCoverageDTO */
        CourseCoverageDTO: {
            /** Concepts Considered */
            concepts_considered: number;
            /** Concepts Shown */
            concepts_shown: number;
            /**
             * Concepts Without Evidence
             * @description Map concepts considered but left out: fewer than 3 sentences from 2 papers.
             */
            concepts_without_evidence: string[];
            /** Gaps */
            gaps: components["schemas"]["GapDTO"][];
            /**
             * Missing Topics
             * @description Related topics named but not stored.
             */
            missing_topics: string[];
            /** Papers In Scope */
            papers_in_scope: number;
            /** Papers With Abstract */
            papers_with_abstract: number;
            /**
             * Scope Topics
             * @description Topics whose stored papers were searched.
             */
            scope_topics: string[];
            /** Sentences */
            sentences: number;
        };
        /** CourseDTO */
        CourseDTO: {
            /**
             * Built At
             * Format: date-time
             */
            built_at: string;
            /**
             * Concepts
             * @description Map concepts with enough evidence, outside the lessons.
             */
            concepts: components["schemas"]["ConceptEvidenceDTO"][];
            coverage: components["schemas"]["CourseCoverageDTO"];
            /** Index Version */
            index_version: string;
            /** Landscape Version */
            landscape_version: number | null;
            /** Lessons */
            lessons: components["schemas"]["LessonDTO"][];
            /**
             * Notice
             * @description Fixed statement of how the course was made.
             */
            notice: string;
            primer: components["schemas"]["PrimerInfoDTO"];
            /** Slug */
            slug: string;
            /** Title */
            title: string;
            /** Topic */
            topic: string;
            /** Version */
            version: number;
        };
        /** CourseDocument */
        CourseDocument: {
            /** Contract Version */
            contract_version: string;
            coverage: components["schemas"]["Coverage"];
            /**
             * Format
             * @default 2
             * @constant
             */
            format: 2;
            /** Lessons */
            lessons: {
                [key: string]: components["schemas"]["LessonSummary"];
            };
            /** Outline */
            outline: components["schemas"]["OutlinePart"][];
            /** Topic */
            topic: string;
            /** Version Hash */
            version_hash?: string | null;
        };
        /**
         * CourseOutlineDTO
         * @description `GET /api/courses/{slug}`: the topic's current course as stored and reloaded.
         */
        CourseOutlineDTO: {
            /** @description The course document exactly as reloaded from its rows (`contract_v1` section 3.2): the outline by spine part, every lesson's summary, the coverage statement and `version_hash`. The verification log is never served. */
            course: components["schemas"]["CourseDocument"];
            /**
             * Lesson Layers
             * @description Per lesson key, the layers its shown blocks use, in the order core, deeper, under_the_hood (read from the reloaded lessons; nothing is rebuilt).
             */
            lesson_layers: {
                [key: string]: ("core" | "deeper" | "under_the_hood")[];
            };
            /**
             * Slug
             * @description The topic's slug.
             */
            slug: string;
            /**
             * Version
             * @description The course's version (counted per topic).
             */
            version: number;
        };
        /** Coverage */
        Coverage: {
            /** Checker */
            checker: string | null;
            /** Lessons */
            lessons: number;
            /** Needs Review */
            needs_review: number;
            /** Part Gaps */
            part_gaps: number;
            /** Shared */
            shared: number;
            /** Unwritten */
            unwritten: number;
            /** Writer Checker Same */
            writer_checker_same: boolean;
            /** Writers */
            writers: string[];
            /** Written */
            written: number;
        };
        /** CreateLandscapeRequest */
        CreateLandscapeRequest: {
            /**
             * Force Refresh
             * @description Build a new version even if a current landscape exists (a paid job).
             * @default false
             */
            force_refresh: boolean;
            /**
             * Topic
             * @description The research topic, in plain words.
             */
            topic: string;
        };
        /** DiagramDTO */
        DiagramDTO: {
            /**
             * Columns
             * @description Left to right; every box in a column leads to every box in the next.
             */
            columns: components["schemas"]["DiagramNodeDTO"][][];
            /**
             * Description
             * @description The diagram in words, for readers who cannot see it.
             */
            description: string;
        };
        /** DiagramEdge */
        DiagramEdge: {
            /** From */
            from: string;
            /** Text */
            text?: string | null;
            /** To */
            to: string;
        };
        /** DiagramNodeDTO */
        DiagramNodeDTO: {
            /** Sub */
            sub: string | null;
            /** Title */
            title: string;
            /**
             * Tone
             * @enum {string}
             */
            tone: "plain" | "first" | "second" | "result";
        };
        /** EvidenceDTO */
        EvidenceDTO: {
            /** Char End */
            char_end: number;
            /** Char Start */
            char_start: number;
            /**
             * Field
             * @description The insight field the quote grounds, e.g. contributions[0].
             */
            field: string;
            /** Id */
            id: number;
            /** Match Score */
            match_score: number;
            /** Quote */
            quote: string;
            /**
             * Source
             * @description Where the quote was found (title or abstract).
             */
            source: string;
        };
        /** Footer */
        Footer: {
            /** About Unverified */
            about_unverified: number;
            /** Computed Examples */
            computed_examples: number;
            /** Papers */
            papers: number;
            /** Quotes */
            quotes: number;
            /** Referenced Share */
            referenced_share: number | null;
            /**
             * Review State
             * @enum {string}
             */
            review_state: "reviewed" | "not_reviewed";
            /** Teaching Referenced */
            teaching_referenced: number;
            /** Teaching Standard */
            teaching_standard: number;
        };
        /** GapDTO */
        GapDTO: {
            /** Lesson */
            lesson: string;
            /**
             * Level
             * @enum {string}
             */
            level: "beginner" | "intermediate" | "technical";
        };
        /**
         * GenerationInfo
         * @description Whether `POST /api/landscapes` would start a new build now (rate limits aside).
         */
        GenerationInfo: {
            /**
             * Available
             * @description True when a request for a topic with no current landscape would be queued. Cached landscapes and running jobs are served either way.
             */
            available: boolean;
            /**
             * Detail
             * @description A fixed sentence for a person.
             */
            detail?: string | null;
            /**
             * Llm Replies
             * @description `fixtures` when model replies are replayed from recorded files (`USE_LLM_FIXTURES`), so a build sends no request and its text is not live output; `live` otherwise.
             * @enum {string}
             */
            llm_replies: "live" | "fixtures";
            /**
             * Reason
             * @description When unavailable, the error `code` a POST would return (`NEW_JOBS_DISABLED` or `WORKER_UNAVAILABLE`).
             */
            reason?: string | null;
            /**
             * Title
             * @description A fixed short summary of `reason`.
             */
            title?: string | null;
        };
        /** GraphDTO */
        GraphDTO: {
            /** Edges */
            edges: components["schemas"]["GraphEdgeDTO"][];
            /** Meta */
            meta?: {
                [key: string]: unknown;
            };
            /** Nodes */
            nodes: components["schemas"]["GraphNodeDTO"][];
        };
        /** GraphEdgeDTO */
        GraphEdgeDTO: {
            /** Co Papers */
            co_papers?: number | null;
            /**
             * Derived
             * @default false
             */
            derived: boolean;
            /** Evidence Insight Id */
            evidence_insight_id?: number | null;
            /** N Papers */
            n_papers?: number | null;
            /** Pmi */
            pmi?: number | null;
            /** Relation */
            relation: string;
            /** Rule */
            rule?: string | null;
            /** Source */
            source: string;
            /** Support */
            support?: components["schemas"]["SupportDTO"][] | null;
            /** Target */
            target: string;
            /** Weight */
            weight: number;
        };
        /** GraphNodeDTO */
        GraphNodeDTO: {
            /** Id */
            id: string;
            /** Kind */
            kind?: string | null;
            /** Label */
            label: string;
            /** Mention Count */
            mention_count?: number | null;
            /** Meta */
            meta?: {
                [key: string]: unknown;
            };
            /** Role */
            role?: string | null;
            /** Size */
            size: number;
            /** Theme Id */
            theme_id?: number | null;
            /**
             * Type
             * @enum {string}
             */
            type: "paper" | "concept";
            /** Year */
            year?: number | null;
        };
        /** HTTPValidationError */
        HTTPValidationError: {
            /** Detail */
            detail?: components["schemas"]["ValidationError"][];
        };
        /**
         * HealthResponse
         * @description Response body for GET /api/health.
         */
        HealthResponse: {
            /**
             * Db
             * @description `ok` at the newest migration, `degraded` at another one, `unavailable` when the database cannot be read (or a SQLite file does not exist).
             * @enum {string}
             */
            db: "ok" | "degraded" | "unavailable" | "unchecked";
            /**
             * Embedder
             * @description `ok` when the embedding model's files are in the local cache, `unavailable` when a build would have to download them. Never loaded by this check.
             * @enum {string}
             */
            embedder: "ok" | "degraded" | "unavailable" | "unchecked";
            /**
             * Environment
             * @description Deployment environment name.
             */
            environment: string;
            generation: components["schemas"]["GenerationInfo"];
            /**
             * Index
             * @description Always `unchecked`: there is no separate vector index (similarity runs over stored embeddings).
             * @enum {string}
             */
            index: "ok" | "degraded" | "unavailable" | "unchecked";
            /**
             * Status
             * @description Overall liveness of the API process.
             * @constant
             */
            status: "ok";
            /**
             * Version
             * @description Application version.
             */
            version: string;
            /**
             * Worker
             * @description `running` or `stopped`: the worker inside this process (`API_RUN_WORKER`). `external`: this process runs none, and one started separately (`make worker`) cannot be seen from here.
             * @enum {string}
             */
            worker: "external" | "running" | "stopped";
        };
        /** InsightDTO */
        InsightDTO: {
            /** Builds On */
            builds_on: string[];
            /** Confidence */
            confidence: number;
            /** Contributions */
            contributions: string[];
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Datasets */
            datasets: string[];
            /** Dropped Fields */
            dropped_fields: string[];
            /** Id */
            id: number;
            /** Limitations */
            limitations: string[];
            /** Method Name */
            method_name: string | null;
            /** Method Summary */
            method_summary: string | null;
            /** Metrics */
            metrics: {
                [key: string]: unknown;
            }[] | null;
            /** Model */
            model: string;
            /** Novelty Claim */
            novelty_claim: string | null;
            /** Paper Type */
            paper_type: string | null;
            /** Problem */
            problem: string | null;
            /** Prompt Version */
            prompt_version: string;
            /**
             * Stale
             * @description The paper's title or abstract changed since this insight was extracted: its evidence offsets no longer point into the current text, so none are returned.
             */
            stale: boolean;
            /** Status */
            status: string;
            /** Tasks */
            tasks: string[];
            /** Techniques */
            techniques: string[];
            /** Verified */
            verified: boolean;
        };
        /** InsightRefDTO */
        InsightRefDTO: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Id */
            id: number;
            /** Model */
            model: string;
            /** Prompt Version */
            prompt_version: string;
            /**
             * Stale
             * @description The paper's title or abstract changed since this insight was extracted: its evidence offsets no longer point into the current text, so none are returned.
             */
            stale: boolean;
            /** Status */
            status: string;
        };
        /**
         * JobAccepted
         * @description 202: a job builds the landscape; poll `status_url`.
         */
        JobAccepted: {
            /**
             * Cancel Token
             * @description Only for the request that created the job: send it as `X-Cancel-Token` to `DELETE /api/jobs/{job_id}`. A request that joined a job gets none.
             */
            cancel_token?: string | null;
            /**
             * Job Id
             * Format: uuid
             */
            job_id: string;
            /**
             * Joined
             * @description True when the request joined a job already in flight.
             */
            joined: boolean;
            /** Slug */
            slug: string;
            /** Status Url */
            status_url: string;
        };
        /** JobErrorDTO */
        JobErrorDTO: {
            /**
             * Code
             * @description A pipeline failure code (see the error catalogue).
             */
            code: string;
            /**
             * Detail
             * @description A fixed sentence for the code; never exception text.
             */
            detail: string;
            /** Title */
            title: string;
        };
        /** JobStatusDTO */
        JobStatusDTO: {
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            error: components["schemas"]["JobErrorDTO"] | null;
            /** Finished At */
            finished_at: string | null;
            /**
             * Job Id
             * Format: uuid
             */
            job_id: string;
            /**
             * Landscape Id
             * @description Set once the job is complete.
             */
            landscape_id: number | null;
            /**
             * Progress
             * @description Progress within the current stage.
             */
            progress: number;
            /** Slug */
            slug: string;
            /**
             * Stage
             * @enum {string}
             */
            stage: "search" | "rank" | "extract" | "graph" | "map" | "done";
            /**
             * Stage Detail
             * @description Counts the current stage reports (papers found, papers done, ...).
             */
            stage_detail: {
                [key: string]: number | boolean;
            };
            /** Started At */
            started_at: string | null;
            /**
             * Status
             * @enum {string}
             */
            status: "queued" | "running" | "complete" | "failed" | "cancelled";
            /** Topic */
            topic: string;
        };
        /**
         * LandscapeCached
         * @description 200: the topic already has a current landscape; no job was created.
         */
        LandscapeCached: {
            /**
             * Cached
             * @default true
             * @constant
             */
            cached: true;
            /** Landscape Id */
            landscape_id: number;
            /** Slug */
            slug: string;
            /** Version */
            version: number;
        };
        /** LandscapeDTO */
        LandscapeDTO: {
            clustering: components["schemas"]["ClusteringDTO"];
            /** Coverage */
            coverage?: {
                [key: string]: unknown;
            };
            graph: components["schemas"]["GraphDTO"];
            /** Job Id */
            job_id: string | null;
            /** Landscape Id */
            landscape_id: number;
            /** Open Problems */
            open_problems: components["schemas"]["OpenProblemDTO"][];
            /** Overview Md */
            overview_md: string;
            /**
             * Overview Source
             * @enum {string}
             */
            overview_source: "llm" | "llm_retry" | "template";
            /** Papers */
            papers: components["schemas"]["LandscapePaperDTO"][];
            provenance: components["schemas"]["ProvenanceDTO"];
            /** Slug */
            slug: string;
            /** Themes */
            themes: components["schemas"]["ThemeDTO"][];
            /** Timeline */
            timeline: components["schemas"]["TimelineBucketDTO"][];
            /** Topic */
            topic: string;
            /** Undated Papers */
            undated_papers: number;
            /** Version */
            version: number;
        };
        /** LandscapePaperDTO */
        LandscapePaperDTO: {
            /** Abs Url */
            abs_url: string | null;
            /** Breakdown */
            breakdown: {
                [key: string]: unknown;
            };
            /** Final Score */
            final_score: number;
            /** Paper Id */
            paper_id: string;
            /** Published At */
            published_at: string | null;
            /** Rank */
            rank: number;
            /** Role */
            role: string;
            /** Theme Id */
            theme_id: number;
            /** Theme Rank */
            theme_rank: number;
            /** Title */
            title: string;
            /** Usable */
            usable: boolean;
            /** Year */
            year: number | null;
        };
        /** LessonDTO */
        LessonDTO: {
            check: components["schemas"]["CheckDTO"] | null;
            diagram: components["schemas"]["DiagramDTO"] | null;
            /**
             * Gap Note
             * @description Primer note on what stored papers do not cover.
             */
            gap_note: string | null;
            /** Id */
            id: string;
            /**
             * Idea
             * @description The lesson in one sentence (primer background).
             */
            idea: string | null;
            /**
             * Levels
             * @description Beginner, intermediate, technical, in order.
             */
            levels: components["schemas"]["LevelDTO"][];
            /** Models */
            models: ("hybrid-walkthrough" | "rank-fusion")[];
            /**
             * Needs
             * @description Ids of the lessons this one builds on.
             */
            needs: string[];
            /**
             * Searched
             * @description False when the primer gives no search terms.
             */
            searched: boolean;
            /** Short */
            short: string;
            /**
             * Stages
             * @description The pipeline stages the lesson is about.
             */
            stages: string[];
            /** Title */
            title: string;
            try_it: components["schemas"]["TryItDTO"] | null;
        };
        /** LessonDocument */
        LessonDocument: {
            /** Blocks */
            blocks: (components["schemas"]["ShownProse"] | components["schemas"]["ShownSteps"] | components["schemas"]["ShownComparison"] | components["schemas"]["ShownDiagram"] | components["schemas"]["ShownCheck"] | components["schemas"]["ShownMisconception"] | components["schemas"]["ShownCode"] | components["schemas"]["ShownWidget"] | components["schemas"]["ShownExample"] | components["schemas"]["ShownComputed"] | components["schemas"]["ShownResearch"] | components["schemas"]["ShownMetadata"] | components["schemas"]["ShownGap"])[];
            /** Concept Ids */
            concept_ids: string[];
            footer: components["schemas"]["Footer"];
            /** Key */
            key: string;
            /** Needs Review */
            needs_review: boolean;
            /** Needs Review Reasons */
            needs_review_reasons: ("standard_share" | "no_core_teaching" | "many_dropped")[];
            /** Prerequisites */
            prerequisites: string[];
            /** Review */
            review: number | null;
            /** Shared */
            shared: boolean;
            /**
             * Support State
             * @enum {string}
             */
            support_state: "checked" | "partly_checked" | "not_checked" | "none";
            /** Title */
            title: string;
            /** Version */
            version: number;
            /** Writer */
            writer: string;
            /** Written */
            written: boolean;
        };
        /** LessonSummary */
        LessonSummary: {
            /** Concept Ids */
            concept_ids: string[];
            /** Key */
            key: string;
            /** Needs Review */
            needs_review: boolean;
            /** Needs Review Reasons */
            needs_review_reasons: ("standard_share" | "no_core_teaching" | "many_dropped")[];
            /** Prerequisites */
            prerequisites: string[];
            /** Review */
            review: number | null;
            /** Shared */
            shared: boolean;
            /**
             * Support State
             * @enum {string}
             */
            support_state: "checked" | "partly_checked" | "not_checked" | "none";
            /** Title */
            title: string;
            /** Version */
            version: number;
            /** Writer */
            writer: string;
            /** Written */
            written: boolean;
        };
        /** LevelDTO */
        LevelDTO: {
            /** Background */
            background: components["schemas"]["BlockDTO"][];
            /** Evidence */
            evidence: components["schemas"]["SentenceEvidenceDTO"][];
            /**
             * Explain
             * @description Primer paragraphs explaining the lesson at this level.
             */
            explain: string[];
            /**
             * Gap
             * @description Searched, but too few sentences were found.
             */
            gap: boolean;
            /**
             * Level
             * @enum {string}
             */
            level: "beginner" | "intermediate" | "technical";
        };
        /** MetadataRecord */
        MetadataRecord: {
            /** Fetched On */
            fetched_on: string | null;
            /** Field */
            field: string;
            /** Record Key */
            record_key: string;
            /**
             * Source
             * @enum {string}
             */
            source: "arxiv" | "openalex";
            /** Value */
            value: string;
        };
        /** OpenProblemDTO */
        OpenProblemDTO: {
            /** Frequency */
            frequency: number;
            /** Members */
            members: components["schemas"]["ProblemMemberDTO"][];
            /** Rank */
            rank: number;
            representative: components["schemas"]["ProblemMemberDTO"];
            /** Text */
            text: string;
        };
        /** OutlinePart */
        OutlinePart: {
            /** Gap */
            gap: string | null;
            /** Lessons */
            lessons: string[];
            /** Part */
            part: string;
            /** Title */
            title: string;
        };
        /** PaperDTO */
        PaperDTO: {
            /** Abs Url */
            abs_url: string | null;
            /** Abstract */
            abstract: string;
            /** Authors */
            authors: string[];
            /** Categories */
            categories: string[];
            /** Doi */
            doi: string | null;
            /** Id */
            id: string;
            /** Pdf Url */
            pdf_url: string | null;
            /** Primary Category */
            primary_category: string | null;
            /** Published At */
            published_at: string | null;
            /** Title */
            title: string;
            /** Year */
            year: number | null;
        };
        /** PaperDetailDTO */
        PaperDetailDTO: {
            /**
             * Evidence
             * @description The spans grounding `insight`, offsets into the current text; empty for a stale insight.
             */
            evidence: components["schemas"]["EvidenceDTO"][];
            /** @description The requested insight, else the newest current `ok` one, else the newest current one; None when every stored insight is stale. */
            insight: components["schemas"]["InsightDTO"] | null;
            /**
             * Insights
             * @description Every insight stored for the paper.
             */
            insights: components["schemas"]["InsightRefDTO"][];
            paper: components["schemas"]["PaperDTO"];
        };
        /** PapersPage */
        PapersPage: {
            /** Items */
            items: components["schemas"]["LandscapePaperDTO"][];
            /** Limit */
            limit: number;
            /** Offset */
            offset: number;
            /**
             * Total
             * @description Papers matching the filters, before paging.
             */
            total: number;
        };
        /** PassageLessonRefDTO */
        PassageLessonRefDTO: {
            /** Block Id */
            block_id: string;
            /**
             * Key
             * @description The lesson key.
             */
            key: string;
            /**
             * Topic
             * @description The slug of the course's topic.
             */
            topic: string;
            /**
             * Version
             * @description The lesson version.
             */
            version: number;
        };
        /** PassageQuoteDTO */
        PassageQuoteDTO: {
            /** Char End */
            char_end: number;
            /**
             * Char Start
             * @description Offset into the stored passage text.
             */
            char_start: number;
            /**
             * Kind
             * @description `research`: a Research block's quote; `reference`: the quote a Teaching sentence's support record shows.
             * @enum {string}
             */
            kind: "research" | "reference";
            /**
             * Quote
             * @description The quote exactly as the lesson shows it.
             */
            quote: string;
            /** Shown In */
            shown_in: components["schemas"]["PassageLessonRefDTO"][];
        };
        /**
         * PassageQuotesDTO
         * @description `GET /api/papers/{arxiv_id}/passages/{passage_id}`: what current lessons show of one
         *     passage of a paper's full text: its section path and the quotes, never anything else of
         *     the passage (sources policy section 3: quotes only).
         */
        PassageQuotesDTO: {
            /**
             * Cited By
             * @description Every block of a current lesson whose quote of the passage is served in `quotes`.
             */
            cited_by: components["schemas"]["PassageLessonRefDTO"][];
            /** Paper Id */
            paper_id: string;
            /** Passage Id */
            passage_id: number;
            /**
             * Quotes
             * @description Each distinct quote span a current lesson shows, by offset (at least one: a passage no current lesson quotes is 404).
             */
            quotes: components["schemas"]["PassageQuoteDTO"][];
            /** Section Path */
            section_path: string;
        };
        /** PrimerInfoDTO */
        PrimerInfoDTO: {
            /**
             * Ai Drafted
             * @description An AI assistant drafted the primer's text.
             */
            ai_drafted: boolean;
            /**
             * Reviewed
             * @description The owner has reviewed the primer's text.
             */
            reviewed: boolean;
            /** Sha256 */
            sha256: string;
            /** Version */
            version: number;
        };
        /**
         * ProblemDetail
         * @description An RFC 7807 problem, plus the machine-readable `code`.
         */
        ProblemDetail: {
            /**
             * Code
             * @description The stable error code a client branches on.
             */
            code: string;
            /**
             * Detail
             * @description A sentence for a person; never exception text.
             */
            detail: string;
            /**
             * Instance
             * @description The request path.
             */
            instance?: string | null;
            /**
             * Status
             * @description The HTTP status code.
             */
            status: number;
            /**
             * Title
             * @description A short, fixed summary of the problem type.
             */
            title: string;
            /**
             * Type
             * @description A URI naming the problem type (derived from `code`).
             */
            type: string;
        };
        /**
         * ProblemMemberDTO
         * @description One extracted limitation, with the quote that grounds it. Never generated.
         */
        ProblemMemberDTO: {
            /** Evidence Span Id */
            evidence_span_id: number;
            /** Insight Id */
            insight_id: number;
            /** Paper Id */
            paper_id: string;
            /** Quote */
            quote: string;
            /** Text */
            text: string;
        };
        /** ProvenanceDTO */
        ProvenanceDTO: {
            /** Embedding Model */
            embedding_model: string;
            /** Extraction Model */
            extraction_model: string;
            /** Extraction Prompt Version */
            extraction_prompt_version: string;
            /**
             * Generated At
             * Format: date-time
             */
            generated_at: string;
            /** Label Prompt Version */
            label_prompt_version: string;
            /** Landscape Model */
            landscape_model: string;
            /** Overview Prompt Version */
            overview_prompt_version: string;
        };
        /** SentenceEvidenceDTO */
        SentenceEvidenceDTO: {
            /** Char End */
            char_end: number;
            /**
             * Char Start
             * @description Offset of the sentence in the abstract.
             */
            char_start: number;
            /**
             * On Map
             * @description The paper is on the landscape the course was built from (`landscape_version`).
             */
            on_map: boolean;
            /**
             * Paper Id
             * @description arXiv id of the paper the sentence comes from.
             */
            paper_id: string;
            /**
             * Role
             * @enum {string}
             */
            role: "definition" | "motivation" | "mechanism" | "result" | "limitation" | "other";
            /**
             * Terms
             * @description The lesson's search terms the sentence contains.
             */
            terms: string[];
            /**
             * Text
             * @description The sentence, verbatim from the stored abstract.
             */
            text: string;
            /** Title */
            title: string;
            /** Year */
            year: number | null;
        };
        /** ShownCheck */
        ShownCheck: {
            /** Answer */
            answer: string | null;
            /**
             * Check Kind
             * @enum {string}
             */
            check_kind: "recall" | "apply" | "predict";
            /** Id */
            id: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            kind: "check";
            /**
             * Label
             * @enum {string}
             */
            label: "teaching" | "research" | "metadata" | "example" | "computed" | "gap" | "about";
            /**
             * Layer
             * @enum {string}
             */
            layer: "core" | "deeper" | "under_the_hood";
            /** Question */
            question: string | null;
            /** Sentence Support */
            sentence_support?: components["schemas"]["TeachingSupport"][];
            /** Sentences */
            sentences: string[];
        };
        /** ShownCode */
        ShownCode: {
            /** Id */
            id: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            kind: "code";
            /**
             * Label
             * @enum {string}
             */
            label: "teaching" | "research" | "metadata" | "example" | "computed" | "gap" | "about";
            /**
             * Layer
             * @enum {string}
             */
            layer: "core" | "deeper" | "under_the_hood";
            /** Lines */
            lines: string[];
            /** Sentence Support */
            sentence_support?: components["schemas"]["TeachingSupport"][];
            /** Sentences */
            sentences: string[];
        };
        /** ShownComparison */
        ShownComparison: {
            /** Header */
            header: (string | null)[];
            /** Id */
            id: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            kind: "comparison";
            /**
             * Label
             * @enum {string}
             */
            label: "teaching" | "research" | "metadata" | "example" | "computed" | "gap" | "about";
            /**
             * Layer
             * @enum {string}
             */
            layer: "core" | "deeper" | "under_the_hood";
            /** Rows */
            rows: (string | null)[][];
            /** Sentence Support */
            sentence_support?: components["schemas"]["TeachingSupport"][];
            /** Sentences */
            sentences: string[];
        };
        /**
         * ShownComputed
         * @description `paper_ids` in rank order, computed by the injected ranker, never written.
         */
        ShownComputed: {
            /** Id */
            id: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            kind: "computed";
            /**
             * Label
             * @enum {string}
             */
            label: "teaching" | "research" | "metadata" | "example" | "computed" | "gap" | "about";
            /**
             * Layer
             * @enum {string}
             */
            layer: "core" | "deeper" | "under_the_hood";
            /** Paper Ids */
            paper_ids: string[];
            /** Query */
            query: string;
            /**
             * Rule
             * @enum {string}
             */
            rule: "bm25" | "cosine" | "rrf";
            /** Sentences */
            sentences: string[];
        };
        /** ShownDiagram */
        ShownDiagram: {
            /**
             * Diagram Type
             * @enum {string}
             */
            diagram_type: "flow" | "sequence" | "architecture" | "timeline";
            /** Edges */
            edges: components["schemas"]["DiagramEdge"][];
            /** Id */
            id: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            kind: "diagram";
            /**
             * Label
             * @enum {string}
             */
            label: "teaching" | "research" | "metadata" | "example" | "computed" | "gap" | "about";
            /**
             * Layer
             * @enum {string}
             */
            layer: "core" | "deeper" | "under_the_hood";
            /** Nodes */
            nodes: components["schemas"]["ShownNode"][];
            /** Sentence Support */
            sentence_support?: components["schemas"]["TeachingSupport"][];
            /** Sentences */
            sentences: string[];
        };
        /** ShownExample */
        ShownExample: {
            /** Id */
            id: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            kind: "example";
            /**
             * Label
             * @enum {string}
             */
            label: "teaching" | "research" | "metadata" | "example" | "computed" | "gap" | "about";
            /**
             * Layer
             * @enum {string}
             */
            layer: "core" | "deeper" | "under_the_hood";
            /** Records */
            records: components["schemas"]["ComputeRecord"][];
            /** Sentences */
            sentences: string[];
        };
        /** ShownGap */
        ShownGap: {
            /** Id */
            id: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            kind: "gap";
            /**
             * Label
             * @enum {string}
             */
            label: "teaching" | "research" | "metadata" | "example" | "computed" | "gap" | "about";
            /**
             * Layer
             * @enum {string}
             */
            layer: "core" | "deeper" | "under_the_hood";
            /** Sentences */
            sentences: string[];
        };
        /** ShownMetadata */
        ShownMetadata: {
            /** Id */
            id: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            kind: "metadata";
            /**
             * Label
             * @enum {string}
             */
            label: "teaching" | "research" | "metadata" | "example" | "computed" | "gap" | "about";
            /**
             * Layer
             * @enum {string}
             */
            layer: "core" | "deeper" | "under_the_hood";
            /** Records */
            records: components["schemas"]["MetadataRecord"][];
            /** Sentences */
            sentences: string[];
        };
        /** ShownMisconception */
        ShownMisconception: {
            /** Belief */
            belief: string | null;
            /** Correction */
            correction: string | null;
            /** Id */
            id: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            kind: "misconception";
            /**
             * Label
             * @enum {string}
             */
            label: "teaching" | "research" | "metadata" | "example" | "computed" | "gap" | "about";
            /**
             * Layer
             * @enum {string}
             */
            layer: "core" | "deeper" | "under_the_hood";
            /** Sentence Support */
            sentence_support?: components["schemas"]["TeachingSupport"][];
            /** Sentences */
            sentences: string[];
        };
        /** ShownNode */
        ShownNode: {
            /** Id */
            id: string;
            /** Text */
            text: string | null;
        };
        /** ShownProse */
        ShownProse: {
            /** Id */
            id: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            kind: "prose";
            /**
             * Label
             * @enum {string}
             */
            label: "teaching" | "research" | "metadata" | "example" | "computed" | "gap" | "about";
            /**
             * Layer
             * @enum {string}
             */
            layer: "core" | "deeper" | "under_the_hood";
            /** Sentence Support */
            sentence_support?: components["schemas"]["TeachingSupport"][];
            /** Sentences */
            sentences: string[];
        };
        /** ShownResearch */
        ShownResearch: {
            /** Abstract */
            abstract: boolean;
            /** Abstract Sha256 */
            abstract_sha256: string | null;
            /** Char End */
            char_end: number;
            /** Char Start */
            char_start: number;
            /** Id */
            id: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            kind: "research";
            /**
             * Label
             * @enum {string}
             */
            label: "teaching" | "research" | "metadata" | "example" | "computed" | "gap" | "about";
            /**
             * Layer
             * @enum {string}
             */
            layer: "core" | "deeper" | "under_the_hood";
            /** Paper Id */
            paper_id: string;
            /** Passage Id */
            passage_id: number | null;
            /** Quote */
            quote: string;
            /** Sentences */
            sentences: string[];
            /** Short Name */
            short_name: string | null;
            /** Source Id */
            source_id: number | null;
        };
        /** ShownSteps */
        ShownSteps: {
            /** Id */
            id: string;
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            kind: "steps";
            /**
             * Label
             * @enum {string}
             */
            label: "teaching" | "research" | "metadata" | "example" | "computed" | "gap" | "about";
            /**
             * Layer
             * @enum {string}
             */
            layer: "core" | "deeper" | "under_the_hood";
            /** Sentence Support */
            sentence_support?: components["schemas"]["TeachingSupport"][];
            /** Sentences */
            sentences: string[];
        };
        /** ShownWidget */
        ShownWidget: {
            /** Id */
            id: string;
            /** Inputs */
            inputs: {
                [key: string]: unknown;
            };
            /**
             * @description discriminator enum property added by openapi-typescript
             * @enum {string}
             */
            kind: "widget";
            /**
             * Label
             * @enum {string}
             */
            label: "teaching" | "research" | "metadata" | "example" | "computed" | "gap" | "about";
            /**
             * Layer
             * @enum {string}
             */
            layer: "core" | "deeper" | "under_the_hood";
            /** Sentences */
            sentences: string[];
            /**
             * Widget
             * @enum {string}
             */
            widget: "cosine-playground" | "bm25-explorer" | "chunk-splitter" | "rank-fusion" | "hybrid-walkthrough" | "rerank-demo" | "metrics-calculator";
        };
        /** SupportDTO */
        SupportDTO: {
            /** Paper Id */
            paper_id: string;
            /** Source Insight Ids */
            source_insight_ids: number[];
            /** Target Insight Ids */
            target_insight_ids: number[];
        };
        /**
         * SupportRecord
         * @description A Teaching·referenced sentence's support: the checker found the passage supports it.
         */
        SupportRecord: {
            /** Char End */
            char_end?: number | null;
            /** Char Start */
            char_start?: number | null;
            /**
             * Method
             * @default model_check
             * @constant
             */
            method: "model_check";
            /** Passage Id */
            passage_id: number;
            /** Reference Quote */
            reference_quote?: string | null;
            /**
             * Verdict
             * @default supports
             * @constant
             */
            verdict: "supports";
        };
        /** TeachingSupport */
        TeachingSupport: {
            /**
             * Support
             * @enum {string}
             */
            support: "referenced" | "standard";
            /** Support Checked */
            support_checked: boolean;
            /** Support Records */
            support_records?: components["schemas"]["SupportRecord"][];
        };
        /** ThemeDTO */
        ThemeDTO: {
            /** Coherence */
            coherence: number | null;
            /** Concept Ids */
            concept_ids: number[];
            /** Concept Labels */
            concept_labels: string[];
            /** Description */
            description: string;
            /** Distinguishes From */
            distinguishes_from?: string | null;
            /** Fallback Basis */
            fallback_basis?: ("concepts" | "top_paper_title" | "theme_number") | null;
            /** Id */
            id: number;
            /**
             * Label Source
             * @enum {string}
             */
            label_source: "llm" | "llm_retry" | "fallback";
            /** Paper Ids */
            paper_ids: string[];
            /** Rank */
            rank: number;
            /** Title */
            title: string;
        };
        /** TimelineBucketDTO */
        TimelineBucketDTO: {
            /** Count */
            count: number;
            /** New Concepts */
            new_concepts: components["schemas"]["ConceptRefDTO"][];
            /** Top Paper Ids */
            top_paper_ids: string[];
            /** Year */
            year: number;
        };
        /** TopicSummary */
        TopicSummary: {
            /**
             * Generated At
             * Format: date-time
             */
            generated_at: string;
            /** Landscape Id */
            landscape_id: number;
            /** Paper Count */
            paper_count: number;
            /** Slug */
            slug: string;
            /** Topic */
            topic: string;
            /** Version */
            version: number;
        };
        /** TryHitDTO */
        TryHitDTO: {
            /** Paper Id */
            paper_id: string;
            /** Title */
            title: string;
            /** Year */
            year: number | null;
        };
        /** TryItDTO */
        TryItDTO: {
            /** Bm25 B */
            bm25_b: number;
            /** Bm25 K1 */
            bm25_k1: number;
            /** Embedding Model */
            embedding_model: string;
            /**
             * Papers
             * @description Papers searched: the course's papers with an abstract.
             */
            papers: number;
            /** Queries */
            queries: components["schemas"]["TryQueryDTO"][];
            /** Rrf K */
            rrf_k: number;
            /** Top */
            top: number;
        };
        /** TryQueryDTO */
        TryQueryDTO: {
            /**
             * Both
             * @description Top papers by reciprocal rank fusion of the two.
             */
            both: components["schemas"]["TryHitDTO"][];
            /**
             * Keyword
             * @description Top papers by BM25 over title and abstract.
             */
            keyword: components["schemas"]["TryHitDTO"][];
            /**
             * Meaning
             * @description Top papers by embedding similarity.
             */
            meaning: components["schemas"]["TryHitDTO"][];
            /** Query */
            query: string;
            /**
             * Shared
             * @description Papers in both the keyword and the meaning lists.
             */
            shared: number;
        };
        /** ValidationError */
        ValidationError: {
            /** Context */
            ctx?: Record<string, never>;
            /** Input */
            input?: unknown;
            /** Location */
            loc: (string | number)[];
            /** Message */
            msg: string;
            /** Error Type */
            type: string;
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    get_concept_api_concepts__slug__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ConceptDTO"];
                };
            };
            /** @description Not Found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Unprocessable Entity */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
        };
    };
    get_course_outline_api_courses__slug__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                /** @description The topic's slug. */
                slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CourseOutlineDTO"];
                };
            };
            /** @description Not Found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Gone */
            410: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Unprocessable Entity */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
        };
    };
    get_lesson_api_courses__slug__lessons__scope___lesson_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                /** @description The topic's slug. */
                slug: string;
                /** @description `library` for a shared library lesson, else the topic's slug. */
                scope: string;
                /** @description A library concept's slug, or the topic lesson's id. */
                lesson_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LessonDocument"];
                };
            };
            /** @description Not Found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Gone */
            410: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Unprocessable Entity */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
        };
    };
    health_api_health_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HealthResponse"];
                };
            };
        };
    };
    get_job_api_jobs__job_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                job_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobStatusDTO"];
                };
            };
            /** @description Not Found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Unprocessable Entity */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
        };
    };
    cancel_job_api_jobs__job_id__delete: {
        parameters: {
            query?: never;
            header?: {
                /** @description The `cancel_token` the job's creating request was given. */
                "X-Cancel-Token"?: string | null;
            };
            path: {
                job_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Forbidden */
            403: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Not Found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Unprocessable Entity */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
        };
    };
    create_landscape_api_landscapes_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["CreateLandscapeRequest"];
            };
        };
        responses: {
            /** @description A current landscape exists. */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LandscapeCached"];
                };
            };
            /** @description A job builds it; poll the job. */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["JobAccepted"];
                };
            };
            /** @description Conflict */
            409: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Unprocessable Entity */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Too Many Requests */
            429: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Service Unavailable */
            503: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
        };
    };
    get_landscape_api_landscapes__slug__get: {
        parameters: {
            query?: {
                /** @description A past version; default: current. */
                version?: number | null;
            };
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LandscapeDTO"];
                };
            };
            /** @description Not Found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Gone */
            410: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Unprocessable Entity */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
        };
    };
    get_course_api_landscapes__slug__course_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CourseDTO"];
                };
            };
            /** @description Not Found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Gone */
            410: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_graph_api_landscapes__slug__graph_get: {
        parameters: {
            query?: {
                /** @description A past version; default: current. */
                version?: number | null;
                /** @description Concept nodes kept (papers always are). */
                max_nodes?: number | null;
                /** @description Comma-separated concept kinds. */
                kinds?: string | null;
            };
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["GraphDTO"];
                };
            };
            /** @description Not Found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Gone */
            410: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Unprocessable Entity */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
        };
    };
    get_papers_api_landscapes__slug__papers_get: {
        parameters: {
            query?: {
                /** @description A past version; default: current. */
                version?: number | null;
                theme_id?: number | null;
                role?: string | null;
                limit?: number;
                offset?: number;
            };
            header?: never;
            path: {
                slug: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PapersPage"];
                };
            };
            /** @description Not Found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Gone */
            410: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Unprocessable Entity */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
        };
    };
    get_paper_api_papers__arxiv_id__get: {
        parameters: {
            query?: {
                insight_id?: number | null;
            };
            header?: never;
            path: {
                arxiv_id: string;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PaperDetailDTO"];
                };
            };
            /** @description Not Found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Unprocessable Entity */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
        };
    };
    get_passage_api_papers__arxiv_id__passages__passage_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                /** @description An arXiv id. */
                arxiv_id: string;
                passage_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PassageQuotesDTO"];
                };
            };
            /** @description Not Found */
            404: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
            /** @description Unprocessable Entity */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
        };
    };
    list_topics_api_topics_get: {
        parameters: {
            query?: {
                limit?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["TopicSummary"][];
                };
            };
            /** @description Unprocessable Entity */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ProblemDetail"];
                    "application/problem+json": unknown;
                };
            };
        };
    };
}
