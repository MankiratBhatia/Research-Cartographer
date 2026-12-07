"""Build a topic's A4 course: `make course-build TOPIC="rag"` (learning step A4.4).

Run from the repo root with the backend venv active, after the topic has a current landscape
and its development-session files exist: data/curriculum/concepts.yaml, the library lessons in
data/curriculum/lessons/, the outline data/courses/<slug>/outline.yaml and the topic's lessons in
data/courses/<slug>/lessons/. Makes NO model request, no network call and no job: every lesson
is verified by code, every Teaching sentence stays "standard, not checked", the course is stored
in one transaction and written to data/out/<slug>.course2.json. An unchanged re-run stores
nothing.

It refuses to start unless HF_HUB_OFFLINE=1 is set (`make course-build` sets it): the embedding
model must already be cached and is never downloaded. Failures print one fixed line and exit
non-zero, never a traceback.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from collections import Counter  # noqa: E402

from sqlalchemy.exc import IntegrityError  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.core.topic import TopicError  # noqa: E402
from app.ml.embedder import get_embedder  # noqa: E402
from app.pipeline.course_build import (  # noqa: E402
    CourseBuildError,
    CourseBuildReport,
    CourseFileNotWritten,
    CourseNotReady,
    build_course,
)
from app.storage.db import make_engine  # noqa: E402
from app.storage.models import utcnow  # noqa: E402


def render(r: CourseBuildReport) -> str:
    state = "reused (inputs unchanged; nothing stored)" if r.reused else "built"
    cov = r.document.coverage
    lines = [
        f"topic '{r.slug}'  course v{r.version} {state}  (no model requests, no job)",
        f"lessons: {cov.lessons} ({cov.shared} shared library lessons)  "
        f"part gaps: {cov.part_gaps} of 14  needs review: {cov.needs_review}",
        f"stored now: {', '.join(r.lessons_stored) or 'none'}",
        f"reused: {', '.join(r.lessons_reused) or 'none'}",
    ]
    if r.reordered:
        lines.append("outline: reordered so every prerequisite comes first")
    for problem in r.plan_problems:
        lines.append(f"plan: {problem}")
    lines.append(
        "reference sources: "
        + (", ".join(r.reference_papers) or "none (Teaching support cannot be referenced)")
    )
    if r.reference_missing:
        lines.append(f"  allow-listed but no stored full text: {', '.join(r.reference_missing)}")
    if not r.reused:
        lines.append(f"passages over the embedder's 512 tokens: {r.long_passages}")
    for key, lesson in r.lessons.items():
        reasons = ", ".join(lesson.needs_review_reasons) or "-"
        lines.append(
            f"  {key:<32} v{lesson.version}  {lesson.support_state:<13} "
            f"quotes {lesson.footer.quotes}  needs review: {reasons}"
        )
    outcomes = Counter((e.rule, e.outcome) for e in r.verification_log)
    if outcomes:
        lines.append(
            "verification log: "
            + ", ".join(f"{rule}/{outcome} {n}" for (rule, outcome), n in sorted(outcomes.items()))
        )
    if r.out_path is not None:
        lines.append(f"wrote {r.out_path}")
    lines.append(f"{r.seconds:.1f}s")
    return "\n".join(lines)


OFFLINE_REQUIRED = (
    "refused: set HF_HUB_OFFLINE=1 (or use `make course-build`): the embedding model must be "
    "cached already and is never downloaded"
)
FILE_NOT_WRITTEN = (
    "error: the course is stored but its file could not be written; the next run reuses the "
    "stored course and writes the file again"
)
RACE = (
    "error: another build stored this course at the same time; nothing from this run was "
    "stored; run it again to reuse that course"
)
IO_FAILED = "error: a file could not be read or written; nothing was stored; run it again"


def main(topic: str) -> int:
    # The script entry point is the one place that reads the environment for this (CLAUDE.md:
    # app modules go through `get_settings()`); huggingface_hub reads the same variable.
    if os.environ.get("HF_HUB_OFFLINE") != "1":
        print(OFFLINE_REQUIRED, file=sys.stderr)
        return 2
    settings = get_settings()
    engine = make_engine()
    with Session(engine) as session:
        try:
            report = build_course(
                topic,
                session,
                settings=settings,
                client_factory=None,
                embedder=get_embedder(),
                now=utcnow(),
            )
        except CourseNotReady as exc:
            print(f"not ready ({type(exc).__name__}): {exc} {exc.detail}", file=sys.stderr)
            return 1
        except CourseFileNotWritten:
            print(FILE_NOT_WRITTEN, file=sys.stderr)
            return 1
        except IntegrityError:
            print(RACE, file=sys.stderr)
            return 1
        except (CourseBuildError, TopicError) as exc:
            print(f"error ({type(exc).__name__}): {exc}", file=sys.stderr)
            return 1
        except OSError:
            print(IO_FAILED, file=sys.stderr)
            return 1
    print(render(report))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Build a topic's A4 course from development-session files. Makes no "
        "model request."
    )
    parser.add_argument("topic", help='topic text, e.g. "rag"')
    args = parser.parse_args()
    sys.exit(main(args.topic))
