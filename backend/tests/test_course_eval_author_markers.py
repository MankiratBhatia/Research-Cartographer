"""The author rule of 5.4 item 6 (`eval.course_rules._author_markers`) prefilters candidate names
by substring for speed. This pins its output to a copy of the unfiltered implementation:
same markers, same order, same duplicates. Synthetic strings only."""

from __future__ import annotations

import random
import re
import time
from collections.abc import Iterable

from eval import course_rules as R


def _reference(text: str, authors: Iterable[str]) -> list[R.Marker]:
    """The implementation before the prefilter, kept verbatim as the oracle."""
    found: list[R.Marker] = []
    names = sorted({a for a in authors if a.strip()})
    lasts = sorted({a.split()[-1] for a in names})
    for name in names:
        if R.has_whole_word(name, text):
            found.append(R.Marker(6, name))
    for last in lasts:
        if re.search(r"(?<![^\W_])" + re.escape(last) + r"\s+et\s+al\.", text):
            found.append(R.Marker(6, f"{last} et al."))
    for first in lasts:
        for second in lasts:
            pattern = (
                r"(?<![^\W_])" + re.escape(first) + r"\s+and\s+" + re.escape(second) + r"(?![^\W_])"
            )
            if re.search(pattern, text):
                found.append(R.Marker(6, f"{first} and {second}"))
    return found


AUTHORS = [
    "Ada Lee",
    "Bo Leeds",
    "Cy Lee",  # shares the surname "Lee"
    "Dan O'Brien",
    "Eve Smith-Jones",
    "Fay Smith",
    "Gil (x)",
    "Hal a.b",
    "Ivo Ng",
    "Jo Ångström",
    "Kai Müller",
    "Liu",
    "Mo Wang",
    "Ng Wang",
    "Zoë Ng",
    "",
    "   ",
    "\t\n",
    "Ada Lee",  # duplicate
    "Ada  Lee",  # double space: a distinct name with the same surname
]

FIXED_TEXTS = [
    "",
    " ",
    "Lee et al. showed it.",
    "Leeds et al. showed it.",
    "Lee and Lee wrote it.",
    "Lee and Leeds, then Leeds and Lee.",
    "Fleet and Leeward are not names.",
    "Lee\tand\nWang agree; Wang  et   al. too.",
    "O'Brien and Smith-Jones and Smith said so.",
    "Smith-Jones et al. and Smith et al.",
    "(x) and (x) and (x) et al.",
    "a.b and abb et al. and a.b et al.",
    "Ångström and Müller, Müller et al.",
    "Ada Lee and Ada  Lee and Cy Lee.",
    "ada lee and LEE et al. (case differs)",
    "Ng and Ng and Ng. Zoë Ng et al.",
    "Lee_and Wang and Lee2 and Leeet al.",
    "Liu",
    "Wang et al.Liu and Liu",
]

CHARS = list("abLeNgWnsmithO'-()._ \t\nÅüëJ2")
TOKENS = [
    " and ",
    " and ",
    " et al.",
    " et al",
    " ",
    "Lee",
    "Leeds",
    "Wang",
    "Ng",
    "Smith",
    "Smith-Jones",
    "O'Brien",
    "(x)",
    "a.b",
    "Ångström",
    "Müller",
    "Liu",
]


def test_matches_the_reference_on_fixed_cases() -> None:
    for text in FIXED_TEXTS:
        assert R._author_markers(text, AUTHORS) == _reference(text, AUTHORS), text
        assert R._author_markers(text, []) == _reference(text, []) == []
        assert R._author_markers(text, ["", " "]) == []


def test_matches_the_reference_on_random_cases() -> None:
    rng = random.Random(20261212)
    hits: list[R.Marker] = []
    for _ in range(3000):
        authors = rng.sample(AUTHORS, rng.randint(0, len(AUTHORS)))
        authors += rng.choices(authors, k=rng.randint(0, 3)) if authors else []
        text = "".join(
            rng.choice(TOKENS) if rng.random() < 0.7 else rng.choice(CHARS)
            for _ in range(rng.randint(0, 20))
        )
        expected = _reference(text, authors)
        assert R._author_markers(text, authors) == expected, (text, authors)
        hits.extend(expected)
    _assert_not_vacuous(hits)


def _assert_not_vacuous(hits: list[R.Marker]) -> None:
    """The random cases must exercise every branch, not only agree on empty output."""
    assert sum(" and " in m.text for m in hits) >= 30
    assert sum(m.text.endswith(" et al.") for m in hits) >= 30
    assert sum(" and " not in m.text and not m.text.endswith(" et al.") for m in hits) >= 30


def test_matches_the_reference_with_random_names() -> None:
    rng = random.Random(404)
    letters = "abcdeLMNÅü'-.()"
    hits: list[R.Marker] = []
    for _ in range(500):
        lasts = ["".join(rng.choice(letters) for _ in range(rng.randint(1, 3))) for _ in range(12)]
        authors = [f"A {last}" for last in lasts] + rng.choices(lasts, k=3)
        pieces = lasts + [" and ", " et al.", " ", "x", "-"]
        text = "".join(rng.choice(pieces) for _ in range(rng.randint(0, 20)))
        expected = _reference(text, authors)
        assert R._author_markers(text, authors) == expected, (text, authors)
        hits.extend(expected)
    _assert_not_vacuous(hits)


def test_many_absent_surnames_run_fast() -> None:
    rng = random.Random(7)

    def word(n: int) -> str:
        return "".join(rng.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(n)).title()

    authors = [f"{word(5)} {word(7)}" for _ in range(404)]
    assert len({a.split()[-1] for a in authors}) == 404
    text = "Retrieval combines a sparse index with a dense encoder to find passages."
    start = time.perf_counter()
    assert R._author_markers(text, authors) == []
    assert time.perf_counter() - start < 5.0  # the unfiltered rule took about 9 s
