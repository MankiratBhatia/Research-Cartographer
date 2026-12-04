"""Build a topic's concept course: `make course TOPIC="rag" [FORCE=1]`.

Run from the repo root with the backend venv active, after the topic has a current
landscape and a primer in data/primers/<slug>.yaml. Makes NO model request and no network
call: it splits the stored abstracts of the topic's whole search pool (and of the primer's
related topics) into sentences, picks each lesson's evidence by fixed rules, stores the
course and writes data/out/<slug>.course.json. An unchanged re-run stores nothing.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from sqlalchemy.orm import Session  # noqa: E402

from app.core.topic import TopicError  # noqa: E402
from app.learn.primer import PrimerError  # noqa: E402
from app.pipeline.course import CourseError, CourseReport, build_topic_course  # noqa: E402
from app.storage.db import make_engine  # noqa: E402


def render(r: CourseReport) -> str:
    state = "reused (inputs unchanged; nothing stored)" if r.reused else "built"
    lines = [
        f"topic '{r.slug}'  course v{r.version} {state}  (no model requests)",
        "primer: " + ("reviewed" if r.primer_reviewed else "NOT REVIEWED YET"),
        f"scope: {', '.join(r.scope_topics)}"
        + (f"  (not stored: {', '.join(r.missing_topics)})" if r.missing_topics else ""),
        f"papers: {r.papers_in_scope} in scope, {r.papers_with_abstract} with an abstract, "
        f"{r.papers_indexed} indexed now",
        f"sentences: {r.sentences}",
        f"lessons: {r.lessons}  gaps: {r.gaps}  concepts with evidence: {r.concepts_shown}",
    ]
    if r.out_path is not None:
        lines.append(f"wrote {r.out_path}")
    lines.append(f"{r.seconds:.1f}s")
    return "\n".join(lines)


def main(topic: str, *, force: bool) -> int:
    engine = make_engine()
    with Session(engine) as session:
        try:
            report = build_topic_course(topic, session, force=force)
        except (CourseError, PrimerError, TopicError) as exc:
            print(f"error ({type(exc).__name__}): {exc}", file=sys.stderr)
            return 1
    print(render(report))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Build a topic's concept course from its primer and stored abstracts. "
        "Makes no model request."
    )
    parser.add_argument("topic", help='topic text, e.g. "rag"')
    parser.add_argument("--force", action="store_true", help="store a new version anyway")
    args = parser.parse_args()
    sys.exit(main(args.topic, force=args.force))
