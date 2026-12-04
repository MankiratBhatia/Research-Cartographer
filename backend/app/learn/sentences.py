"""Split an abstract into sentences with exact offsets, and give each a role by fixed rules.

The learning layer's unit of evidence is one sentence of a stored abstract. Every sentence
keeps its offsets, and `abstract[s.char_start:s.char_end] == s.text` always holds, so a
client can highlight it in the abstract and a reader can check it word for word.

Roles say what a sentence *does*, not whether it is true: a definition ("X is a method
that..."), a motivation ("X emerged to address..."), a mechanism ("encodes", "retrieves"),
a result (a number with an outcome word), a limitation ("struggles", "however"), or other.
The rules are ordered and the first match wins. They only decide where a sentence is shown
in a course, never what it claims; the sentence is always shown verbatim.

`INDEX_VERSION` names the splitter and the rules. Changing either needs a new value, so
stored sentences are indexed again.

Dependency rule: may import only `app.storage.models` (for `SentenceRole`) and the standard
library.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from app.storage.models import SentenceRole

INDEX_VERSION = "split_v1/roles_v1"

# Words that end with a full stop without ending a sentence (compared in lower case).
_ABBREVIATIONS = frozenset(
    {
        "e.g.",
        "i.e.",
        "al.",
        "vs.",
        "cf.",
        "fig.",
        "figs.",
        "eq.",
        "eqs.",
        "sec.",
        "no.",
        "etc.",
        "approx.",
        "resp.",
        "ref.",
        "refs.",
        "inc.",
        "ltd.",
    }
)

# A full stop, question or exclamation mark, any closing quotes or brackets, then space.
_BOUNDARY = re.compile(r"[.!?][\"')\]]*\s+")
# What may start the next sentence: a capital, a digit, or an opening quote or bracket.
_NEXT_START = re.compile(r"[\"'(\[]?[A-Z0-9]")
_WORD_BEFORE = re.compile(r"(\S+)$")


@dataclass(frozen=True)
class Sentence:
    idx: int
    text: str
    char_start: int
    char_end: int
    role: SentenceRole


def abstract_hash(abstract: str) -> str:
    """The fingerprint stored with each sentence; a changed abstract is indexed again."""
    return hashlib.sha256(abstract.encode("utf-8")).hexdigest()


def _is_boundary(text: str, dot: int, after: int) -> bool:
    """`dot` is the punctuation mark's index, `after` the index after the whitespace."""
    if after >= len(text) or not _NEXT_START.match(text, after):
        return False
    if text[dot] != ".":
        return True
    # A bounded look-back keeps splitting linear; every abbreviation is far shorter than 40.
    word = _WORD_BEFORE.search(text, max(0, dot - 40), dot + 1)
    # Opening brackets and quotes are not part of the word: "(Fig. 2)" holds "fig.".
    token = word.group(1).lstrip("\"'([{") if word else ""
    if token.lower() in _ABBREVIATIONS:
        return False
    # A single initial ("J. Smith") or a one-letter label ("Section A. The") is not an end.
    return not re.fullmatch(r"[A-Za-z]\.", token)


def split_sentences(abstract: str) -> list[tuple[int, int]]:
    """Offsets `(start, end)` of each sentence, surrounding whitespace excluded."""
    spans: list[tuple[int, int]] = []
    start = 0
    for match in _BOUNDARY.finditer(abstract):
        dot = match.start()
        if not _is_boundary(abstract, dot, match.end()):
            continue
        end = match.end()
        while end > start and abstract[end - 1].isspace():
            end -= 1
        spans.append((start, end))
        start = match.end()
    spans.append((start, len(abstract)))

    trimmed: list[tuple[int, int]] = []
    for s, e in spans:
        while s < e and abstract[s].isspace():
            s += 1
        while e > s and abstract[e - 1].isspace():
            e -= 1
        if e > s:
            trimmed.append((s, e))
    return trimmed


_DEFINITION = re.compile(
    r"\b(?:is|are) (?:a|an) (?:[\w-]+ ){0,4}?"
    r"(?:approach|method|technique|paradigm|framework|architecture|process|task|family|"
    r"class|form|way|strategy|model)s?\b"
    r"|\breferred to as\b|\bknown as\b|\ba\.k\.a\.|\bdefined as\b|\b(?:is|are) called\b"
    r"|\b(?:is|are) composed of\b|\bconsists? of\b",
    re.IGNORECASE,
)
_LIMITATION = re.compile(
    r"\b(?:limitations?|limited|limits|struggles?|struggling|fails?|failures?|suffers?|"
    r"drawbacks?|shortcomings?|lacks?|lacking|vulnerab\w*|risks?|degrad\w*|bottlenecks?|"
    r"inadequate|challeng\w*|unclear|overlook\w*|hinder\w*|costly|expensive|however)\b"
    r"|\bremains? (?:an )?open\b",
    re.IGNORECASE,
)
_RESULT_WORD = re.compile(
    r"\b(?:outperform\w*|improv\w*|achiev\w*|surpass\w*|gains?|reduc\w*|increas\w*|"
    r"boost\w*|accuracy|scores?|F1|NDCG\S*|recall|precision|exact match)\b",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"\d")
# Intent phrases only: a bare stem such as "augment" would make every sentence that names
# "retrieval-augmented generation" a motivation.
_MOTIVATION = re.compile(
    r"\bto (?:address|mitigate|overcome|alleviate|tackle|reduce|solve|bridge|enhance|"
    r"improve|enable|augment|ground|keep)\b"
    r"|\b(?:emerged|emerges) as\b|\bpromising\b|\bwidely (?:used|adopted)\b"
    r"|\b(?:has|have) become\b|\b(?:enables|enabling|allows|allowing|helps)\b",
    re.IGNORECASE,
)
_MECHANISM = re.compile(
    r"\b(?:encod|retriev|scor|rank|index|split|chunk|comput|combin|concatenat|fus|"
    r"select|filter|generat|train|embed|match|aggregat|decompos|predict|map|represent)\w*",
    re.IGNORECASE,
)


def sentence_role(text: str) -> SentenceRole:
    """The first rule that matches, in a fixed order."""
    if _DEFINITION.search(text):
        return SentenceRole.DEFINITION
    if _LIMITATION.search(text):
        return SentenceRole.LIMITATION
    if _NUMBER.search(text) and _RESULT_WORD.search(text):
        return SentenceRole.RESULT
    if _MOTIVATION.search(text):
        return SentenceRole.MOTIVATION
    if _MECHANISM.search(text):
        return SentenceRole.MECHANISM
    return SentenceRole.OTHER


def index_abstract(abstract: str) -> list[Sentence]:
    """Every sentence of `abstract`, in order, with its role."""
    return [
        Sentence(
            idx=i, text=abstract[s:e], char_start=s, char_end=e, role=sentence_role(abstract[s:e])
        )
        for i, (s, e) in enumerate(split_sentences(abstract))
    ]
