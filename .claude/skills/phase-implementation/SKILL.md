---
name: phase-implementation
description: Implement a single, explicitly requested phase or task of the Research Cartographer roadmap. Use when the user asks to build, continue, or implement a phase (e.g. "implement Phase 3") or a specific task from docs/IMPLEMENTATION_PLAN.md. Enforces read-first, scoped changes, tests, honest reporting, and no commits or destructive actions without permission.
---

# Phase implementation

Use this workflow whenever the user asks you to implement a phase or task of Research Cartographer. Follow every step in order.

## 1. Read before changing anything

- Read `CLAUDE.md` (architecture, layering rules, commands, testing notes).
- Read the relevant section of `docs/IMPLEMENTATION_PLAN.md`, the source of truth for the roadmap. Check that the phase's dependencies are already implemented.
- Read the existing code the task touches or builds on, plus its tests, so new code matches surrounding style, naming, and idiom.
- Do not start editing until you have done all three.

## 2. Scope: only what was asked

- Implement only the phase or task the user explicitly requested. If the request is ambiguous about which phase or task, ask.
- Do not implement future phases, even partially or "to prepare". Fields and config declared ahead of their phase stay unused until that phase.
- Do not do unrelated refactoring, renames, or cleanups. If you notice something worth fixing, mention it in the final report instead.
- Do not add dependencies unless the task truly requires them. If one is needed, say why and get approval first.
- Respect the layering rule in `CLAUDE.md` (dependencies point downward only; `app/main.py` is the only place that wires layers together).

## 3. Plan before substantial changes

Before making substantial changes (new modules, schema changes, multi-file edits), tell the user:

- the implementation plan, in a few concise steps;
- the files you will create or modify;
- any decisions, risks, or assumptions (e.g. a new Alembic revision is needed, a new dependency).

For a trivial change, a one-line statement of intent is enough. If the plan involves a destructive or irreversible step, or a real design choice that is the user's to make, wait for their go-ahead.

## 4. Implement

- Keep changes minimal and focused on the requested scope.
- Follow project style: ruff line length 100, double quotes, fully typed defs (mypy `disallow_untyped_defs`).
- Schema changes get a new Alembic revision, never an edit to an existing one.
- Config goes through `get_settings()` only. Tests must never touch the network; anything hitting a real external API must be marked `@pytest.mark.live`.

## 5. Tests and checks

- Add or update tests for the behavior you implemented or changed.
- Run the relevant checks from the repo root with the backend venv activated: targeted `pytest` first, then `make check` (lint + typecheck + test) when the work is complete. If a check cannot run, say so.
- Fix failures caused by your changes. Do not weaken or delete tests to make them pass.

## 6. Honest reporting

- Never claim tests, lint, or type checks passed unless you actually ran them in this session and saw the result.
- Report real output: pass/fail counts, failures, and errors as they occurred. If something was skipped or not run, say so explicitly.

## 7. Permissions and safety

Never do any of the following without the user's explicit permission for that specific action:

- `git commit`, `git push`, creating branches or PRs, or amending/rewriting history;
- deleting files, data, databases (e.g. `data/app.db`), caches, or migrations;
- destructive commands such as `rm -rf`, `git reset --hard`, `git clean`, dropping tables, or downgrading migrations;
- running commands that hit external services beyond what the task needs (live arXiv checks are manual and opt-in).

Earlier approval for one action does not carry over to another.

## 8. Final review and report

Before finishing:

1. Review the diff with `git status` and `git diff` (include new untracked files). Confirm it contains only intended changes, with no stray files, debug code, or out-of-scope edits.
2. Report to the user:
   - **Files changed**: created, modified, and (if any) deleted, each with a one-line purpose;
   - **Tests and checks run**: the exact commands;
   - **Actual results**: real outcomes, including failures or checks not run;
   - **Remaining issues**: known gaps, follow-ups, assumptions, and anything out of scope you noticed.
3. Leave the changes uncommitted and ask whether the user wants to commit.
