"""Learning step A4.3: the pure core's import rules and closed sets.

`docs/PHASE_8_LEARNING_A4_PLAN.md` section 3.1: the A4 modules of `app/learn/` import only
`app.learn.*`, `app.ml.bm25`, `app.config`, Pydantic, PyYAML, NumPy and the standard library:
never storage, `app.sources`, `app.llm`, a session or the network. `spans.py` imports only the
standard library. None reads the clock. The three model-call modules (`planner.py`,
`writer.py`, `checker.py`) may import `app.llm` too, never storage. Checked on the syntax
tree. The closed sets are pinned equal to the storage enums here, because `app.learn` may not
import storage.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path
from typing import get_args

from app.learn import blocks, compute, curriculum
from app.storage.models import ClaimLabel, CurriculumKind, SupportMethod, SupportVerdict

APP = Path(__file__).resolve().parents[1] / "app"
A4_MODULES = (
    "spine.py",
    "curriculum.py",
    "blocks.py",
    "lessonfile.py",
    "compute.py",
    "retrieve.py",
    "spans.py",
    "verify.py",
    "outline.py",
    "assemble.py",
)
ALLOWED_APP = ("app.learn", "app.ml.bm25", "app.config")
THIRD_PARTY = {"pydantic", "yaml", "numpy"}
CLOCK = {"now", "today", "utcnow", "time", "monotonic", "perf_counter"}


def _imports(path: Path) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.module:
            found.append(node.module)
        elif isinstance(node, ast.Import):
            found.extend(a.name for a in node.names)
    return found


def test_the_a4_modules_import_only_what_they_may() -> None:
    offenders: dict[str, list[str]] = {}
    for name in A4_MODULES:
        bad = []
        for module in _imports(APP / "learn" / name):
            top = module.split(".", 1)[0]
            if module.startswith("app"):
                if not module.startswith(ALLOWED_APP):
                    bad.append(module)
            elif top not in sys.stdlib_module_names | THIRD_PARTY:
                bad.append(module)
        if bad:
            offenders[name] = bad
    assert offenders == {}


# The three `app.learn` modules that may call the model (plan section 3.1): `app.learn.*` and
# `app.llm.*`, the standard library and Pydantic; never storage, the pipeline or a source.
MODEL_MODULES = ("planner.py", "writer.py", "checker.py")
MODEL_ALLOWED_APP = ("app.learn", "app.llm")


def test_the_model_call_modules_import_no_storage() -> None:
    offenders: dict[str, list[str]] = {}
    for name in MODEL_MODULES:
        modules = _imports(APP / "learn" / name)
        assert any(m.startswith("app.llm") for m in modules), name  # the rule is not vacuous
        bad = []
        for module in modules:
            top = module.split(".", 1)[0]
            if module == "app" or module.startswith("app."):
                if not module.startswith(MODEL_ALLOWED_APP) or module.startswith("app.storage"):
                    bad.append(module)
            elif top not in sys.stdlib_module_names | {"pydantic"}:
                bad.append(module)
        if bad:
            offenders[name] = bad
    assert offenders == {}


def test_the_model_call_modules_state_their_import_rule() -> None:
    for name in MODEL_MODULES:
        doc = ast.get_docstring(ast.parse((APP / "learn" / name).read_text(encoding="utf-8")))
        assert doc and "Dependency rule:" in doc and "app.llm" in doc, name


def test_spans_imports_only_the_standard_library() -> None:
    modules = _imports(APP / "learn" / "spans.py")
    assert all(m.split(".", 1)[0] in sys.stdlib_module_names for m in modules)


def test_the_a4_modules_never_read_the_clock() -> None:
    offenders = {}
    for name in A4_MODULES:
        tree = ast.parse((APP / "learn" / name).read_text(encoding="utf-8"))
        calls = [
            node.func.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in CLOCK
        ]
        if calls:
            offenders[name] = calls
    assert offenders == {}


def test_every_a4_module_states_its_import_rule() -> None:
    for name in A4_MODULES:
        doc = ast.get_docstring(ast.parse((APP / "learn" / name).read_text(encoding="utf-8")))
        assert doc and "Dependency rule:" in doc, name


def test_the_closed_sets_equal_the_storage_enums() -> None:
    assert set(blocks.LABELS) == {e.value for e in ClaimLabel}
    assert set(get_args(blocks.Label)) == set(blocks.LABELS)
    assert set(blocks.SUPPORT_METHODS) == {e.value for e in SupportMethod}
    assert set(get_args(blocks.SupportMethodValue)) == set(blocks.SUPPORT_METHODS)
    assert set(blocks.VERDICTS) == {e.value for e in SupportVerdict}
    assert set(get_args(blocks.Verdict)) == set(blocks.VERDICTS)
    assert set(curriculum.CURRICULUM_KINDS) == {e.value for e in CurriculumKind}
    assert set(get_args(curriculum.CurriculumKindValue)) == set(curriculum.CURRICULUM_KINDS)
    assert set(get_args(blocks.Layer)) == set(blocks.LAYERS) == {"core", "deeper", "under_the_hood"}


def test_the_rule_ids_and_catalogue_are_the_contracts() -> None:
    assert set(get_args(blocks.Rule)) == {
        "span",
        "quote_length",
        "quote_boundary",
        "quote_cap",
        "unknown_paper",
        "unknown_passage",
        "number",
        "name",
        "comparative",
        "research_in_teaching",
        "copied_wording",
        "plain_text",
        "computed_value",
        "uncomputed_number",
        "checker_not_supported",
        "checker_contradicted",
        "checker_not_stated",
        "unknown_prerequisite",
        "not_allow_listed",
        "support_consulted",  # contract 12, C2
        "prerequisite_cycle",  # contract 12, C3
        "not_retrieved",  # contract 12, C4
    }
    assert set(get_args(blocks.Outcome)) == {
        "dropped",
        "moved",
        "relabelled",
        "replaced",
        "kept",  # contract 12, C2
    }
    assert set(get_args(compute.ComputeFunction)) == {
        "dot",
        "norm",
        "cosine",
        "bm25",
        "rrf",
        "recall_at_k",
        "precision_at_k",
        "reciprocal_rank",
        "ndcg_at_k",
        "chunk_spans",
        "softmax",
        "attention_weights",
    }
    assert set(get_args(blocks.WidgetId)) == {
        "cosine-playground",
        "bm25-explorer",
        "chunk-splitter",
        "rank-fusion",
        "hybrid-walkthrough",
        "rerank-demo",
        "metrics-calculator",
    }
    assert set(get_args(blocks.Kind)) == {
        "prose",
        "steps",
        "comparison",
        "diagram",
        "widget",
        "example",
        "computed",
        "research",
        "metadata",
        "check",
        "misconception",
        "code",
        "gap",
    }


def test_fixed_sentences_are_the_contracts() -> None:
    assert blocks.PART_GAP == "This part of the course has no lesson yet."
    assert blocks.POINT_GAP == (
        "No stored source supports this point, so the lesson does not state it."
    )
    assert blocks.UNWRITTEN == (
        "This lesson has not been written yet. It is written only in Generation Mode."
    )
