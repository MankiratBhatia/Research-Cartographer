"""Phase 5 pair builder (protocol sections 3 to 6 and 8) on synthetic rows in the documented
SciCo and SciREX formats. Offline; no real data is read."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from eval.concept_pairs import (
    GENERIC_WORDS,
    Item,
    PairFormatError,
    Paper,
    acronym_units,
    cross_kind_traps,
    detokenise,
    format_report,
    frozen_pools,
    is_generic,
    is_variant,
    label_key,
    main,
    read_units,
    run_pools,
    scico_unit,
    scico_units,
    scirex_label,
    scirex_unit,
    units_sha256,
    write_units,
)

# ------------------------------------------------------------------------- labels


def test_label_key_is_nfkc_casefold_and_collapsed_whitespace_only():
    assert label_key("  Dense   Retrieval ") == "dense retrieval"
    assert label_key("ﬁne-tuning") == "fine-tuning"  # NFKC ligature
    assert label_key("dense retrievals") != label_key("dense retrieval")  # no stemming


def test_detokenise_applies_only_the_fixed_rules():
    assert detokenise(["CRF", "-", "based", "tagger", "(", "BiLSTM", ")"]) == (
        "CRF-based tagger (BiLSTM)"
    )
    assert detokenise(["model", "'s", "output", ",", "and", "x", "/", "y"]) == (
        "model's output, and x/y"
    )
    assert detokenise(["state", "of", "the", "art"]) == "state of the art"


@pytest.mark.parametrize(
    ("key", "generic"),
    [
        ("the proposed method", True),
        ("our approach", True),
        ("it", True),
        ("x", True),
        ("123", True),
        ("-", True),
        ("crf model", False),
        ("bert", False),
        ("the transformer", False),
    ],
)
def test_generic_mentions_are_recognised_by_the_fixed_list(key: str, generic: bool):
    assert is_generic(key) is generic


def test_the_generic_list_is_the_one_the_protocol_fixed():
    assert len(GENERIC_WORDS) == 48
    assert {"method", "framework", "paper", "novel"} <= GENERIC_WORDS


# ------------------------------------------------------------------------- SciCo


def topic(**overrides: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": 7,
        "tokens": [
            ["We", "use", "a", "CRF", "model", "and", "a", "CRF", "tagger", "."],
            ["The", "CRF", "model", "beats", "linear", "-", "chain", "CRF", "and", "it", "."],
            ["Named", "entity", "recognition", "and", "NER", "and", "parsing", "matter", "."],
        ],
        # [paragraph, start, end (exclusive here), cluster]
        "mentions": [
            [0, 3, 5, 1],  # CRF model
            [0, 7, 9, 1],  # CRF tagger
            [1, 1, 3, 1],  # CRF model (again)
            [1, 4, 8, 2],  # linear-chain CRF (child of 1)
            [1, 9, 10, 1],  # it (generic)
            [2, 0, 3, 3],  # Named entity recognition
            [2, 4, 5, 3],  # NER
            [2, 6, 7, 4],  # parsing
        ],
        "relations": [[1, 2]],
    }
    row.update(overrides)
    return row


def test_a_topic_becomes_items_in_first_mention_order_with_gold_pairs():
    unit = scico_unit(topic(), end_inclusive=False)
    assert [i.label for i in unit.items] == [
        "CRF model",
        "CRF tagger",
        "linear-chain CRF",
        "Named entity recognition",
        "NER",
        "parsing",
    ]
    assert all(i.kind == "method" for i in unit.items)  # no types in the data
    gold = {(unit.items[p.a].label, unit.items[p.b].label): p for p in unit.pairs}
    assert len(unit.pairs) == 15  # all pairs of 6 kept keys
    assert gold[("CRF model", "CRF tagger")].gold == "positive"
    assert gold[("Named entity recognition", "NER")].gold == "positive"
    assert gold[("CRF model", "linear-chain CRF")].gold == "negative"
    assert "hierarchical" in gold[("CRF model", "linear-chain CRF")].tags
    assert "hierarchical" not in gold[("CRF model", "parsing")].tags


def test_an_inclusive_end_reads_one_more_token():
    row = topic(mentions=[[0, 3, 4, 1], [0, 7, 8, 1]])
    assert [i.label for i in scico_unit(row, end_inclusive=True).items] == [
        "CRF model",
        "CRF tagger",
    ]
    assert [i.label for i in scico_unit(row, end_inclusive=False).items] == ["CRF"]


def test_hierarchy_uses_the_transitive_closure():
    row = topic(relations=[[3, 1], [1, 2]])  # 3 is the grandparent of 2
    unit = scico_unit(row, end_inclusive=False)
    gold = {(unit.items[p.a].label, unit.items[p.b].label): p for p in unit.pairs}
    assert "hierarchical" in gold[("linear-chain CRF", "Named entity recognition")].tags


def test_a_string_in_two_clusters_is_dropped_and_counted():
    row = topic()
    row["mentions"].append([2, 6, 7, 1])  # "parsing" also in cluster 1: context-dependent
    units, counts = scico_units([row], end_inclusive=False)
    assert "parsing" not in [i.label for i in units[0].items]
    assert counts.dropped_context_dependent == 1 and counts.dropped_generic == 1  # and "it"


def test_the_representative_is_the_most_frequent_form_and_variants_are_kept_aside():
    row = topic(
        tokens=[["CRF", "Model", "crf", "model", "crf", "model", "CRF", "tagger"]],
        mentions=[[0, 0, 2, 1], [0, 2, 4, 1], [0, 4, 6, 1], [0, 6, 8, 1]],
        relations=[],
    )
    unit = scico_unit(row, end_inclusive=False)
    assert [i.label for i in unit.items] == ["crf model", "CRF tagger"]
    assert [(a.label, b.label) for a, b in unit.variants] == [("CRF Model", "crf model")]
    assert len(unit.pairs) == 1  # case variants never form a scored pair


def test_kind_is_the_plurality_type_and_a_mixed_string_is_kept():
    row = topic(
        tokens=[["CRF", "x", "CRF", "y", "CRF", "NER"]],
        mentions=[[0, 0, 1, 1], [0, 2, 3, 1], [0, 4, 5, 1], [0, 5, 6, 2]],
        relations=[],
    )
    unit = scico_unit(row, end_inclusive=False, mention_types=["Task", "Method", "Method", "Task"])
    assert [(i.label, i.kind) for i in unit.items] == [("CRF", "method"), ("NER", "task")]
    assert unit.pairs[0].tags == ("cross_kind",)


def test_a_tie_between_types_goes_to_the_first_kind_alphabetically():
    row = topic(tokens=[["CRF", "CRF"]], mentions=[[0, 0, 1, 1], [0, 1, 2, 1]], relations=[])
    unit = scico_unit(row, end_inclusive=False, mention_types=["task", "method"])
    assert unit.items[0].kind == "method"


def test_hard_topics_are_tagged():
    assert scico_unit(topic(hard_20=True), end_inclusive=False).tags == ("hard_20",)


def test_the_builder_refuses_to_guess_the_span_convention():
    with pytest.raises(PairFormatError, match="not decided"):
        scico_units([topic()], end_inclusive=None)
    with pytest.raises(PairFormatError, match="missing 'relations'"):
        scico_unit({"id": 1, "tokens": [], "mentions": []}, end_inclusive=False)


def test_the_format_report_finds_zero_width_spans_and_samples_both_conventions():
    row = topic()
    report = format_report([row])
    assert report["topics"] == 1 and report["mentions"] == 8 and report["relations"] == 1
    assert report["mentions_with_start_equal_end"] == 0
    assert report["end_rule"].startswith("undecided")
    assert len(report["sample"]) == 8
    row["mentions"].append([0, 3, 3, 1])
    assert format_report([row])["end_rule"].startswith("inclusive")


def test_inspect_scico_prints_the_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    path = tmp_path / "train.jsonl"
    path.write_text(json.dumps(topic()) + "\n")
    assert main(["inspect-scico", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["mentions"] == 8


# ------------------------------------------------------------------------ SciREX


def scirex_doc(relations: list[dict[str, str]]) -> dict[str, Any]:
    return {"doc_id": "d1", "n_ary_relations": relations}


def test_scirex_negatives_are_same_type_distinct_salient_entities():
    doc = scirex_doc(
        [
            {"Method": "BiDAF", "Material": "SQuAD", "Task": "Question_Answering", "Metric": "F1"},
            {"Method": "LSTM", "Material": "ImageNet_64x64", "Task": "QA", "Metric": "EM"},
            {"Method": "BiDAF", "Material": "ImageNet_128x128", "Task": "QA", "Metric": "F1"},
        ]
    )
    unit = scirex_unit(doc)
    labels = {i.label: i.kind for i in unit.items}
    assert labels["Question Answering"] == "task" and labels["SQuAD"] == "dataset"
    assert "F1" not in labels  # Metric has no concept kind
    pairs = {frozenset((unit.items[p.a].label, unit.items[p.b].label)): p for p in unit.pairs}
    assert all(p.gold == "negative" for p in unit.pairs)
    assert frozenset(("BiDAF", "SQuAD")) not in pairs  # different types are not paired
    assert pairs[frozenset(("ImageNet 64x64", "ImageNet 128x128"))].tags == ()  # see section 17
    assert pairs[frozenset(("BiDAF", "LSTM"))].tags == ()


def test_scirex_drops_multi_typed_entities_and_trivial_pairs():
    doc = scirex_doc(
        [
            {"Method": "Attention", "Task": "Attention"},
            {"Method": "ELMo", "Task": "NLI"},
            {"Method": "elmo", "Task": "NLI"},
        ]
    )
    unit = scirex_unit(doc)
    assert "Attention" not in [i.label for i in unit.items]
    assert [p for p in unit.pairs if unit.items[p.a].kind == "method"] == []  # ELMo/elmo


@pytest.mark.parametrize(
    ("a", "b", "variant"),
    [
        ("ImageNet_64x64", "ImageNet_128x128", False),  # first clause dropped (section 17)
        ("ResNet", "ResNet-101", True),
        ("BERT", "BERT_large", True),
        ("BERT", "RoBERTa", False),
        ("SQuAD", "TriviaQA", False),
    ],
)
def test_variant_pairs(a: str, b: str, variant: bool):
    assert is_variant(a, b) is variant


def test_the_underscore_base_clause_is_off_after_the_format_check():
    assert is_variant("ImageNet_64x64", "ImageNet_128x128", underscore_base=True)
    assert not is_variant("Average_PSNR", "Average_Recall")
    assert is_variant("Average_PSNR", "Average_Recall", underscore_base=True)


def test_scirex_labels_replace_underscores():
    assert scirex_label("Question_Answering__ ") == "Question Answering"


# ---------------------------------------------------------------- cross-kind traps


def test_traps_are_close_labels_of_different_kinds_and_never_the_same_string():
    unit = scirex_unit(
        scirex_doc(
            [
                {"Method": "SQuADNet", "Material": "SQuAD", "Task": "Reading"},
                {"Method": "Reader", "Material": "Reading", "Task": "Reading_comprehension"},
            ]
        )
    )
    traps = cross_kind_traps([unit])
    pairs = {frozenset((traps.items[p.a].label, traps.items[p.b].label)) for p in traps.pairs}
    assert frozenset(("SQuADNet", "SQuAD")) in pairs  # trigram Jaccard 0.5
    for p in traps.pairs:
        a, b = traps.items[p.a], traps.items[p.b]
        assert a.kind != b.kind and a.key != b.key
        assert p.tags == ("cross_kind",) and p.gold == "negative"


# ------------------------------------------------------------------------ acronyms


def test_acronym_pairs_are_two_items_deduplicated_and_conflicts_flagged():
    pools = {
        "b-pool": [
            Paper("t", "We use Group Relative Policy Optimization (GRPO) for reasoning."),
            Paper("t", "Retrieval augmented generation (RAG) helps."),
        ],
        "a-pool": [
            Paper("t", "We study Group Relative Policy Optimization (GRPO) here."),
            Paper("t", "Reinforcement learning (RL) is old; RL (Robot Learning) too."),
        ],
    }
    units, counts = acronym_units(pools)
    by_pool = {u.unit_id: u for u in units}
    grpo = [(u.items[p.a].label, u.items[p.b].label) for u in units for p in u.pairs]
    assert grpo.count(("GRPO", "Group Relative Policy Optimization")) == 1  # kept in a-pool
    assert counts.dropped_other.get("duplicate") == 1
    rl = [p for p in by_pool["a-pool"].pairs if by_pool["a-pool"].items[p.a].label == "RL"]
    assert len(rl) == 2 and all(p.tags == ("conflicting",) for p in rl)
    for unit in units:
        assert all(i.kind == "method" and "(" not in i.label for i in unit.items)
        assert all(p.gold == "positive" for p in unit.pairs)


def test_frozen_and_run_pools_are_read(tmp_path: Path):
    (tmp_path / "rag.json").write_text(
        json.dumps({"slug": "rag", "papers": [{"title": "T", "abstract": "A"}]})
    )
    assert frozen_pools(tmp_path) == {"rag": [Paper("T", "A")]}

    db = tmp_path / "eval.db"
    con = sqlite3.connect(db)
    con.executescript(
        "CREATE TABLE topics (id INTEGER PRIMARY KEY, slug TEXT);"
        "CREATE TABLE jobs (id TEXT, topic_id INTEGER, checkpoint TEXT);"
        "CREATE TABLE papers (id TEXT, title TEXT, abstract TEXT);"
        "INSERT INTO topics VALUES (1, 'grpo');"
        "INSERT INTO papers VALUES ('p1', 'T1', 'A1'), ('p2', 'T2', 'A2');"
    )
    con.execute(
        "INSERT INTO jobs VALUES ('j1', 1, ?)", (json.dumps({"search": {"paper_ids": ["p1"]}}),)
    )
    con.execute(
        "INSERT INTO jobs VALUES ('j2', 1, ?)",
        (json.dumps({"search": {"paper_ids": ["p1", "p2"]}}),),
    )
    con.commit()
    con.close()
    assert run_pools(db, prefix="pilot-3/") == {
        "pilot-3/grpo": [Paper("T1", "A1"), Paper("T2", "A2")]
    }


# ------------------------------------------------------------------------ freezing


def test_frozen_pairs_round_trip_with_a_stable_digest(tmp_path: Path):
    units = [scico_unit(topic(hard_20=True), end_inclusive=False)]
    digest = write_units(units, tmp_path / "pairs.json")
    again = read_units(tmp_path / "pairs.json")
    assert again == units and units_sha256(again) == digest
    changed = [scico_unit(topic(relations=[]), end_inclusive=False)]
    assert units_sha256(changed) != digest


def test_items_are_hashable_values():
    assert len({Item("a", "method", "a"), Item("a", "method", "a")}) == 1


def test_freeze_writes_once_and_load_checks_the_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import eval.concept_pairs as concept_pairs

    units, counts = scico_units([topic(hard_20=True)], end_inclusive=False)
    monkeypatch.setattr(concept_pairs, "build_all", lambda: {"scico-test": (units, counts)})
    manifest = concept_pairs.freeze(tmp_path)
    described = manifest["files"]["scico-test"]["counts"]
    assert described["pairs"] == 15 and described["positive"] == 2
    assert described["hierarchical"] == 2 and described["dropped"]["generic"] == 1
    assert described["hard_20_units"] == 1
    assert concept_pairs.load_frozen("scico-test", tmp_path) == units
    with pytest.raises(concept_pairs.FrozenError, match="already frozen"):
        concept_pairs.freeze(tmp_path)
    (tmp_path / "scico-test.json").write_text(json.dumps([]))
    with pytest.raises(concept_pairs.FrozenError, match="no longer matches"):
        concept_pairs.load_frozen("scico-test", tmp_path)


def test_the_span_convention_is_the_one_the_format_check_found():
    import eval.concept_pairs as concept_pairs

    assert concept_pairs.SCICO_END_INCLUSIVE is True
    assert concept_pairs.SCICO_TYPES_FIELD is None


def test_mention_keys_include_dropped_strings():
    from eval.concept_pairs import mention_keys

    row = topic()
    row["mentions"].append([2, 6, 7, 1])  # "parsing" becomes context-dependent and is dropped
    keys = mention_keys([row], end_inclusive=False)
    assert "parsing" in keys and "it" in keys and "crf model" in keys
    assert "parsing" not in {i.key for i in scico_unit(row, end_inclusive=False).items}
