"""R3.2 step B0: curated primers are validated strictly, and every committed primer loads."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest
import yaml

from app.config import REPO_ROOT, get_settings
from app.learn.primer import Primer, PrimerError, load_primer, parse_primer

PATH = Path("data/primers/toy.yaml")


def primer(**overrides: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "slug": "toy",
        "title": "A toy course",
        "version": 1,
        "reviewed": False,
        "ai_drafted": True,
        "lessons": [
            {"id": "intro", "title": "Intro", "short": "Start here"},
            {
                "id": "core",
                "title": "Core idea",
                "short": "The main part",
                "needs": ["intro"],
                "terms": ["Dense Retrieval", "BM25"],
                "roles": {"beginner": ["limitation"]},
                "background": {"beginner": [{"kind": "general", "text": "Plain words."}]},
                "check": {"question": "Which?", "options": ["a", "b"], "answer": 1, "why": "b."},
            },
        ],
    }
    raw.update(overrides)
    return raw


def parse(raw: dict[str, Any]) -> Primer:
    return parse_primer(raw, sha256="0" * 64, path=PATH)


def with_lesson(change: dict[str, Any], index: int = 1) -> dict[str, Any]:
    raw = primer()
    raw["lessons"] = copy.deepcopy(raw["lessons"])
    raw["lessons"][index].update(change)
    return raw


def bad_check(**fields: Any) -> dict[str, Any]:
    return with_lesson({"check": {"question": "q", "why": "w", **fields}})


def test_a_valid_primer_parses_and_terms_are_normalised() -> None:
    parsed = parse(primer())

    assert parsed.slug == "toy" and parsed.sha256 == "0" * 64
    assert parsed.model.lessons[1].terms == ["dense retrieval", "bm25"]


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (primer(slug="other"), "is not the file's name"),
        (primer(colour="blue"), "colour"),
        (primer(lessons=[]), "lessons"),
        (with_lesson({"id": "intro"}), "duplicate lesson ids"),
        (with_lesson({"needs": ["nowhere"]}), "unknown lessons"),
        (with_lesson({"needs": ["core"]}), "needs itself"),
        (with_lesson({"stages": ["teleport"]}), "unknown stages"),
        (with_lesson({"roles": {"expert": ["result"]}}), "unknown levels"),
        (with_lesson({"roles": {"beginner": ["gossip"]}}), "roles"),
        (with_lesson({"terms": ["bm25", "BM25"]}), "must not repeat"),
        (with_lesson({"terms": ["diffusion model", "diffusion models"]}), "plural forms"),
        (with_lesson({"terms": ["patch", "patches"]}), "plural forms"),
        (primer(related_topics=["Dense Retrieval"]), "must be slugs"),
        (primer(related_topics=["../secrets"]), "must be slugs"),
        (primer(related_topics=["dr", "dr"]), "must not repeat"),
        (primer(related_topics=["toy"]), "own topic"),
        (primer(ai_drafted=None), "ai_drafted"),
        (with_lesson({"id": "Core Idea"}), "lowercase letters"),
        (bad_check(options=["a", "b"], answer=2), "out of range"),
        (bad_check(options=["a", "a"], answer=0), "options must differ"),
        (with_lesson({"title": "<b>bold</b>"}), "plain text"),
        (with_lesson({"short": "see https://example.org"}), "plain text"),
        (with_lesson({"gap_note": "bell\x07"}), "plain text"),
        (
            with_lesson({"background": {"beginner": [{"kind": "general", "text": "x" * 1201}]}}),
            "longer than",
        ),
        (
            with_lesson({"background": {"beginner": [{"kind": "research", "text": "quoted"}]}}),
            "kind",
        ),
    ],
)
def test_malformed_primers_are_refused_naming_the_problem(
    raw: dict[str, Any], message: str
) -> None:
    with pytest.raises(PrimerError, match=message):
        parse(raw)


def test_a_prerequisite_loop_is_refused_and_named() -> None:
    raw = primer()
    raw["lessons"] = [
        {"id": "a", "title": "A", "short": "a", "needs": ["c"]},
        {"id": "b", "title": "B", "short": "b", "needs": ["a"]},
        {"id": "c", "title": "C", "short": "c", "needs": ["b"]},
    ]
    with pytest.raises(PrimerError, match=r"prerequisite loop: a -> c -> b -> a"):
        parse(raw)


def test_a_missing_or_broken_file_is_a_primer_error(tmp_path: Path) -> None:
    with pytest.raises(PrimerError, match="no primer for topic 'toy'"):
        load_primer(tmp_path, "toy")
    (tmp_path / "toy.yaml").write_text("slug: [unclosed", encoding="utf-8")
    with pytest.raises(PrimerError, match="not valid YAML"):
        load_primer(tmp_path, "toy")
    (tmp_path / "toy.yaml").write_text("- a list", encoding="utf-8")
    with pytest.raises(PrimerError, match="must be a mapping"):
        load_primer(tmp_path, "toy")


def test_the_file_hash_changes_with_its_bytes(tmp_path: Path) -> None:
    path = tmp_path / "toy.yaml"
    path.write_text(yaml.safe_dump(primer()), encoding="utf-8")
    first = load_primer(tmp_path, "toy").sha256
    path.write_text(yaml.safe_dump(primer(title="A changed course")), encoding="utf-8")
    assert load_primer(tmp_path, "toy").sha256 != first


def test_the_default_primers_dir_is_the_repo_data_folder() -> None:
    assert get_settings().primers_dir == REPO_ROOT / "data" / "primers"


COMMITTED = sorted((REPO_ROOT / "data" / "primers").glob("*.yaml"))


def test_the_committed_primers_exist() -> None:
    assert {p.stem for p in COMMITTED} >= {
        "rag",
        "transformers",
        "hyperspectral-image-fusion",
        "text-to-motion-diffusion-model",
    }


@pytest.mark.parametrize("path", COMMITTED, ids=[p.stem for p in COMMITTED])
def test_every_committed_primer_loads_and_is_unreviewed_until_approved(path: Path) -> None:
    loaded = load_primer(path.parent, path.stem)

    assert loaded.model.reviewed is False  # flip only with the owner's approval
    assert any(lesson.terms for lesson in loaded.model.lessons)
