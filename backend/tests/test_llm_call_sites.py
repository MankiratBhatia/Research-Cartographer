"""The LLM call boundary (plan section 13.3).

Every LLM call site is inside `app/extraction/` or `app/landscape/labeller.py` /
`app/landscape/narrator.py`. `app/pipeline/` builds the client and hands it down (wiring),
but never calls it. Checked on the syntax tree, so a comment or a string cannot trip it.
"""

from __future__ import annotations

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"

# Files that may call the model (`complete_json`).
CALL_SITES = {
    "extraction/extractor.py",
    "landscape/labeller.py",
    "landscape/narrator.py",
}
# Files that may import the client or a provider: the call sites, the rest of extraction
# (its runner drives the extractor), and the pipeline stages that wire a client in.
IMPORTERS = ("extraction/", "pipeline/", "landscape/labeller.py", "landscape/narrator.py")
GUARDED_MODULES = ("app.llm.client", "app.llm.providers")


def _sources() -> list[tuple[str, ast.Module]]:
    found = []
    for path in sorted(APP.rglob("*.py")):
        relative = path.relative_to(APP).as_posix()
        if not relative.startswith("llm/"):
            found.append((relative, ast.parse(path.read_text(encoding="utf-8"))))
    return found


def _imports(tree: ast.Module) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
        elif isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
    return modules


def _calls_the_model(tree: ast.Module) -> bool:
    return any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "complete_json"
        for node in ast.walk(tree)
    )


def test_the_model_is_called_only_from_the_allowed_files():
    callers = {name for name, tree in _sources() if _calls_the_model(tree)}
    assert callers <= CALL_SITES, f"LLM call outside the boundary: {sorted(callers - CALL_SITES)}"
    assert "extraction/extractor.py" in callers  # the check sees real call sites


def test_the_client_and_providers_are_imported_only_where_allowed():
    offenders = [
        name
        for name, tree in _sources()
        if any(m.startswith(GUARDED_MODULES) for m in _imports(tree))
        and not name.startswith(IMPORTERS)
    ]
    assert offenders == []


def test_pure_packages_never_import_the_llm_layer():
    """`app/graph` has no LLM at all; in `app/landscape` only the two call sites do."""
    offenders = [
        name
        for name, tree in _sources()
        if (name.startswith("graph/") or name.startswith("landscape/"))
        and name not in CALL_SITES
        and any(m == "app.llm" or m.startswith("app.llm.") for m in _imports(tree))
    ]
    assert offenders == []
