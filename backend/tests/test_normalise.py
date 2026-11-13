"""String normalisation of concept labels (plan section 11.2, step 1)."""

from __future__ import annotations

import random
import re

import pytest

from app.graph.normalise import (
    normalise_label,
    prepare,
    singularise,
    split_parenthetical,
    strip_leading_articles,
    tokenise,
)

# --- the plan's required case -------------------------------------------------------


def test_plan_case_dense_retrieval_variants_share_one_norm() -> None:
    norms = {normalise_label(x) for x in ("Dense Retrieval", "dense retrievals", "dense-retrieval")}
    assert norms == {"dense retrieval"}


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Transformers", "transformer"),
        ("Self-Attention Mechanism", "self attention mechanism"),
        ("The Transformer", "transformer"),
        ("an attention sink", "attention sink"),
        ("A Survey of Policies", "survey of policy"),
        ("Gaussian processes", "gaussian process"),
        ("LLMs", "llm"),
        ("GANs", "gan"),
        ("KV caches", "kv cache"),
        ("Hardie's method", "hardie method"),
        ("real HSI/MSI/PAN image dataset", "real hsi msi pan image dataset"),
        ("drug/protein synthesis", "drug protein synthesis"),
        ("deep learning (DL) methods", "deep learning dl method"),
        ("snake_case_label", "snake case label"),
        ("Recall@10", "recall 10"),
    ],
)
def test_examples(label: str, expected: str) -> None:
    assert normalise_label(label) == expected


# --- symbol rule: meaning-bearing symbols survive -----------------------------------


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("C*-RASP", "C-RASP"),
        ("C++", "C"),
        ("C#", "C"),
        ("C++", "C#"),
        ("Q*", "Q"),
        ("A* search", "search"),
        ("A* search", "A search"),
        ("GPT-4", "GPT-4o"),
        ("GPT-3.5", "GPT-35"),
        ("L1 regularisation", "L2 regularisation"),
        ("BERT", "BERTScore"),
        ("ResNet-50", "ResNet-101"),
        ("top-k", "top-1"),
        ("F1", "F"),
        ("β-VAE", "VAE"),
        ("π-calculus", "calculus"),
        ("3D convolution", "3-D convolution"),
    ],
)
def test_distinct_names_keep_distinct_norms(left: str, right: str) -> None:
    assert normalise_label(left) != normalise_label(right)


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("C*-RASP", "c* rasp"),
        ("C-RASP", "c rasp"),
        ("C++", "c++"),
        ("C#", "c#"),
        ("Q*", "q*"),
        ("A* search", "a* search"),
        ("GPT-4", "gpt 4"),
        ("GPT-4o", "gpt 4o"),
        ("GPT-3.5 Turbo", "gpt 3.5 turbo"),
        ("bge-small-en-v1.5", "bge small en v1.5"),
        ("ResNet-50", "resnet 50"),
        ("top-k", "top k"),
        ("top-1 accuracy", "top 1 accuracy"),
        ("k-means", "k means"),
        ("β-VAE", "β vae"),
        ("BERT+CRF", "bert crf"),
        ("ResNet++", "resnet++"),
        ("Kinetics-400", "kinetics 400"),
    ],
)
def test_symbol_rule(label: str, expected: str) -> None:
    assert normalise_label(label) == expected


def test_trailing_period_is_not_a_decimal_point() -> None:
    assert normalise_label("version 3.") == "version 3"
    assert normalise_label("e.g. dense retrieval") == "e g dense retrieval"


# --- unicode variants ---------------------------------------------------------------


@pytest.mark.parametrize(
    "variant",
    [
        "dense-retrieval",
        "dense‐retrieval",  # hyphen
        "dense‑retrieval",  # non-breaking hyphen
        "dense–retrieval",  # en dash
        "dense—retrieval",  # em dash
        "dense−retrieval",  # minus sign
        "dense－retrieval",  # fullwidth hyphen-minus (NFKC)
        "ｄｅｎｓｅ ｒｅｔｒｉｅｖａｌ",  # fullwidth letters (NFKC)
        "dense retrieval",  # no-break space
        "“dense retrieval”",  # curly double quotes
        "'dense retrieval'",
        "‘dense retrieval’",
    ],
)
def test_unicode_variants(variant: str) -> None:
    assert normalise_label(variant) == "dense retrieval"


def test_unicode_asterisk_and_sharp_variants() -> None:
    assert normalise_label("C∗-RASP") == normalise_label("C*-RASP")  # asterisk operator
    assert normalise_label("C＊-RASP") == normalise_label("C*-RASP")  # fullwidth (NFKC)
    assert normalise_label("C♯") == normalise_label("C#")  # music sharp
    assert normalise_label("C＋＋") == normalise_label("C++")  # fullwidth plus


def test_curly_possessive_matches_straight_possessive() -> None:
    assert normalise_label("Hardie’s method") == normalise_label("Hardie's method")
    assert normalise_label("Bayes' theorem") == "bayes theorem"


def test_ligature_and_superscript_fold_under_nfkc() -> None:
    assert normalise_label("ﬁne-tuning") == "fine tuning"  # "fi" ligature
    assert normalise_label("L² norm") == normalise_label("L2 norm")


# --- whitespace ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "variant",
    ["  dense   retrieval  ", "dense\tretrieval", "dense\nretrieval", "\r\ndense retrieval\n"],
)
def test_whitespace_collapses(variant: str) -> None:
    assert normalise_label(variant) == "dense retrieval"


# --- empty and punctuation-only -----------------------------------------------------


@pytest.mark.parametrize("label", ["", " ", "\n\t", "---", "()", "/", "...", "—", "''", "_"])
def test_empty_or_punctuation_only_gives_empty(label: str) -> None:
    assert normalise_label(label) == ""


def test_articles_alone_keep_their_last_token() -> None:
    assert normalise_label("The") == "the"
    assert normalise_label("the a") == "a"
    assert strip_leading_articles([]) == []
    assert strip_leading_articles(["the", "an", "pile"]) == ["pile"]


# --- singularisation ----------------------------------------------------------------


@pytest.mark.parametrize(
    "word",
    [
        "analysis",
        "bias",
        "loss",
        "class",
        "consensus",
        "focus",
        "corpus",
        "physics",
        "dynamics",
        "series",
        "species",
        "process",
        "gas",
        "lens",
        "bayes",
        "means",
        "news",
        "robustness",
        "continuous",
        "matrices",
        "indices",
        "vertices",
        "axes",
        "analyses",
        "hypotheses",
        "nas",
        "gps",
        "ms",
        "data",
        "criteria",
    ],
)
def test_singularise_leaves_singular_and_irregular_words(word: str) -> None:
    assert singularise(word) == word


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        ("transformers", "transformer"),
        ("retrievals", "retrieval"),
        ("policies", "policy"),
        ("strategies", "strategy"),
        ("movies", "movie"),
        ("ties", "tie"),
        ("processes", "process"),
        ("losses", "loss"),
        ("classes", "class"),
        ("biases", "bias"),
        ("focuses", "focus"),
        ("lenses", "lens"),
        ("boxes", "box"),
        ("meshes", "mesh"),
        ("approaches", "approach"),
        ("patches", "patch"),
        ("reaches", "reach"),
        ("caches", "cache"),
        ("headaches", "headache"),
        ("niches", "niche"),
        ("devices", "device"),
        ("databases", "database"),
        ("causes", "cause"),
        ("sizes", "size"),
        ("llms", "llm"),
        ("vaes", "vae"),
        ("curves", "curve"),
    ],
)
def test_singularise_plurals(word: str, expected: str) -> None:
    assert singularise(word) == expected
    assert singularise(expected) == expected


def test_singularise_skips_non_letter_and_non_ascii_words() -> None:
    assert singularise("a100s") == "a100s"
    assert singularise("c++s") == "c++s"
    assert singularise("βetas") == "βetas"


def test_only_the_trailing_word_is_singularised() -> None:
    assert normalise_label("graphs neural networks") == "graphs neural network"
    assert normalise_label("Bayes classifier") == "bayes classifier"


def test_all_caps_acronym_is_folded_before_singularising() -> None:
    # Documented trade-off: case is folded first (for idempotence), so a case-only
    # guard is impossible. Short acronyms are protected by length.
    assert normalise_label("NAS") == "nas"
    assert normalise_label("GPS") == "gps"
    assert normalise_label("LLMs") == normalise_label("LLM")


# --- trailing parenthetical short forms ---------------------------------------------


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        (
            "alternating direction method of multipliers (ADMM)",
            ("alternating direction method of multipliers", "ADMM"),
        ),
        ("Fusion-Guided Inception Network (FGIN)", ("Fusion-Guided Inception Network", "FGIN")),
        ("maximum a posteriori (MAP)", ("maximum a posteriori", "MAP")),
        (
            "stateless Differentiable Neural Computer (sDNC)",
            ("stateless Differentiable Neural Computer", "sDNC"),
        ),
        ("Interconnected Fusion (IF)", ("Interconnected Fusion", "IF")),
        ("large language model (GPT-4)", ("large language model", "GPT-4")),
        ("  dense  retrieval   (DR) ", ("dense retrieval", "DR")),
        ("dense retrieval （DR）", ("dense retrieval", "DR")),  # fullwidth parens
    ],
)
def test_split_parenthetical_short_forms(label: str, expected: tuple[str, str | None]) -> None:
    assert split_parenthetical(label) == expected


@pytest.mark.parametrize(
    "label",
    [
        "dense retrieval",
        "(ADMM)",  # nothing before it
        "deep learning (DL) methods",  # not trailing
        "convolution (3D)",  # one letter
        "model (v2)",  # one letter
        "regulariser (L1)",  # one letter
        "method (A)",  # too short
        "method (abcdefghijk)",  # 11 characters
        "method (two words)",  # whitespace
        "method (a(b))",  # nested
        "method(ADMM)",  # no space before the bracket
        "method (ADMM) (FGIN",  # unbalanced
    ],
)
def test_split_parenthetical_leaves_other_labels(label: str) -> None:
    assert split_parenthetical(label) == (prepare(label), None)


def test_split_parenthetical_takes_only_one_trailing_short_form() -> None:
    assert split_parenthetical("X model (AB) (CD)") == ("X model (AB)", "CD")


def test_trailing_short_form_does_not_change_the_norm() -> None:
    long = "alternating direction method of multipliers"
    assert normalise_label(f"{long} (ADMM)") == normalise_label(long)
    assert normalise_label("Fusion-Guided Inception Network (FGIN)") == (
        "fusion guided inception network"
    )
    # a short form alone is a label in its own right
    assert normalise_label("ADMM") == "admm"
    assert normalise_label("(ADMM)") == "admm"


def test_non_trailing_parenthetical_stays_as_tokens() -> None:
    assert normalise_label("convolution (3D)") == "convolution 3d"
    assert normalise_label("model (v2)") == "model v2"


# --- tokeniser ----------------------------------------------------------------------


def test_tokenise() -> None:
    assert tokenise("c*-rasp, c++ and q* (3.5)") == ["c*", "rasp", "c++", "and", "q*", "3.5"]
    assert tokenise("bert+crf") == ["bert", "crf"]
    assert tokenise("*+#") == []


# --- properties: idempotence, determinism, case-insensitivity -----------------------

_PIECES = [
    "dense",
    "Retrievals",
    "the",
    "A",
    "an",
    "GPT",
    "4o",
    "3.5",
    "C",
    "RASP",
    "β",
    "π",
    "LLMs",
    "policies",
    "analysis",
    "Hardie's",
    "caches",
    "approaches",
    "biases",
    "matrices",
    "processes",
    "ADMM",
    "sDNC",
    "x",
    "ss",
    "ies",
    "es",
]
_JOINERS = [" ", "  ", "-", "–", "—", "/", "_", ".", ",", "\t", "\n", " ", ""]
_SYMBOLS = ["*", "+", "#", "'", "’", '"', "(", ")", "@", "&", "∗", "＊", "♯"]
_OUTPUT_TOKEN = re.compile(r"(?:[^\W_]|(?<=\d)\.(?=\d))+[*+#]*")


def _random_label(rng: random.Random) -> str:
    parts: list[str] = []
    for _ in range(rng.randint(0, 6)):
        roll = rng.random()
        if roll < 0.55:
            parts.append(rng.choice(_PIECES))
        elif roll < 0.75:
            parts.append(rng.choice(_SYMBOLS))
        elif roll < 0.85:
            parts.append(chr(rng.randint(0x20, 0x2FFF)))
        else:
            parts.append(f"({rng.choice(_PIECES)})")
        parts.append(rng.choice(_JOINERS))
    return "".join(parts)


def _random_codepoints(rng: random.Random) -> str:
    return "".join(chr(rng.randint(0x20, 0x2FFFF)) for _ in range(rng.randint(0, 12)))


@pytest.mark.parametrize("seed", range(5))
def test_idempotent_and_deterministic_on_generated_labels(seed: int) -> None:
    rng = random.Random(seed)
    for _ in range(2000):
        label = _random_label(rng) if rng.random() < 0.8 else _random_codepoints(rng)
        once = normalise_label(label)
        assert normalise_label(label) == once, label
        assert normalise_label(once) == once, label
        if once:
            assert once == once.strip() and "  " not in once, label
            assert all(_OUTPUT_TOKEN.fullmatch(tok) for tok in once.split(" ")), label


@pytest.mark.parametrize("seed", range(3))
def test_case_insensitive_on_generated_ascii_labels(seed: int) -> None:
    rng = random.Random(1000 + seed)
    ascii_pieces = [p for p in _PIECES if p.isascii()]
    for _ in range(1000):
        label = " ".join(rng.choice(ascii_pieces) for _ in range(rng.randint(1, 5)))
        norm = normalise_label(label)
        assert normalise_label(label.upper()) == norm, label
        assert normalise_label(label.lower()) == norm, label


def test_split_parenthetical_never_raises_on_generated_labels() -> None:
    rng = random.Random(7)
    for _ in range(2000):
        label = _random_label(rng)
        base, short = split_parenthetical(label)
        if short is not None:
            assert base and " " not in short and 2 <= len(short) <= 10
