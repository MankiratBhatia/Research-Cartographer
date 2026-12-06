"""Learning step A3 layering (`docs/PHASE_8_LEARNING_A3_PLAN.md`, section 3), on the syntax tree.

- `app/sources/` imports only `app.sources.*`, `app.config`, `app.ingestion.cache`
  (`ResponseCache`) and `app.ingestion.arxiv_client` (`RateLimiter`, `get_default_limiter`),
  plus the standard library, `httpx` and `structlog`: never storage, the learning layer, the
  model client or any model.
- `app/pipeline/{fulltext,foundations,references}.py` import storage, `app.sources`,
  `app.ingestion`, `app.ml` (and the config and topic helpers), never `app.llm`. This row is
  needed because `tests/test_llm_call_sites.py` lets all of `app/pipeline/` import the client.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
SOURCES_APP = ("app.sources", "app.config", "app.ingestion.cache", "app.ingestion.arxiv_client")
SOURCES_THIRD_PARTY = {"httpx", "structlog"}
ARXIV_CLIENT_NAMES = {"RateLimiter", "get_default_limiter"}
STAGES = ("fulltext.py", "foundations.py", "references.py")
STAGE_APP = (
    "app.storage",
    "app.sources",
    "app.ingestion",
    "app.ml",
    "app.config",
    "app.core.topic",
    "app.pipeline.foundations",
    "app.pipeline.fulltext",
)


def imports(path: Path) -> list[tuple[str, list[str]]]:
    """(module, imported names) for every import in the file."""
    found: list[tuple[str, list[str]]] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.append((node.module, [a.name for a in node.names]))
        elif isinstance(node, ast.Import):
            found.extend((a.name, []) for a in node.names)
    return found


def _top(module: str) -> str:
    return module.split(".", 1)[0]


def test_the_sources_package_imports_only_what_it_may() -> None:
    files = sorted((APP / "sources").glob("*.py"))
    assert len(files) >= 8  # the check sees the package
    offenders: dict[str, list[str]] = {}
    for path in files:
        bad = []
        for module, names in imports(path):
            if module.startswith("app"):
                if not module.startswith(SOURCES_APP):
                    bad.append(module)
                elif module == "app.ingestion.arxiv_client" and not set(names) <= (
                    ARXIV_CLIENT_NAMES
                ):
                    bad.append(f"{module}: {sorted(set(names) - ARXIV_CLIENT_NAMES)}")
            elif _top(module) not in sys.stdlib_module_names | SOURCES_THIRD_PARTY:
                bad.append(module)
        if bad:
            offenders[path.name] = bad
    assert offenders == {}


def test_the_source_stages_never_import_the_model_client() -> None:
    offenders: dict[str, list[str]] = {}
    for name in STAGES:
        modules = [m for m, _ in imports(APP / "pipeline" / name)]
        bad = [m for m in modules if m.startswith("app") and not m.startswith(STAGE_APP)]
        bad += [m for m in modules if m == "app.llm" or m.startswith("app.llm.")]
        if bad:
            offenders[name] = bad
    assert offenders == {}


def test_the_stages_cannot_reach_the_phase_6_sanitiser() -> None:
    """`sanitise()` belongs to prompt and display copies only (policy section 7)."""
    files = [APP / "pipeline" / n for n in STAGES] + sorted((APP / "sources").glob("*.py"))
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        modules = [m for m, _ in imports(path)]
        assert not any(m.startswith("app.landscape") for m in modules), path.name
        calls = [
            node.func.id if isinstance(node.func, ast.Name) else node.func.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name | ast.Attribute)
        ]
        assert "sanitise" not in calls, path.name
