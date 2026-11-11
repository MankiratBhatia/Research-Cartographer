---
name: phase-review
description: Review an implementation plan, phase, feature, specification, or major task of the Research Cartographer roadmap before any coding begins. Use when the user asks to review, audit, sanity-check, or assess readiness of a phase (e.g. "review Phase 4") or a specific task from docs/IMPLEMENTATION_PLAN.md. Read-only: produces a structured report with a readiness verdict and never implements recommendations without explicit approval.
---

# Phase review

Use this workflow whenever the user asks you to review a plan, phase, feature, specification, or major task of Research Cartographer before it is built. The input is a phase number, a task name, or a pasted spec. If it is ambiguous which one, ask. Follow every step in order.

## 1. Read-only rules

During the whole review:

- Do not edit, create, or delete files. Do not install dependencies, run migrations, commit, push, create branches or PRs, or make network requests.
- Only inspect: read files, search, `git status` / `git log` / `git diff`, and `git ls-files`. Do not run tests, linters, or any command that writes files, touches `data/app.db`, or hits an external service. If a check would need to run to settle a question, record it as an open question instead of running it.
- Never implement a recommendation, even a trivial one, until the user explicitly approves it.

## 2. Read before judging

Read all of these before forming any opinion:

- `CLAUDE.md` (architecture, layering rules, phase state, known risks and future requirements).
- The relevant sections of `docs/IMPLEMENTATION_PLAN.md`, the source of truth for the roadmap: the phase in §20, the matching items in §26 (definition of done), §27 (checklist) and §28 (strict build order), plus every design section the phase cites (data model, pipeline, security, evaluation, risks).
- Any closeout or design docs under `docs/` for earlier phases (for example `docs/PHASE_3_CLOSEOUT.md`).
- The existing code the task builds on or touches (`backend/app/...`), its migrations (`backend/alembic/`), and its tests (`backend/tests/`, `eval/` where relevant).
- Declared-but-unused settings and config (`app/config.py`, `config/*.yaml`) that the task would start using.

Mark every statement in your report with its basis: **Verified** (you saw it in a file, with the path and section or line) or **Assumption** (inferred, not confirmed). Do not present an assumption as a finding.

## 3. Check prerequisites first

- Confirm each earlier phase the task depends on is actually implemented, not only listed as done. Compare the plan's build order (§28) with the code, tests, and migrations on disk.
- List every "must happen before this phase" item in `CLAUDE.md` (Known Risks and Future Requirements) and the plan, and state for each whether it is built, partly built, or missing.
- If a prerequisite is missing, say so before anything else. Do not recommend starting the task until it is resolved or explicitly deferred by the user.

## 4. Evaluate the design

Judge the task against what the repo and plan actually say, covering whichever of these apply:

- **Architecture and layering**: dependencies point downward only; `app/main.py` is the only wiring point; config only via `get_settings()`.
- **Implementation order**: whether steps respect the dependency-strict build order and avoid implementing future phases early.
- **Data and migrations**: new tables or columns need a new Alembic revision (never an edit to an existing one); repositories flush but never commit; drift test coverage.
- **Failure handling**: job state machine transitions, rollback behavior, retries, partial results, recovery of abandoned work.
- **Security and cost**: secrets handling, untrusted input (LLM and arXiv text), rate limits, spend limits, logging of sensitive data.
- **Evidence rules**: claims span-verified against real text; ungroundable claims dropped, not softened.
- **Testing strategy**: tests never touch the network; live tests marked `@pytest.mark.live`; fakes and fixtures to reuse; whether the plan's tests would catch the failures it worries about.
- **Complexity**: parts that are heavier than the stated goal needs, or that duplicate something already in the code.
- **Definition of done**: whether §26 and the plan's acceptance items are measurable as written.

Do not invent requirements. If you want something the documents do not ask for, label it a recommendation, not a requirement.

## 5. Report

Present a structured report with these sections:

1. **Scope reviewed**: what was reviewed and which documents and code were read.
2. **Prerequisite status**: each prerequisite with built / partial / missing and the evidence.
3. **What should stay unchanged**: parts of the plan or code that are sound, with a short reason.
4. **Findings**: each with an ID, a severity (**Blocker**, **Essential**, **Optional**), a basis (**Verified** or **Assumption**), file or section references, and what is wrong or missing. Cover missing requirements, design flaws, contradictions between documents or between plan and code, unnecessary complexity, risks, and test gaps.
5. **Recommended changes**: for each, the reason and whether it is an essential fix or an optional suggestion. Separate explicit requirements from your own recommendations.
6. **Implementation sequence**: ordered steps, revised from the plan only where the review justifies it.
7. **Affected files**: files to create or modify, including any new Alembic revision and tests.
8. **Acceptance criteria**: concrete, checkable conditions, including the commands that would verify them (to be run later, not now).
9. **Open questions and assumptions**: what you could not verify and what the user must decide.
10. **Readiness verdict**: one of **Ready**, **Ready after essential fixes**, or **Not ready (prerequisites missing)**, with a one-paragraph justification.

Adapt the depth to the task: a small task gets a short report with the irrelevant sections marked "none". Be specific and concise; do not pad.

## 6. Finish

- Stop after the report. Do not start implementing, and do not commit or run any Git operation that changes state.
- End by asking the user which recommendations, if any, to approve, and whether to proceed to implementation (for example with the `phase-implementation` skill). Earlier approval for one action does not carry over to another.
