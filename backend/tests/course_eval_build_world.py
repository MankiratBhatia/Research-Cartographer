"""The evaluator's own fixtures for real builds through CC1 (contract C17 (a) to (e), protocol
D-10): a seeded database world and lesson, outline and library files at the declared places.
Written from the contract text; shares nothing with the application's course tests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eval.course_encoder import ConceptEntry, FileEncoder, PaperSpec, SeededWorld, seed_world
from sqlalchemy.orm import Session

SLUG = "retrieval-qa"
NOW = datetime(2026, 12, 10, tzinfo=UTC)
P_A, P_B, P_REF = "2001.00001", "2002.00002", "2003.00003"
A_PASSAGES = (
    "Dense retrievers map questions to vectors. "
    "The retriever reached 41.5 exact match on the open benchmark. "
    "Results improve when more passages are read.",
    "A second paragraph follows here. It has two sentences.",
)
B_ABSTRACT = "We study ranking. Hybrid ranking beats keyword search on most queries."
REF_PASSAGES = ("A retriever returns the passages most similar to a question.",)
PAPERS = (
    PaperSpec(
        P_A,
        "Dense Retrieval for Open Questions",
        "We map questions to vectors.",
        ("Ada Lovelace",),
        passages=A_PASSAGES,
    ),
    PaperSpec(P_B, "Hybrid Ranking at Scale", B_ABSTRACT, ("Grace Hopper",)),
    PaperSpec(
        P_REF,
        "A Survey of Retrieval",
        "A survey.",
        ("Alan Turing",),
        passages=REF_PASSAGES,
        in_map=False,
    ),
)
LIBRARY = (
    ConceptEntry("retrieval", "Retrieval", "foundation", 1),
    ConceptEntry("ranking", "Ranking", "technique", 2, prerequisites=("retrieval",)),
)
QUOTE = "The retriever reached 41.5 exact match on the open benchmark."
P_PLANTED = "2004.00004"
# Stored passages the planted cases CP26 (a quote from the wrong passage) and CP27 (a reversed
# claim) quote; only the planted world stores them.
PLANTED_PAPER = PaperSpec(
    P_PLANTED,
    "Planted Passages for the Evaluator",
    "Planted passages.",
    ("Edsger Dijkstra",),
    passages=(
        "This method reaches 99% accuracy.",
        "Our method outperformed the baseline on every task.",
    ),
)


@dataclass
class BuildWorld:
    data_dir: Path
    fixtures_dir: Path
    seeded: SeededWorld
    encoder: FileEncoder

    def passage(self, paper: str, index: int = 0) -> int:
        return self.seeded.passage_ids[paper][index]


def library_lesson() -> list[dict[str, Any]]:
    return [
        {
            "id": "l1",
            "layer": "core",
            "label": "teaching",
            "kind": "prose",
            "sentences": ["Retrieval picks the passages a reader needs."],
        }
    ]


def intro_blocks(world: BuildWorld) -> list[dict[str, Any]]:
    start = A_PASSAGES[0].index(QUOTE)
    return [
        {
            "id": "b1",
            "layer": "core",
            "label": "teaching",
            "kind": "prose",
            "sentences": [
                "A retriever finds passages that match a question.",
                "The generator writes an answer from those passages.",
            ],
        },
        {
            "id": "b2",
            "layer": "core",
            "label": "research",
            "kind": "research",
            "paper_id": P_A,
            "passage_id": world.passage(P_A),
            "char_start": start,
            "char_end": start + len(QUOTE),
            "quote": QUOTE,
            "sentences": ["The retriever reached 41.5 exact match."],
        },
        {
            "id": "b3",
            "layer": "deeper",
            "label": "computed",
            "kind": "computed",
            "rule": "bm25",
            "query": "dense retrieval",
            "sentences": ["These papers rank highest for the query."],
        },
        {
            "id": "b4",
            "layer": "under_the_hood",
            "label": "example",
            "kind": "example",
            "sentences": ["The cosine of the two vectors is 0.707."],
            "records": [
                {"function": "cosine", "inputs": {"a": [1, 0], "b": [1, 1]}, "precision": 3}
            ],
        },
        {
            "id": "b5",
            "layer": "core",
            "label": "teaching",
            "kind": "check",
            "question": "What does a retriever return?",
            "answer": "A short list of passages.",
            "check_kind": "recall",
        },
        {
            "id": "b6",
            "layer": "under_the_hood",
            "label": "teaching",
            "kind": "code",
            "lines": ["for q in questions:", "    hits = search(q)"],
        },
    ]


def base_files(data_dir: Path, fixtures_dir: Path) -> FileEncoder:
    """The concept library and the reference list, no topic file."""
    encoder = FileEncoder(data_dir, fixtures_dir)
    encoder.library(LIBRARY)
    encoder.references([P_REF])
    encoder.lesson_file(
        "library/retrieval", "Retrieval", library_lesson(), concept_ids=["retrieval"]
    )
    return encoder


def build_world(session: Session, root: Path, *, planted: bool = False) -> BuildWorld:
    data_dir = root / "data"
    data_dir.mkdir(parents=True)
    seeded = seed_world(session, SLUG, PAPERS + ((PLANTED_PAPER,) if planted else ()))
    encoder = base_files(data_dir, root / "fixtures")
    world = BuildWorld(data_dir, root / "fixtures", seeded, encoder)
    if planted:
        return world
    encoder.lesson_file(
        f"{SLUG}/intro",
        "How retrieval feeds an answer",
        intro_blocks(world),
        concept_ids=["retrieval"],
        prerequisites=["retrieval"],
    )
    encoder.outline(SLUG, {"p02": ["library/retrieval"], "p04": [f"{SLUG}/intro"]})
    return world
