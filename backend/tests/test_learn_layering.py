"""R3.2 step B0: `app/learn` is pure. It never touches a session, the settings, the network
or a model (try-it takes vectors the pipeline computed); the database work is in
`app/pipeline/course.py`. Checked on the syntax tree."""

from __future__ import annotations

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
ALLOWED_APP = ("app.learn", "app.ml.bm25", "app.storage.models")
# A4.5 (learning plan A4 section 3.1): the three model call sites may also import `app.llm`.
MODEL_CALL_SITES = {"planner.py", "writer.py", "checker.py"}
ALLOWED_OTHER = {
    "__future__",
    "collections",
    "collections.abc",
    "dataclasses",
    "datetime",
    "hashlib",
    "heapq",  # A4.3 curriculum.py: topological order
    "json",  # A4.3 verify.py and assemble.py: the canonical form
    "math",  # A4.3 compute.py and verify.py
    "unicodedata",  # A4.3 spans.py and blocks.py: NFKC and character categories
    "pathlib",
    "re",
    "typing",
    "yaml",
    "pydantic",
    "numpy",  # tryit.py: ranking arithmetic only
}


def imports(path: Path) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
        elif isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
    return found


def test_the_learning_layer_imports_only_what_it_may() -> None:
    files = sorted((APP / "learn").glob("*.py"))
    assert len(files) >= 5  # the check sees the package
    offenders = {
        f.name: sorted(
            m
            for m in imports(f)
            if not (
                m.startswith(ALLOWED_APP)
                or m in ALLOWED_OTHER
                or (f.name in MODEL_CALL_SITES and m.startswith("app.llm."))
            )
        )
        for f in files
    }
    assert {k: v for k, v in offenders.items() if v} == {}


def test_the_course_document_depends_on_pydantic_only() -> None:
    assert imports(APP / "learn" / "dto.py") <= {"__future__", "datetime", "typing", "pydantic"}


def test_the_router_only_reads_courses() -> None:
    source = (APP / "api" / "routers" / "landscapes.py").read_text(encoding="utf-8")
    assert "build_topic_course" not in source
    assert "load_course" in source
