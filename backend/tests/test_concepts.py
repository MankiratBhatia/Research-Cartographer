"""Concept resolution through string rules and the alias table (plan section 11.2)."""

from __future__ import annotations

import hashlib
import random
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from pydantic import ValidationError

from app.config import REPO_ROOT, get_settings
from app.graph.concepts import (
    AcronymOutcome,
    AliasRecord,
    AliasTable,
    AliasTableError,
    ConceptRegistry,
    Resolution,
    SeedConcept,
    SeedError,
    Stage,
    is_initialism,
    load_alias_table,
    make_resolver,
    parse_alias_table,
)
from app.graph.normalise import normalise_label, split_parenthetical
from app.ml.embedder import Embedder
from app.storage.models import AliasSource, ConceptKind
from tests.test_embedder import FakeBackend

REAL_FILE = REPO_ROOT / "data" / "concept_aliases.yaml"
M, T, D = ConceptKind.METHOD, ConceptKind.TECHNIQUE, ConceptKind.DATASET


def table(concepts: dict[str, Any], **extra: Any) -> AliasTable:
    return parse_alias_table({"version": 1, "concepts": concepts, **extra})


class FakeEmbedder:
    """Deterministic stand-in for the model; records every batch it encodes.

    Texts in `fixed` get the given vector (padded to `dim`); any other text gets a
    hash-seeded Gaussian vector, so unrelated labels are nearly orthogonal. Output is
    deliberately not unit length: the registry must normalise.
    """

    def __init__(self, fixed: dict[str, list[float]] | None = None, dim: int = 64) -> None:
        self.dim = dim
        self.fixed = {
            t: np.pad(np.asarray(v, float), (0, dim - len(v))) for t, v in (fixed or {}).items()
        }
        self.calls: list[list[str]] = []

    def encode(self, texts: Sequence[str]) -> np.ndarray:
        self.calls.append(list(texts))
        rows = []
        for text in texts:
            if text in self.fixed:
                rows.append(self.fixed[text])
            else:
                seed = int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big")
                rows.append(np.random.default_rng(seed).standard_normal(self.dim))
        return np.asarray(rows, dtype=np.float32) * 2.5

    @property
    def encoded(self) -> list[str]:
        return [t for call in self.calls for t in call]


def registry(t: AliasTable, embedder: FakeEmbedder | None = None, **kw: Any) -> ConceptRegistry:
    return ConceptRegistry(t, embedder or FakeEmbedder(), **kw)


def seed(key: str, display: str, kind: ConceptKind = T, vector: Any = None) -> SeedConcept:
    return SeedConcept(key, display, kind, vector)


SMALL = {
    "large language model": ["LLM"],
    "dense passage retrieval": ["DPR"],
    "alternating direction method of multipliers": [],
}


# --- loader validation --------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (["not", "a", "mapping"], "must be a mapping"),
        ({"version": 1, "concepts": {}, "extra": 1}, "unknown top-level keys"),
        ({"version": 2, "concepts": {}}, "version must be 1"),
        ({"concepts": {}}, "version must be 1"),
        ({"version": 1, "concepts": ["x"]}, "'concepts' must be a mapping"),
        ({"version": 1}, "'concepts' must be a mapping"),
    ],
)
def test_loader_rejects_bad_structure(raw: object, message: str) -> None:
    with pytest.raises(AliasTableError, match=message):
        parse_alias_table(raw)


@pytest.mark.parametrize(
    ("concepts", "message"),
    [
        ({"---": []}, "canonical: '---' has an empty normalised form"),
        ({"x": ["!!"]}, "alias of 'x': '!!' has an empty normalised form"),
        ({True: []}, "canonical: True is not a string"),
        ({"x": [1.5]}, "alias of 'x': 1.5 is not a string"),
        ({"x": "LLM"}, "canonical 'x': aliases must be a list"),
        ({"Dense Retrieval": [], "dense-retrievals": []}, "same norm 'dense retrieval'"),
        ({"dense retrieval": ["Dense-Retrievals"]}, "redundant"),
        ({"a model": ["LLM"], "b model": ["llms"]}, "norm 'llm' already an alias"),
        ({"a model": ["LLM", "LLM"]}, "already an alias"),
        ({"a model": ["b model"], "b model": []}, "is canonical 'b model' \\(no chains\\)"),
        ({"b model": [], "a model": ["b model"]}, "no chains"),
        ({"a model (AM)": []}, "ends with a parenthetical short form"),
        ({"a model": ["a model (AM)"]}, "ends with a parenthetical short form"),
    ],
)
def test_loader_rejects_bad_entries(concepts: dict[Any, Any], message: str) -> None:
    with pytest.raises(AliasTableError, match=message):
        table(concepts)


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ({"never_merge": "BERT"}, "must be a list of label pairs"),
        ({"never_merge": [["BERT"]]}, "must be a pair"),
        ({"never_merge": [["BERT", "bert"]]}, "both labels have norm 'bert'"),
        ({"never_merge": [["LLM", "large language model"]]}, "already maps both"),
        ({"never_merge": [["a", "b"], ["b", "a"]]}, "duplicate pair"),
        ({"never_merge": [["a", "--"]]}, "empty normalised form"),
        ({"ambiguous_acronyms": "MAP"}, "must be a list"),
        ({"ambiguous_acronyms": ["MAP", "map"]}, "duplicate norm 'map'"),
        ({"ambiguous_acronyms": ["LLM"]}, "also mapped in 'concepts'"),
        ({"ambiguous_acronyms": ["DPR"]}, "also mapped in 'concepts'"),
    ],
)
def test_loader_rejects_bad_never_merge_and_ambiguous(extra: dict[str, Any], message: str) -> None:
    with pytest.raises(AliasTableError, match=message):
        table(SMALL, **extra)


def test_loader_rejects_duplicate_yaml_keys(tmp_path: Path) -> None:
    path = tmp_path / "aliases.yaml"
    path.write_text("version: 1\nconcepts:\n  x model: [XM]\n  x model: [XX]\n")
    with pytest.raises(AliasTableError, match="duplicate key 'x model' \\(line 4\\)"):
        load_alias_table(path)


def test_loader_rejects_invalid_yaml(tmp_path: Path) -> None:
    path = tmp_path / "aliases.yaml"
    path.write_text("version: 1\nconcepts: [unclosed\n")
    with pytest.raises(AliasTableError, match="not valid YAML"):
        load_alias_table(path)


def test_loader_normalises_and_resolves_never_merge_through_aliases() -> None:
    t = table(SMALL, never_merge=[["LLM", "DPR"]], ambiguous_acronyms=["MAP"])
    assert t.canonicals["large language model"] == "large language model"
    assert t.aliases == {"llm": "large language model", "dpr": "dense passage retrieval"}
    assert t.is_never_merge("dense passage retrieval", "large language model")
    assert t.is_never_merge("large language model", "dense passage retrieval")
    assert t.ambiguous == frozenset({"map"})
    assert table({"x model": None}).canonicals == {"x model": "x model"}


# --- the committed alias file -------------------------------------------------------


def test_settings_point_at_the_committed_file() -> None:
    assert get_settings().concept_aliases_path == REAL_FILE


def test_committed_alias_file_loads_and_is_consistent() -> None:
    t = load_alias_table()
    assert len(t.canonicals) >= 150
    for key, display in t.canonicals.items():
        assert normalise_label(display) == key
        assert normalise_label(key) == key
    for alias, key in t.aliases.items():
        assert normalise_label(alias) == alias and alias != key
        assert key in t.canonicals and alias not in t.canonicals
    for a, b in t.never_merge:
        assert a < b
    assert not t.ambiguous & (set(t.canonicals) | set(t.aliases))


def test_committed_alias_file_keeps_the_known_traps_apart() -> None:
    t = load_alias_table()
    pairs = [
        ("bert", "bertscore"),
        ("precision", "recall"),
        ("gpt 3", "gpt 4"),
        ("c rasp", "c* rasp"),
    ]
    for a, b in pairs:
        assert t.is_never_merge(a, b)
    assert t.resolve("dpr") == "dense passage retrieval"
    assert t.resolve("llm") == "large language model"
    assert t.resolve(normalise_label("KV cache")) == "key value cache"
    assert t.resolve(normalise_label("k-means")) == "k means clustering"
    assert t.resolve(normalise_label("kmeans")) == "k means clustering"
    assert t.resolve("map") is None and "map" in t.ambiguous


# --- stage order: exact, then alias, then new ---------------------------------------


def test_exact_alias_new_and_dropped() -> None:
    reg = registry(table(SMALL))
    result = reg.resolve_all(
        [
            ("Large Language Models", M),
            ("LLMs", T),
            ("sparse retrieval", T),
            ("Sparse-Retrievals", D),
            ("---", T),
            ("", T),
        ]
    )
    r = result.resolutions
    assert [x.stage for x in r] == [
        Stage.EXACT,
        Stage.ALIAS,
        Stage.NEW,
        Stage.EXACT,
        Stage.DROPPED,
        Stage.DROPPED,
    ]
    assert [x.key for x in r] == [
        "large language model",
        "large language model",
        "sparse retrieval",
        "sparse retrieval",
        None,
        None,
    ]
    assert r[1].display == "large language model"
    assert r[3].display == "sparse retrieval"  # first-seen raw label
    assert r[3].kind is D
    assert result.dropped == 2
    assert result.stage_counts[Stage.NEW] == 1


def test_file_concepts_are_materialised_with_their_seed_aliases() -> None:
    reg = registry(table(SMALL))
    reg.resolve_all([("LLM", M), ("brand new idea", T)])
    assert [(c.key, c.display) for c in reg.new_concepts] == [
        ("large language model", "large language model"),
        ("brand new idea", "brand new idea"),
    ]
    assert reg.new_aliases == (AliasRecord("llm", "large language model", AliasSource.SEED),)
    reg.resolve_all([("LLM", M)])  # nothing added twice
    assert len(reg.new_concepts) == 2 and len(reg.new_aliases) == 1


def test_same_string_under_two_kinds_is_one_concept() -> None:
    reg = registry(table({}))
    r = reg.resolve_all([("Retentive Network", M), ("retentive networks", T)]).resolutions
    assert r[0].key == r[1].key == "retentive network"
    assert (r[0].kind, r[1].kind) == (M, T)
    assert len(reg.new_concepts) == 1


def test_display_uses_file_spelling_then_first_seen_label() -> None:
    reg = registry(table({"BERTScore": ["BERT-Score"]}))
    r = reg.resolve_all(
        [("bertscore", T), ("Dense-Retrieval  (DR)", T), ("dense retrievals", T)]
    ).resolutions
    assert r[0].display == "BERTScore"
    assert r[1].display == r[2].display == "Dense-Retrieval"


# --- seeding ------------------------------------------------------------------------


def test_seeded_concepts_and_learned_aliases_resolve() -> None:
    reg = registry(
        table(SMALL),
        concepts=[seed("sparse retrieval", "Sparse Retrieval")],
        aliases=[AliasRecord("splade", "sparse retrieval", AliasSource.CLUSTER)],
    )
    r = reg.resolve_all([("sparse retrieval", T), ("SPLADE", T)]).resolutions
    assert [(x.key, x.stage, x.display) for x in r] == [
        ("sparse retrieval", Stage.EXACT, "Sparse Retrieval"),
        ("sparse retrieval", Stage.ALIAS, "Sparse Retrieval"),
    ]
    assert reg.new_concepts == () and reg.new_aliases == ()
    assert reg.seed_conflicts == ()


def test_seeded_file_concept_only_adds_missing_seed_aliases() -> None:
    reg = registry(
        table({"large language model": ["LLM", "large LM"]}),
        concepts=[seed("large language model", "Large Language Model")],
        aliases=[AliasRecord("llm", "large language model", AliasSource.SEED)],
    )
    r = reg.resolve_all([("LLM", M)]).resolutions
    assert r[0].display == "large language model"  # the file's spelling wins
    assert reg.new_concepts == ()
    assert reg.new_aliases == (AliasRecord("large lm", "large language model", AliasSource.SEED),)


def test_alias_file_wins_over_conflicting_seeded_rows() -> None:
    reg = registry(
        table(SMALL),
        concepts=[seed("dpr", "DPR"), seed("dual path retrieval", "x")],
        aliases=[
            AliasRecord("llm", "dual path retrieval", AliasSource.CLUSTER),
            AliasRecord("old seed", "dual path retrieval", AliasSource.SEED),
        ],
    )
    r = reg.resolve_all([("DPR", M), ("LLM", M), ("old seed", M)]).resolutions
    assert r[0].key == "dense passage retrieval" and r[0].stage is Stage.ALIAS
    assert r[1].key == "large language model" and r[1].stage is Stage.ALIAS
    assert r[2].key == "old seed" and r[2].stage is Stage.NEW
    assert {c.norm for c in reg.seed_conflicts} == {"dpr", "llm", "old seed"}


@pytest.mark.parametrize(
    ("concepts", "aliases", "message"),
    [
        ([seed("Dense Retrieval", "x")], [], "not a normalised label"),
        ([seed("", "x")], [], "not a normalised label"),
        ([seed("a", "x"), seed("a", "y")], [], "seeded twice"),
        ([], [AliasRecord("b", "a", AliasSource.CLUSTER)], "unknown concept"),
        (
            [seed("a", "x"), seed("b", "y")],
            [AliasRecord("b", "a", AliasSource.CLUSTER)],
            "also a concept key",
        ),
        (
            [seed("a", "x")],
            [AliasRecord("b", "a", AliasSource.CLUSTER), AliasRecord("b", "a", AliasSource.SEED)],
            "seeded twice",
        ),
        ([seed("a", "x")], [AliasRecord("B!", "a", AliasSource.MANUAL)], "normalised"),
    ],
)
def test_inconsistent_seeds_fail_loudly(
    concepts: list[SeedConcept], aliases: list[AliasRecord], message: str
) -> None:
    with pytest.raises(SeedError, match=message):
        registry(table({}), concepts=concepts, aliases=aliases)


# --- trailing parenthetical acronyms ------------------------------------------------


@pytest.mark.parametrize(
    ("short", "base"),
    [
        ("ADMM", "alternating direction method of multipliers"),
        ("FGIN", "Fusion-Guided Inception Network"),
        ("sDNC", "stateless Differentiable Neural Computer"),
        ("MAP", "maximum a posteriori"),
        ("GPT", "generative pre-trained transformer"),
        ("LLMs", "large language models"),
        ("PDIN", "PAN detail inject network"),
        ("IF", "Interconnected Fusion"),
        ("RAG", "retrieval-augmented generation"),
    ],
)
def test_initialisms(short: str, base: str) -> None:
    assert is_initialism(short, base)


@pytest.mark.parametrize(
    ("short", "base"),
    [
        ("ours", "dense retrieval"),
        ("INF", "Implicit Neural Feature Fusion Function"),
        ("GPT-4", "generative pre-trained transformer"),
        ("DR", "dense passage retrieval"),
        ("DPRX", "dense passage retrieval"),
        ("AB", "---"),
        ("AB", "of the"),
    ],
)
def test_not_initialisms(short: str, base: str) -> None:
    assert not is_initialism(short, base)


def test_initialism_check_is_fast_on_pathological_input() -> None:
    assert not is_initialism("AAAAAAAAAB", " ".join(["a"] * 60))


def test_trailing_acronym_is_learned_as_a_cluster_alias() -> None:
    reg = registry(table({}))
    result = reg.resolve_all(
        [
            ("ADMM", T),  # before its definition: still resolved through it
            ("alternating direction method of multipliers (ADMM)", T),
            ("Fusion-Guided Inception Network (FGIN)", M),
        ]
    )
    r = result.resolutions
    assert r[0].key == r[1].key == "alternating direction method of multiplier"
    # "ADMM" comes first, so it decides its long form's concept (here: new) on the long
    # form's text; the long form itself then matches that concept exactly.
    assert r[0].stage is Stage.NEW
    assert r[1].stage is Stage.EXACT
    assert r[0].display == "alternating direction method of multipliers"
    assert result.acronym_counts == {AcronymOutcome.LEARNED: 2}
    assert reg.new_aliases == (
        AliasRecord("admm", "alternating direction method of multiplier", AliasSource.CLUSTER),
        AliasRecord("fgin", "fusion guided inception network", AliasSource.CLUSTER),
    )
    assert {c.key for c in reg.new_concepts} == {
        "alternating direction method of multiplier",
        "fusion guided inception network",
    }
    assert "admm" not in {c.key for c in reg.new_concepts}


def test_acronym_pointing_at_a_file_concept_materialises_it() -> None:
    reg = registry(table({"large language model": []}))
    r = reg.resolve_all([("LLMs", T), ("large language models (LLMs)", T)]).resolutions
    assert r[0].key == "large language model" and r[0].stage is Stage.ALIAS
    assert reg.new_aliases == (AliasRecord("llm", "large language model", AliasSource.CLUSTER),)
    assert [(c.key, c.display) for c in reg.new_concepts] == [
        ("large language model", "large language model")
    ]


@pytest.mark.parametrize(
    ("label", "outcome"),
    [
        ("dense retrieval (ours)", AcronymOutcome.NOT_INITIALISM),
        ("maximum a posteriori (MAP)", AcronymOutcome.BLOCKED),  # ambiguous in the file
        ("Interconnected Fusion (IF)", AcronymOutcome.BLOCKED),  # an English word
        ("dense passage retriever (DPR)", AcronymOutcome.CONFLICT),  # file alias elsewhere
        ("dense passage retrieval (DPR)", AcronymOutcome.KNOWN),  # file alias, same concept
        ("Sparse Passage Retrieval (SPR)", AcronymOutcome.CONFLICT),  # existing concept
    ],
)
def test_trailing_acronym_rejections(label: str, outcome: AcronymOutcome) -> None:
    reg = registry(
        table(SMALL, ambiguous_acronyms=["MAP"]),
        concepts=[seed("spr", "SPR")],
    )
    result = reg.resolve_all([(label, T)])
    assert result.acronym_counts == {outcome: 1}
    assert all(a.source is AliasSource.SEED for a in reg.new_aliases)
    base, _short = split_parenthetical(label)
    assert result.resolutions[0].norm == normalise_label(base)


def test_alias_file_entry_wins_over_a_learned_alias() -> None:
    # "dpr" learned in an earlier run (seeded as cluster) and in the file: the file wins.
    reg = registry(
        table(SMALL),
        concepts=[seed("dual path retrieval", "dual path retrieval")],
        aliases=[AliasRecord("dpr", "dual path retrieval", AliasSource.CLUSTER)],
    )
    result = reg.resolve_all([("dual path retrieval (DPR)", T), ("DPR", T)])
    assert result.acronym_counts == {AcronymOutcome.CONFLICT: 1}
    assert result.resolutions[1].key == "dense passage retrieval"


def test_second_definition_of_the_same_acronym_is_a_conflict() -> None:
    reg = registry(table({}))
    result = reg.resolve_all(
        [("graph attention network (GAN)", M), ("generative adversarial network (GAN)", M)]
    )
    assert result.acronym_counts == {AcronymOutcome.LEARNED: 1, AcronymOutcome.CONFLICT: 1}
    assert reg.new_aliases == (AliasRecord("gan", "graph attention network", AliasSource.CLUSTER),)


@pytest.mark.parametrize("seed", range(5))
def test_learned_aliases_never_form_chains(seed: int) -> None:
    reg = registry(table(SMALL))
    reg.resolve_all(_items(random.Random(seed), 80))
    alias_norms = {a.alias_norm for a in reg.new_aliases}
    assert not alias_norms & {a.key for a in reg.new_aliases}
    assert not alias_norms & {c.key for c in reg.new_concepts}


def test_every_new_alias_points_to_an_existing_or_new_concept() -> None:
    reg = registry(table(SMALL))
    reg.resolve_all(
        [
            ("Fusion-Guided Inception Network (FGIN)", M),
            ("LLM", M),
            ("alternating direction method of multipliers (ADMM)", T),
        ]
    )
    keys = {c.key for c in reg.new_concepts}
    assert all(a.key in keys for a in reg.new_aliases)


# --- determinism --------------------------------------------------------------------

_LABELS = [
    "LLM",
    "large language models",
    "Dense Retrieval",
    "dense-retrievals",
    "alternating direction method of multipliers (ADMM)",
    "ADMM",
    "Fusion-Guided Inception Network (FGIN)",
    "FGIN",
    "---",
    "C*-RASP",
    "C-RASP",
    "DPR",
    "sparse retrieval (ours)",
    "Transformers",
]


def _items(rng: random.Random, n: int) -> list[tuple[str, ConceptKind]]:
    kinds = list(ConceptKind)
    return [(rng.choice(_LABELS), rng.choice(kinds)) for _ in range(n)]


@pytest.mark.parametrize("seed", range(5))
def test_same_items_same_order_give_identical_results(seed: int) -> None:
    items = _items(random.Random(seed), 60)
    a, b = registry(table(SMALL)), registry(table(SMALL))
    ra, rb = a.resolve_all(items), b.resolve_all(items)
    assert ra == rb
    assert a.new_concepts == b.new_concepts and a.new_aliases == b.new_aliases


@pytest.mark.parametrize("seed", range(5))
def test_exact_and_alias_keys_do_not_depend_on_item_order(seed: int) -> None:
    # The fake gives unrelated labels near-orthogonal vectors, so no embedding merge
    # happens here: only exact and alias decisions, which are order-independent.
    rng = random.Random(100 + seed)
    items = _items(rng, 60)
    shuffled = items[:]
    rng.shuffle(shuffled)
    a, b = registry(table(SMALL)), registry(table(SMALL))
    keys_a = {(r.label, r.key) for r in a.resolve_all(items).resolutions}
    keys_b = {(r.label, r.key) for r in b.resolve_all(shuffled).resolutions}
    assert keys_a == keys_b
    assert {c.key for c in a.new_concepts} == {c.key for c in b.new_concepts}
    assert set(a.new_aliases) == set(b.new_aliases)


# --- embedding merge (plan section 11.2, step 3) ------------------------------------


def at(degrees: float) -> list[float]:
    """A unit vector in the first two dimensions, `degrees` from the first axis."""
    rad = np.radians(degrees)
    return [float(np.cos(rad)), float(np.sin(rad))]


def resolve(
    reg: ConceptRegistry, items: list[tuple[str, ConceptKind]], threshold: float = 0.86
) -> list[Resolution]:
    return list(reg.resolve_all(items, threshold=threshold).resolutions)


def test_merge_registers_a_cluster_alias_and_reports_similarity() -> None:
    emb = FakeEmbedder({"Dense Retrieval": at(0), "dense retriever models": at(20)})
    reg = registry(table({}), emb)
    r = resolve(reg, [("Dense Retrieval", T), ("dense retriever models", T), ("x y z", T)])
    assert [x.stage for x in r] == [Stage.NEW, Stage.EMBEDDING, Stage.NEW]
    assert r[1].key == "dense retrieval" and r[1].display == "Dense Retrieval"
    assert r[1].similarity == pytest.approx(np.cos(np.radians(20)), abs=1e-6)
    assert r[0].similarity is None and r[2].similarity is None
    assert reg.new_aliases == (
        AliasRecord("dense retriever model", "dense retrieval", AliasSource.CLUSTER),
    )
    again = resolve(reg, [("dense retriever model", T)])
    assert again[0].stage is Stage.ALIAS and again[0].similarity is None


def test_threshold_boundary_is_inclusive() -> None:
    fixed = {"dense retrieval": at(0), "dense retriever model": at(20)}
    items = [("dense retrieval", T), ("dense retriever model", T)]
    probe = resolve(registry(table({}), FakeEmbedder(fixed)), items, threshold=0.5)
    sim = probe[1].similarity
    assert sim is not None
    at_limit = resolve(registry(table({}), FakeEmbedder(fixed)), items, threshold=sim)
    above = float(np.nextafter(sim, 2.0))
    just_over = resolve(registry(table({}), FakeEmbedder(fixed)), items, threshold=above)
    assert at_limit[1].stage is Stage.EMBEDDING and at_limit[1].key == "dense retrieval"
    assert just_over[1].stage is Stage.NEW and just_over[1].key == "dense retriever model"


def test_alias_table_wins_over_a_closer_embedding() -> None:
    emb = FakeEmbedder({"foundation model": at(0), "LLM": at(0)})
    reg = registry(table({"large language model": ["LLM"]}), emb)
    r = resolve(reg, [("foundation model", T), ("LLM", T)])
    assert r[1].stage is Stage.ALIAS and r[1].key == "large language model"
    assert "LLM" not in emb.encoded  # an alias hit is never embedded


def test_never_merges_across_kind() -> None:
    fixed = {"BERT": at(0), "BERTScore": at(8)}  # cosine 0.99
    cross = resolve(registry(table({}), FakeEmbedder(fixed)), [("BERT", M), ("BERTScore", D)])
    assert [x.stage for x in cross] == [Stage.NEW, Stage.NEW]
    assert cross[1].key == "bertscore"
    same = resolve(registry(table({}), FakeEmbedder(fixed)), [("BERT", M), ("BERTScore", M)])
    assert same[1].stage is Stage.EMBEDDING and same[1].key == "bert"


def test_never_merge_blocks_and_the_second_nearest_is_not_tried() -> None:
    fixed = {"BERT": at(0), "RoBERTa": at(-25), "BERTScore": at(8)}
    t = table({}, never_merge=[["BERT", "BERTScore"]])
    reg = registry(t, FakeEmbedder(fixed))
    items = [("BERT", M), ("RoBERTa", D), ("RoBERTa", M), ("RoBERTa", M), ("BERTScore", M)]
    r = resolve(reg, items, threshold=0.5)
    assert r[1].stage is Stage.NEW  # no dataset-kind concept exists yet
    assert reg.kind("roberta") is M  # plurality: two method mentions against one dataset
    # BERTScore: nearest is BERT (cos 0.990, blocked by never_merge); RoBERTa (cos 0.839,
    # above 0.5) would be next, but is not tried: a new concept is made instead.
    assert r[4].stage is Stage.NEW and r[4].key == "bertscore"
    unblocked = resolve(registry(table({}), FakeEmbedder(fixed)), items, threshold=0.5)
    assert unblocked[4].stage is Stage.EMBEDDING and unblocked[4].key == "bert"


def test_no_chaining_through_a_merged_label() -> None:
    fixed = {"alpha": at(0), "beta": at(25), "gamma": at(50)}  # A~B .906, B~C .906, A~C .643
    reg = registry(table({}), FakeEmbedder(fixed))
    r = resolve(reg, [("alpha", T), ("beta", T), ("gamma", T)])
    assert [x.stage for x in r] == [Stage.NEW, Stage.EMBEDDING, Stage.NEW]
    assert r[2].key == "gamma"
    assert [c.key for c in reg.new_concepts] == ["alpha", "gamma"]


def test_concept_vector_is_its_display_label_and_never_drifts() -> None:
    fixed = {"Alpha": at(0), "alpha prime": at(30), "alpha double": at(31)}
    reg = registry(table({}), FakeEmbedder(fixed))
    r = resolve(reg, [("Alpha", T), ("alpha prime", T), ("alpha double", T)], threshold=0.8)
    assert r[1].stage is Stage.EMBEDDING and r[2].stage is Stage.EMBEDDING
    assert r[2].similarity == pytest.approx(np.cos(np.radians(31)), abs=1e-6)  # vs Alpha
    vector = reg.new_concepts[0].vector
    assert vector.dtype == np.float32
    assert np.allclose(vector[:2], at(0), atol=1e-6)


def test_file_concept_vector_is_the_file_spelling() -> None:
    emb = FakeEmbedder({"Large Language Model": at(0), "big language models": at(10)})
    reg = registry(table({"Large Language Model": ["LLM"]}), emb)
    r = resolve(reg, [("LLM", T), ("big language models", T)])
    assert r[1].stage is Stage.EMBEDDING and r[1].key == "large language model"
    assert "Large Language Model" in emb.encoded


def test_ties_go_to_the_earliest_created_concept() -> None:
    fixed = {"first": at(10), "second": at(-10), "middle": at(0)}
    reg = registry(table({}), FakeEmbedder(fixed))
    r = resolve(reg, [("first", T), ("second", T), ("middle", T)], threshold=0.95)
    assert r[1].stage is Stage.NEW  # first ~ second: cos 20 = 0.940 < 0.95
    assert r[2].stage is Stage.EMBEDDING and r[2].key == "first"  # cos 10 to both


def test_plurality_kind_and_its_tie_break() -> None:
    reg = registry(table({}))
    resolve(reg, [("alpha", T), ("alpha", M), ("beta", D), ("beta", M), ("beta", D)])
    assert reg.kind("alpha") is M  # 1-1 tie: method is declared before technique
    assert reg.kind("beta") is D
    assert reg.mention_counts["beta"] == {D: 2, M: 1}
    record = {c.key: c for c in reg.new_concepts}["beta"]
    assert record.kind is D and record.kind_counts == {D: 2, M: 1}


def test_seeded_stored_kind_is_used_until_mentioned() -> None:
    fixed = {"alpha": at(0), "alpha two": at(10)}
    vectors = FakeEmbedder(fixed)
    reg = registry(table({}), vectors, concepts=[seed("alpha", "alpha", D)])
    r = resolve(reg, [("alpha two", M), ("alpha two b", D)])
    assert r[0].stage is Stage.NEW  # alpha's stored kind is dataset
    reg2 = registry(table({}), FakeEmbedder(fixed), concepts=[seed("alpha", "alpha", D)])
    assert resolve(reg2, [("alpha two", D)])[0].stage is Stage.EMBEDDING


# --- seeding with vectors -----------------------------------------------------------


def test_seeding_with_stored_vectors_does_not_re_encode() -> None:
    emb = FakeEmbedder({"Beta": at(90)})
    stored = np.asarray(at(0) + [0.0] * 62, dtype=np.float32) * 3  # not unit: normalised
    reg = registry(
        table({}),
        emb,
        concepts=[seed("alpha", "Alpha", T, stored), seed("beta", "Beta", T)],
    )
    assert emb.calls == [["Beta"]]  # only the concept without a vector, in one call
    assert set(reg.computed_vectors) == {"beta"}
    r = resolve(reg, [("alpha", T), ("alpha 2", T)])
    assert r[0].stage is Stage.EXACT
    assert "Alpha" not in emb.encoded and "alpha" not in emb.encoded


def test_seeded_file_concept_without_vector_uses_the_file_spelling() -> None:
    emb = FakeEmbedder()
    registry(
        table({"Large Language Model": []}), emb, concepts=[seed("large language model", "llm")]
    )
    assert emb.calls == [["Large Language Model"]]


def test_seeded_vector_dimension_must_match() -> None:
    with pytest.raises(ValueError, match="dimension"):
        registry(
            table({}),
            FakeEmbedder(),
            concepts=[seed("a", "a", T, np.ones(3, np.float32)), seed("b", "b")],
        )


def test_computed_vectors_cover_new_and_unvectored_seeded_concepts() -> None:
    reg = registry(table({"Large Language Model": []}), concepts=[seed("old", "old")])
    resolve(reg, [("large language model", T), ("brand new", T)])
    assert set(reg.computed_vectors) == {"old", "large language model", "brand new"}
    for vector in reg.computed_vectors.values():
        assert vector.dtype == np.float32
        assert np.linalg.norm(vector) == pytest.approx(1.0, abs=1e-6)


# --- batching, threshold, determinism -----------------------------------------------


def test_unresolved_texts_are_embedded_in_one_call_and_batching_does_not_matter() -> None:
    fixed = {"alpha": at(0), "alpha b": at(15), "alpha c": at(28), "beta": at(90)}
    items = [("alpha", T), ("alpha b", T), ("LLM", T), ("beta", T), ("alpha c", T), ("alpha", T)]
    emb = FakeEmbedder(fixed)
    whole = resolve(registry(table(SMALL), emb), items)
    # one call: every unresolved text plus the alias-file concept's spelling
    assert emb.calls == [["alpha", "alpha b", "large language model", "beta", "alpha c"]]
    one_by_one = registry(table(SMALL), FakeEmbedder(fixed))
    singles = [resolve(one_by_one, [item])[0] for item in items]
    assert singles == whole


def test_explicit_threshold_overrides_the_settings_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixed = {"alpha": at(0), "alpha b": at(25)}  # cosine 0.906
    items = [("alpha", T), ("alpha b", T)]
    # The default is the value chosen by the Phase 5 evaluation (protocol section 4.7).
    assert get_settings().concept_merge_threshold == 0.98
    default = registry(table({}), FakeEmbedder(fixed)).resolve_all(items).resolutions
    assert default[1].stage is Stage.NEW
    monkeypatch.setenv("CONCEPT_MERGE_THRESHOLD", "0.85")
    get_settings.cache_clear()
    from_env = registry(table({}), FakeEmbedder(fixed)).resolve_all(items).resolutions
    assert from_env[1].stage is Stage.EMBEDDING
    explicit = resolve(registry(table({}), FakeEmbedder(fixed)), items, threshold=0.95)
    assert explicit[1].stage is Stage.NEW


@pytest.mark.parametrize("bad", [0.0, -0.1, 1.01])
def test_threshold_must_be_in_unit_interval(bad: float, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="threshold"):
        registry(table({})).resolve_all([("a", T)], threshold=bad)
    monkeypatch.setenv("CONCEPT_MERGE_THRESHOLD", str(bad))
    get_settings.cache_clear()
    with pytest.raises(ValidationError):
        get_settings()


def test_merge_decisions_depend_on_item_order_as_documented() -> None:
    fixed = {"alpha": at(0), "alpha b": at(20)}
    ab = resolve(registry(table({}), FakeEmbedder(fixed)), [("alpha", T), ("alpha b", T)])
    ba = resolve(registry(table({}), FakeEmbedder(fixed)), [("alpha b", T), ("alpha", T)])
    assert {r.key for r in ab} == {"alpha"}
    assert {r.key for r in ba} == {"alpha b"}  # the first-seen label names the concept


def test_acronym_long_form_merged_by_embedding_repoints_the_acronym() -> None:
    fixed = {"ADMM optimisation": at(0), "alternating direction method of multipliers": at(10)}
    reg = registry(
        table({}), FakeEmbedder(fixed), concepts=[seed("admm optimisation", "ADMM optimisation")]
    )
    items = [("ADMM", T), ("alternating direction method of multipliers (ADMM)", T)]
    r = resolve(reg, items)
    assert [x.key for x in r] == ["admm optimisation", "admm optimisation"]
    assert r[0].stage is Stage.EMBEDDING and r[1].stage is Stage.ALIAS
    assert set(reg.new_aliases) == {
        AliasRecord("admm", "admm optimisation", AliasSource.CLUSTER),
        AliasRecord(
            "alternating direction method of multiplier", "admm optimisation", AliasSource.CLUSTER
        ),
    }
    assert reg.new_concepts == ()


# --- the evaluation's scoring contract ----------------------------------------------


def test_make_resolver_is_pure_and_matches_the_contract() -> None:
    fixed = {"Dense Retrieval": at(0), "dense retriever model": at(20)}
    resolver = make_resolver(table(SMALL), FakeEmbedder(fixed))
    items = [
        ("Dense Retrieval", "technique"),
        ("dense retriever model", "technique"),
        ("LLM", "method"),
        ("--", "task"),
    ]
    first = resolver(items, threshold=0.86)
    second = resolver(items, threshold=0.86)
    assert first == second  # every call starts from an empty concept set
    assert [r.stage for r in first] == ["new", "embedding", "alias", "dropped"]
    assert [r.key for r in first] == [
        "dense retrieval",
        "dense retrieval",
        "large language model",
        None,
    ]
    assert [r.similarity is not None for r in first] == [False, True, False, False]
    assert resolver(items, threshold=0.99)[1].stage == "new"
    with pytest.raises(ValueError):
        resolver([("x", "metric")], threshold=0.86)


def test_the_real_embedder_class_satisfies_the_protocol() -> None:
    embedder = Embedder("fake-model", backend=FakeBackend())
    reg = ConceptRegistry(table({}), embedder)
    r = reg.resolve_all([("alpha", T), ("beta", T)], threshold=0.86).resolutions
    assert [x.stage for x in r] == [Stage.NEW, Stage.NEW]
    assert reg.new_concepts[0].vector.shape == (embedder.dim,)


# --- stored kind governs the merge filter for seeded concepts -----------------------


def test_seeded_kind_is_kept_for_merging_despite_this_batchs_mentions() -> None:
    fixed = {"alpha two": at(10), "alpha three": at(12)}
    stored = np.asarray(at(0) + [0.0] * 62, dtype=np.float32)
    reg = registry(table({}), FakeEmbedder(fixed), concepts=[seed("alpha", "alpha", T, stored)])
    r = resolve(reg, [("alpha", M), ("alpha two", M), ("alpha three", T)])
    assert r[0].stage is Stage.EXACT
    assert reg.kind("alpha") is M  # reporting: the plurality of this batch's mentions
    assert r[1].stage is Stage.NEW  # a METHOD item never merges into a stored TECHNIQUE
    assert r[2].stage is Stage.EMBEDDING and r[2].key == "alpha"
    assert reg.mention_counts["alpha"] == {M: 1, T: 1}


_PIN_FIXED = {
    "BERT": at(0),
    "BERT large": at(20),
    "BERTScore": at(8),
    "alpha": at(0),
    "alpha b": at(25),
    "alpha c": at(50),
    "Dense Retrieval": at(90),
    "dense retrievers": at(100),
}
_PIN_ITEMS = [
    ("BERT", "method"),
    ("BERT large", "technique"),
    ("BERT large", "method"),
    ("BERTScore", "method"),
    ("alpha", "task"),
    ("alpha b", "task"),
    ("alpha c", "task"),
    ("alpha b", "dataset"),
    ("Dense Retrieval", "technique"),
    ("dense retrievers", "technique"),
    ("dense retrievers", "method"),
    ("LLM", "method"),
    ("alternating direction method of multipliers (ADMM)", "technique"),
    ("ADMM", "technique"),
    ("--", "task"),
]
# Recorded from `make_resolver` before the stored-kind change; an unseeded registry
# must keep producing exactly this.
_PIN_EXPECTED = [
    ("bert", "new", None),
    ("bert large", "new", None),
    ("bert large", "exact", None),
    ("bertscore", "new", None),
    ("alpha", "new", None),
    ("alpha", "embedding", 0.906308),
    ("alpha c", "new", None),
    ("alpha", "alias", None),
    ("dense retrieval", "new", None),
    ("dense retrieval", "embedding", 0.984808),
    ("dense retrieval", "alias", None),
    ("large language model", "alias", None),
    ("alternating direction method of multiplier", "new", None),
    ("alternating direction method of multiplier", "alias", None),
    (None, "dropped", None),
]


def test_unseeded_resolver_decisions_are_pinned() -> None:
    t = table({"large language model": ["LLM"]}, never_merge=[["BERT", "BERTScore"]])
    got = make_resolver(t, FakeEmbedder(_PIN_FIXED))(_PIN_ITEMS, threshold=0.86)
    assert [
        (r.key, str(r.stage), None if r.similarity is None else round(r.similarity, 6)) for r in got
    ] == _PIN_EXPECTED
