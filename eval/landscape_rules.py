"""The evaluator's own rules for Phase 6 (docs/EVALUATION_PROTOCOL_PHASE_6.md, sections 4 and 9).

Deliberately independent of the application: nothing here imports `app.landscape` (only its
DTO is read elsewhere), and nothing here was written from its code (protocol section 10). Where
these rules and the application's own figures disagree, both are reported and every
disagreement is listed; neither is edited to make them agree (P6-D7).

- Tokens: NFKC, case fold, split on every character that is not a letter or digit. A token is a
  content word unless it is purely numeric or in `STOPLIST`.
- In vocabulary: a content word equal to a token of the supplied vocabulary, or equal to one
  after removing a final `s` or `es` from either side. Nothing else.
- Markers: exactly `[arXiv:ID]`, ID unversioned, one per bracket. Valid if ID is in the allowed
  set, invalid if not; any other bracketed text containing `arXiv` is malformed and counts as no
  marker.
- Sentences: the splitter of section 4.
- Plain text, sentence status and fallback labels (added 2026-11-16, protocol section 17):
  written from the contract text. Since 2026-11-17 coverage carries the overview fact sheet
  (`coverage.overview.sheet`), so the fact-sheet number condition of `stripped_unsafe` and the
  allowed citation ids are recomputed from it (`sheet_numbers`, `sheet_ids`).
- Silhouette: cosine distance, numpy only; a point in a one-member cluster scores 0.
- Bootstrap: topics are the unit, 10,000 resamples, percentile 95% intervals, seed 20261115.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

import numpy as np

SEED = 20261115
RESAMPLES = 10_000
SHUFFLE_SEEDS = (1, 2, 3, 4, 5)

# Frozen Phase 6 constants (protocol sections 2, 3 and 10), as the evaluator reads them.
K_MIN, K_MAX = 3, 8
THEMES_MIN, THEMES_MAX = 4, 8  # the definition-of-done target on final themes (P6-D5)
MIN_USABLE = 6
STRIP_LIMIT = 0.20
TITLE_WORD_CAP = 6
DESCRIPTION_SENTENCE_CAP = 2
OPEN_PROBLEM_THRESHOLD = 0.82
OPEN_PROBLEMS_SHOWN = 5
SILHOUETTE_TOLERANCE = 1e-6
K_TIE_TOLERANCE = 1e-9
SILHOUETTE_TARGET = 0.20
TITLE_VIOLATION_TARGET = 0.10

STOPLIST = frozenset(
    [
        "a",
        "an",
        "the",
        "and",
        "or",
        "of",
        "for",
        "in",
        "on",
        "to",
        "with",
        "via",
        "by",
        "from",
        "as",
        "at",
        "into",
        "over",
        "under",
        "between",
        "across",
        "through",
        "without",
        "vs",
        "versus",
    ]
)

# ----------------------------------------------------------------------------- tokens


def tokens(text: str) -> list[str]:
    """NFKC, case fold, split on every character that is not a letter or digit."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    out: list[str] = []
    current: list[str] = []
    for ch in folded:
        if ch.isalnum():
            current.append(ch)
        elif current:
            out.append("".join(current))
            current = []
    if current:
        out.append("".join(current))
    return out


def is_content(token: str) -> bool:
    return not token.isnumeric() and token not in STOPLIST


def content_words(text: str) -> list[str]:
    return [t for t in tokens(text) if is_content(t)]


def _variants(word: str) -> set[str]:
    found = {word}
    if word.endswith("es") and len(word) > 2:
        found.add(word[:-2])
    if word.endswith("s") and len(word) > 1:
        found.add(word[:-1])
    return found


@dataclass(frozen=True)
class Vocabulary:
    """The tokens of a theme's supplied vocabulary (concept labels and member titles)."""

    words: frozenset[str]
    reduced: frozenset[str]  # every variant of every token

    @classmethod
    def of(cls, phrases: Iterable[str]) -> Vocabulary:
        words = frozenset(t for p in phrases for t in tokens(p))
        return cls(words, frozenset(v for w in words for v in _variants(w)))

    def union(self, other: Vocabulary) -> Vocabulary:
        return Vocabulary(self.words | other.words, self.reduced | other.reduced)

    def contains(self, word: str) -> bool:
        return bool(_variants(word) & self.reduced)


def violations(text: str, vocabulary: Vocabulary) -> list[str]:
    """Content words of `text` that are not in vocabulary, in order, without repeats."""
    return list(dict.fromkeys(w for w in content_words(text) if not vocabulary.contains(w)))


def violates(text: str, vocabulary: Vocabulary) -> bool:
    return bool(violations(text, vocabulary))


def word_count(text: str) -> int:
    """Words as whitespace-separated runs (for the title word cap)."""
    return len(text.split())


# ---------------------------------------------------------------------------- markers

_ID = r"(?:\d{4}\.\d{4,5}|[A-Za-z][A-Za-z.\-]*/\d{7})"
MARKER = re.compile(r"\[arXiv:(" + _ID + r")\]")
_BRACKETED = re.compile(r"\[[^\[\]]*\]")


@dataclass(frozen=True)
class Markers:
    valid: tuple[str, ...]  # well-formed, in the allowed set
    invalid: tuple[str, ...]  # well-formed, outside the allowed set
    malformed: tuple[str, ...]  # other bracketed text containing "arXiv" (counts as none)

    @property
    def well_formed(self) -> tuple[str, ...]:
        return self.valid + self.invalid

    @property
    def total(self) -> int:
        return len(self.valid) + len(self.invalid) + len(self.malformed)


def markers(text: str, allowed: Iterable[str]) -> Markers:
    allowed_set = set(allowed)
    valid: list[str] = []
    invalid: list[str] = []
    malformed: list[str] = []
    for match in _BRACKETED.finditer(text):
        whole = match.group(0)
        exact = MARKER.fullmatch(whole)
        if exact:
            (valid if exact.group(1) in allowed_set else invalid).append(exact.group(1))
        elif "arxiv" in whole.casefold():
            malformed.append(whole)
    return Markers(tuple(valid), tuple(invalid), tuple(malformed))


def sentence_ok(text: str, allowed: Iterable[str]) -> bool:
    """S4's sentence rule: at least one valid marker, and no invalid or malformed one."""
    found = markers(text, allowed)
    return bool(found.valid) and not found.invalid and not found.malformed


# ------------------------------------------------------------------ plain-text rule
# The contract's plain-text rule (protocol section 3, changed 2026-11-16, section 17), written
# here from the contract text: letters (`str.isalpha`), decimal digits (Unicode Nd), the space
# character and this punctuation; any string containing `://` or `www.` (any case) fails.

PLAIN_PUNCTUATION = frozenset(".,;:'\"()-/&%+!?‘’“”–—")
# Invisible Hangul filler letters: `str.isalpha` is True, the rule rejects them.
HANGUL_FILLERS = frozenset("ᅟᅠㅤﾠ")
_ARXIV_ID_SHAPE = re.compile(r"(?<!\d)\d{4}\.\d{4,5}(?!\d)")
NUMBER_TOKEN = re.compile(r"\d+(?:[.,]\d+)*")  # maximal digit runs, `.` or `,` between digits
_BEFORE_MARKER = frozenset(" (")
_AFTER_MARKER = frozenset(" .,;!?)")
_SENTENCE_OPENERS = frozenset("'\"‘“(")
_LIST_ITEM = re.compile(r"\d+[.)]")


def _plain_char(ch: str) -> bool:
    if ch in HANGUL_FILLERS:
        return False
    return ch == " " or ch.isalpha() or unicodedata.category(ch) == "Nd" or ch in PLAIN_PUNCTUATION


def plain_text(text: str) -> bool:
    """True when `text` satisfies the plain-text rule. Nothing is repaired."""
    folded = text.casefold()
    if "://" in folded or "www." in folded:
        return False
    return all(_plain_char(ch) for ch in text)


def not_plain_characters(text: str) -> list[str]:
    """The characters of `text` outside the plain-text rule, in order, without repeats."""
    return list(dict.fromkeys(ch for ch in text if not _plain_char(ch)))


def collapse_whitespace(text: str) -> str:
    """Whitespace runs to one space (the label rule tests plainness after this)."""
    return re.sub(r"\s+", " ", text)


def residue(text: str) -> str:
    """The sentence with every well-formed marker replaced by a space and nothing else changed
    (the contract's `stripped_unsafe` residue; line breaks stay, so they fail the rule)."""
    return MARKER.sub(" ", text)


def number_tokens(text: str) -> list[str]:
    return NUMBER_TOKEN.findall(text)


def markers_standing_alone(text: str) -> bool:
    """Condition (b): before every well-formed marker the start, a space or `(`; after it the
    end, a space or one of `. , ; ! ? )`."""
    for match in MARKER.finditer(text):
        before = text[match.start() - 1] if match.start() > 0 else None
        after = text[match.end()] if match.end() < len(text) else None
        if before is not None and before not in _BEFORE_MARKER:
            return False
        if after is not None and after not in _AFTER_MARKER:
            return False
    return True


def well_started(text: str) -> bool:
    """Condition (d): starts with a letter, a digit, a straight or curly opening quote or `(`,
    and not with digits followed by `.` or `)` (a list-item form). Read on the text as given."""
    if not text:
        return False
    first = text[0]
    opener = first.isalpha() or unicodedata.category(first) == "Nd" or first in _SENTENCE_OPENERS
    return opener and first not in HANGUL_FILLERS and not _LIST_ITEM.match(text)


def unsafe_reasons(text: str, allowed: Iterable[str], numbers: Iterable[str]) -> list[str]:
    """Why a validly cited sentence is `stripped_unsafe`: (a) a malformed marker; (b) a marker
    not standing alone; (c) a `[` or `]`, "arxiv" (any case), an arXiv-shaped id, a character
    outside the plain-text rule, or a number token not among `numbers` (the fact sheet's
    numbers, `sheet_numbers`; membership only) in the residue; (d) a bad start."""
    reasons: list[str] = []
    if markers(text, allowed).malformed:
        reasons.append("malformed marker")
    if not markers_standing_alone(text):
        reasons.append("marker not standing alone")
    rest = residue(text)
    if "[" in rest or "]" in rest:
        reasons.append("bracket outside a marker")
    if "arxiv" in rest.casefold():
        reasons.append("arxiv outside a marker")
    if _ARXIV_ID_SHAPE.search(rest):
        reasons.append("arXiv-shaped id outside a marker")
    if not plain_text(rest):
        reasons.append(NOT_PLAIN)
    if unknown := unknown_numbers(text, numbers):
        reasons.append(f"{NOT_IN_SHEET}: {', '.join(unknown)}")
    if not well_started(text):
        reasons.append("bad sentence start")
    return reasons


NOT_PLAIN = "not plain text"
NOT_IN_SHEET = "number not in the fact sheet"


def unknown_numbers(text: str, numbers: Iterable[str]) -> list[str]:
    """Number tokens of the residue that are not among `numbers` (the fact sheet's numbers)."""
    known = set(numbers)
    return [n for n in number_tokens(residue(text)) if n not in known]


def sentence_status(text: str, allowed: Iterable[str], numbers: Iterable[str]) -> str:
    """The evaluator's reading of the contract's sentence status (section 3, changed
    2026-11-16), in the contract's order: `stripped_invalid`, `stripped_uncited`,
    `stripped_unsafe`, `kept`. `numbers` are the fact sheet's numbers (`sheet_numbers`); since
    2026-11-17 the number condition is fully recomputed, so every verdict is a verdict."""
    allowed_set = set(allowed)
    found = markers(text, allowed_set)
    if found.invalid:
        return "stripped_invalid"
    if not found.valid or text.lstrip().startswith("#"):
        return "stripped_uncited"
    if unsafe_reasons(text, allowed_set, numbers):
        return "stripped_unsafe"
    return "kept"


# ------------------------------------------------------------------- the fact sheet
# `coverage.overview.sheet` (contract change of 2026-11-17): the overview fact sheet exactly as
# sent to the model, block delimiters included.

SHEET_BEGIN = "<<<BEGIN FACT SHEET>>>"
SHEET_END = "<<<END FACT SHEET>>>"


def sheet_ids(sheet: str) -> list[str]:
    """The allowed citation ids by the protocol's definition ("exactly the papers supplied to
    the overview call"): the ids of the well-formed `[arXiv:ID]` markers printed in the sheet,
    in order of first appearance, without repeats."""
    return list(dict.fromkeys(m.group(1) for m in MARKER.finditer(sheet)))


def sheet_numbers(
    sheet: str, papers_selected: int, theme_sizes: Mapping[int, int]
) -> frozenset[str]:
    """The fact sheet's numbers: the number tokens of the sheet text (this module's
    `number_tokens`, on the whole text, delimiters and markers included) together with the
    selected-paper count and every theme's rank and paper count (`theme_sizes`: rank -> papers)."""
    found = set(number_tokens(sheet)) | {str(papers_selected)}
    for rank, size in theme_sizes.items():
        found |= {str(rank), str(size)}
    return frozenset(found)


def sheet_delimited(sheet: str) -> bool:
    """Whether the sheet carries its block delimiters, begin before end (a diagnostic)."""
    begin, end = sheet.find(SHEET_BEGIN), sheet.rfind(SHEET_END)
    return 0 <= begin < end


# ------------------------------------------------------------------- the rendering
# The contract's fact-sheet sanitisation (`coverage.labels.themes[].vocabulary` is "exactly as
# rendered in the fact sheet"), written here from its documented rules, not from the
# application's code (S7 reading corrected 2026-11-17, protocol section 17).

CONCEPT_LABEL_CAP = 48
TITLE_CAP = 150
_ANGLE_RUNS = re.compile(r"<{2,}|>{2,}")
_SPACE_RUNS = re.compile(r" {2,}")


def sanitise(text: str, cap: int) -> str:
    """In order: every whitespace character becomes a space; other control and format
    characters (Unicode Cc, Cf) are removed; `"` becomes `'`; `[` becomes `(` and `]` becomes
    `)`; a run of two or more `<` (or of `>`) becomes one; runs of spaces collapse to one; the
    ends are stripped; the text is cut at `cap` code points (no ellipsis) and stripped again."""
    out = "".join(
        " " if ch.isspace() else "" if unicodedata.category(ch) in ("Cc", "Cf") else ch
        for ch in text
    )
    out = out.replace('"', "'").replace("[", "(").replace("]", ")")
    out = _ANGLE_RUNS.sub(lambda m: m.group(0)[0], out)
    out = _SPACE_RUNS.sub(" ", out).strip()
    return out[:cap].strip()


def rendered_concept(label: str) -> str | None:
    """A concept label as supplied: sanitised at 48 code points; None when it becomes empty
    (such a label is dropped, never supplied)."""
    return sanitise(label, CONCEPT_LABEL_CAP) or None


def rendered_title(title: str) -> str:
    """A member title as supplied: sanitised at 150 code points; `(untitled)` when empty."""
    return sanitise(title, TITLE_CAP) or UNTITLED


# ------------------------------------------------------------------- fallback labels

UNTITLED = "(untitled)"


@dataclass(frozen=True)
class FallbackLabel:
    basis: str  # concepts | top_paper_title | theme_number
    title: str
    description: str


def expected_fallback(
    rank: int, concepts: Sequence[str], titles: Sequence[str], papers: int
) -> FallbackLabel:
    """The contract's fallback label (section 3, changed 2026-11-16) from the theme's rendered
    vocabulary: plain concept labels in the supplied order; else the best-ranked plain member
    title that is not the `(untitled)` placeholder (`titles` in member rank order); else the
    theme number. Strings that fail the plain-text rule are skipped whole, never repaired."""
    plain = [c for c in concepts if plain_text(c)]
    if plain:
        return FallbackLabel("concepts", " & ".join(plain[:2]), ", ".join(plain[:5]))
    for title in titles:
        if plain_text(title) and title != UNTITLED:
            return FallbackLabel("top_paper_title", " ".join(title.split()[:6]), title)
    return FallbackLabel("theme_number", f"Theme {rank}", f"A group of {papers} papers.")


# -------------------------------------------------------------------------- sentences

_HEADING = re.compile(r"^\s*#")
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_ABBREVIATIONS = ("e.g.", "i.e.", "et al.", "cf.", "vs.", "fig.", "eq.")
# `.`, `!` or `?`, optionally followed by markers, `)` or `]`, then whitespace and an upper-case
# letter, digit or `[` (the upper-case test is done in code, for any script).
_BOUNDARY = re.compile(r"[.!?](?:\[arXiv:[^\[\]]*\]|[)\]])*(?=\s+(\S))")


@dataclass(frozen=True)
class SplitText:
    sentences: tuple[str, ...]
    headings: tuple[str, ...]


def _abbreviated(text: str, end: int) -> bool:
    before = text[: end + 1].casefold()
    for abbreviation in _ABBREVIATIONS:
        if before.endswith(abbreviation):
            start = len(before) - len(abbreviation)
            if start == 0 or not before[start - 1].isalnum():
                return True
    return False


def split_block(block: str) -> list[str]:
    out: list[str] = []
    start = 0
    for match in _BOUNDARY.finditer(block):
        nxt = match.group(1)
        if not (nxt.isupper() or nxt.isdigit() or nxt == "["):
            continue
        if block[match.start()] == "." and _abbreviated(block, match.start()):
            continue
        piece = block[start : match.end()].strip()
        if piece:
            out.append(piece)
        start = match.end()
    tail = block[start:].strip()
    if tail:
        out.append(tail)
    return out


def split_sentences(markdown: str) -> SplitText:
    """Section 4's splitter: heading lines removed (counted separately), list bullets removed,
    blocks split on blank lines, then sentence boundaries within each block."""
    headings: list[str] = []
    blocks: list[list[str]] = [[]]
    for line in markdown.splitlines():
        if not line.strip():
            blocks.append([])
            continue
        if _HEADING.match(line):
            headings.append(line.strip())
            blocks.append([])
            continue
        blocks[-1].append(_BULLET.sub("", line, count=1).strip())
    sentences: list[str] = []
    for lines in blocks:
        text = " ".join(part for part in lines if part)
        if text:
            sentences.extend(split_block(text))
    return SplitText(tuple(sentences), tuple(headings))


def shown_sentences(markdown: str) -> list[str]:
    """Section 4's split applied to the text exactly as shown (S18, 2026-11-17): blocks split on
    blank lines and sentence boundaries found as in `split_block`, but no character inside a
    sentence is changed (a line break, tab, bullet or heading character stays, so it can fail
    the plain-text rule); only the whitespace around a sentence is dropped. A heading line is
    its own item (the ordinary split removes it and counts it separately; it is shown text)."""
    out: list[str] = []
    block: list[str] = []

    def flush() -> None:
        text = "\n".join(block).strip()
        if text:
            out.extend(split_block(text))
        block.clear()

    for line in markdown.split("\n"):
        if not line.strip():
            flush()
        elif _HEADING.match(line):
            flush()
            out.append(line.strip())
        else:
            block.append(line)
    flush()
    return out


def plain_faults(text: str) -> list[str]:
    """Why `text` fails the plain-text rule: each character outside it (in order, no repeats,
    as `repr`), and `://` or `www.` if present. Empty when the text is plain."""
    faults = [repr(ch) for ch in not_plain_characters(text)]
    folded = text.casefold()
    faults += [s for s in ("://", "www.") if s in folded]
    return faults


# ------------------------------------------------------------------------- silhouette


def unit_rows(vectors: np.ndarray) -> np.ndarray:
    data = np.asarray(vectors, dtype=np.float64)
    norms = np.linalg.norm(data, axis=1, keepdims=True)
    return data / np.where(norms == 0, 1.0, norms)


def silhouette_samples(vectors: np.ndarray, labels: Sequence[int]) -> np.ndarray:
    """Per-point silhouette with cosine distance (1 - cosine). A point whose cluster has one
    member scores 0. Needs at least two clusters."""
    data = unit_rows(vectors)
    lab = np.asarray(labels)
    clusters = sorted(set(lab.tolist()))
    if len(clusters) < 2:
        raise ValueError("silhouette needs at least two clusters")
    distance = np.clip(1.0 - data @ data.T, 0.0, 2.0)
    scores = np.zeros(len(lab), dtype=np.float64)
    for i in range(len(lab)):
        own = lab == lab[i]
        if own.sum() <= 1:
            continue
        a = distance[i, own].sum() / (own.sum() - 1)
        b = min(distance[i, lab == c].mean() for c in clusters if c != lab[i])
        denominator = max(a, b)
        scores[i] = 0.0 if denominator == 0 else (b - a) / denominator
    return scores


def silhouette(vectors: np.ndarray, labels: Sequence[int]) -> float:
    return float(silhouette_samples(vectors, labels).mean())


def chosen_k(
    candidates: Mapping[int, float],
    themes: Mapping[int, int] | None = None,
    tolerance: float = K_TIE_TOLERANCE,
    min_themes: int = K_MIN,
) -> int:
    """The declared k rule (protocol section 3, as changed on 2026-11-15): among the candidates
    whose cut leaves at least `min_themes` themes after the singleton merge (all candidates if
    none does), the smallest k within `tolerance` of the best silhouette."""
    eligible = {
        k: s for k, s in candidates.items() if themes is None or themes.get(k, 0) >= min_themes
    } or dict(candidates)
    best = max(eligible.values())
    return min(k for k, s in eligible.items() if s >= best - tolerance)


# -------------------------------------------------------------------------- bootstrap


@dataclass(frozen=True)
class Interval:
    value: float | None  # None when there is nothing to estimate
    low: float | None
    high: float | None
    numerator: float
    denominator: float
    topics: int
    seed: int = SEED
    resamples: int = RESAMPLES


def pooled_rate(
    parts: Sequence[tuple[float, float]],
    *,
    seed: int = SEED,
    resamples: int = RESAMPLES,
) -> Interval:
    """sum(numerators) / sum(denominators), with a topic-level percentile bootstrap."""
    num = np.array([p[0] for p in parts], dtype=float)
    den = np.array([p[1] for p in parts], dtype=float)
    if not parts or den.sum() == 0:
        return Interval(None, None, None, float(num.sum()), float(den.sum()), len(parts), seed)
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, len(parts), size=(resamples, len(parts)))
    sums = den[picks].sum(axis=1)
    keep = sums > 0
    ratios = num[picks].sum(axis=1)[keep] / sums[keep]
    return Interval(
        float(num.sum() / den.sum()),
        float(np.quantile(ratios, 0.025)),
        float(np.quantile(ratios, 0.975)),
        float(num.sum()),
        float(den.sum()),
        len(parts),
        seed,
        resamples,
    )


def mean_interval(
    values: Sequence[float], *, seed: int = SEED, resamples: int = RESAMPLES
) -> Interval:
    """The mean of per-topic values, with a topic-level percentile bootstrap."""
    data = np.array(values, dtype=float)
    if data.size == 0:
        return Interval(None, None, None, 0.0, 0.0, 0, seed, resamples)
    rng = np.random.default_rng(seed)
    means = data[rng.integers(0, data.size, size=(resamples, data.size))].mean(axis=1)
    return Interval(
        float(data.mean()),
        float(np.quantile(means, 0.025)),
        float(np.quantile(means, 0.975)),
        float(data.sum()),
        float(data.size),
        int(data.size),
        seed,
        resamples,
    )


def verdict_upper(interval: Interval, target: float) -> str:
    """Section 12 for an at-most target: confidence on the upper bound, else the point."""
    if interval.value is None:
        return "not measured"
    if interval.high is not None and interval.high <= target:
        return "met (with confidence)"
    return "met (point estimate only)" if interval.value <= target else "missed"


def verdict_lower(interval: Interval, target: float) -> str:
    """Section 12 for an at-least target: confidence on the lower bound, else the point."""
    if interval.value is None:
        return "not measured"
    if interval.low is not None and interval.low >= target:
        return "met (with confidence)"
    return "met (point estimate only)" if interval.value >= target else "missed"
