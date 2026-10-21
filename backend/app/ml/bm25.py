"""Lexical relevance: a small BM25 implementation over the candidate pool (plan §8.4).

BM25 exists to catch exact-term matches (model names, datasets, acronyms) that dense
embeddings smear. It is written here rather than imported for two reasons: the pool is
~150 documents, so a dependency buys nothing, and it lets us pick a non-negative IDF.

The classic Robertson IDF, `log((N - n + 0.5) / (n + 0.5))`, goes *negative* for a term
found in more than half the documents — exactly the situation inside a pool arXiv has
already keyword-filtered, where the topic word is in nearly every abstract. A negative
weight would make matching the topic word *hurt* a paper. We use the Lucene/BM25+ style
`log(1 + (N - n + 0.5) / (n + 0.5))` instead, which is always >= 0: a ubiquitous term
simply contributes almost nothing.

Dependency rule: no application imports.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence

import numpy as np

# Alphanumeric runs, with hyphen-joined runs captured whole ("retrieval-augmented").
_TOKEN = re.compile(r"[^\W_]+(?:-[^\W_]+)*")

_STOPWORDS = frozenset(
    {
        "a",
        "about",
        "above",
        "after",
        "again",
        "against",
        "all",
        "also",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "based",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "few",
        "for",
        "from",
        "further",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "him",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "itself",
        "just",
        "me",
        "more",
        "most",
        "my",
        "no",
        "nor",
        "not",
        "of",
        "off",
        "on",
        "once",
        "only",
        "or",
        "other",
        "our",
        "ours",
        "out",
        "over",
        "own",
        "same",
        "she",
        "should",
        "so",
        "some",
        "such",
        "than",
        "that",
        "the",
        "their",
        "theirs",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "to",
        "too",
        "under",
        "until",
        "up",
        "use",
        "used",
        "using",
        "very",
        "via",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "yours",
    }
)


def tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokens with stopwords removed.

    A hyphenated term is kept both joined and split, so a query for either spelling
    matches: `retrieval-augmented` -> `retrieval-augmented`, `retrieval`, `augmented`.
    """
    folded = unicodedata.normalize("NFKC", text).casefold()
    tokens: list[str] = []
    for match in _TOKEN.findall(folded):
        parts = match.split("-")
        pieces = [match, *parts] if len(parts) > 1 else [match]
        tokens.extend(p for p in pieces if p not in _STOPWORDS)
    return tokens


class BM25:
    """BM25 scores of every document in a fixed corpus against a query."""

    def __init__(self, documents: Sequence[str], k1: float = 1.5, b: float = 0.75) -> None:
        if k1 < 0 or not 0.0 <= b <= 1.0:
            raise ValueError("k1 must be >= 0 and b must be in [0, 1]")
        self._k1 = k1
        self._b = b
        self._tfs = [Counter(tokenize(doc)) for doc in documents]
        self._lengths = np.array([sum(tf.values()) for tf in self._tfs], dtype=np.float64)
        self._avg_len = float(self._lengths.mean()) if len(self._tfs) else 0.0
        self._df: Counter[str] = Counter()
        for tf in self._tfs:
            self._df.update(tf.keys())

    def __len__(self) -> int:
        return len(self._tfs)

    def idf(self, term: str) -> float:
        n = self._df.get(term, 0)
        return math.log(1.0 + (len(self) - n + 0.5) / (n + 0.5))

    def scores(self, queries: Sequence[str]) -> np.ndarray:
        """One BM25 score per document for the union of the tokens of all `queries`.

        Pass the topic plus its aliases. Tokens are de-duplicated, so a word repeated
        across aliases is not counted twice.
        """
        out = np.zeros(len(self), dtype=np.float64)
        if not len(self):
            return out
        terms = list(dict.fromkeys(t for q in queries for t in tokenize(q)))
        for term in terms:
            if term not in self._df:
                continue
            idf = self.idf(term)
            for i, tf in enumerate(self._tfs):
                freq = tf.get(term, 0)
                if not freq:
                    continue
                norm = 1.0 - self._b + self._b * (self._lengths[i] / (self._avg_len or 1.0))
                out[i] += idf * freq * (self._k1 + 1.0) / (freq + self._k1 * norm)
        return out
