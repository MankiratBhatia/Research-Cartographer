"""String normalisation of concept labels (plan section 11.2, step 1).

`normalise_label` turns a raw extracted label ("Dense Retrievals", "dense-retrieval")
into the `label_norm` key that concepts are matched on exactly. The steps, in order:

1. `prepare`: NFKC; unicode dashes, quotes, asterisks and sharps unified to ASCII;
   whitespace collapsed.
2. `split_parenthetical`: a trailing short form such as "(ADMM)" is set aside, so
   "alternating direction method of multipliers (ADMM)" and the bare long form share
   a norm. The short form is returned to the caller (the alias stage registers it).
3. `fold_case`: lowercase, repeated with NFKC to a fixed point.
4. Apostrophes: a possessive "'s" is removed ("Hardie's method" -> "hardie method"),
   then every remaining apostrophe is deleted, joining the word ("don't" -> "dont").
5. `tokenise`: the symbol rule. Meaning-bearing characters are kept, every other
   character is a separator:
   - letters and digits of any script (so "β", "π" and "GPT-4o"'s "4o" survive);
   - a decimal point between two digits ("GPT-3.5" -> "gpt 3.5");
   - a run of "*", "+" or "#" that ends a word ("C*-RASP" -> "c* rasp", "C++",
     "C#", "Q*", "A*"). Inside a word ("BERT+CRF") the run is a separator.
   Hyphens, slashes, brackets, underscores, "@", "&", quotes and the rest separate,
   so "dense-retrieval" == "dense retrieval" and "GPT-4" ("gpt 4") stays apart from
   "GPT-4o" ("gpt 4o"), "C-RASP" ("c rasp") from "C*-RASP" ("c* rasp").
6. `strip_leading_articles`: "a", "an", "the" are dropped from the front, never the
   last remaining token.
7. `singularise`: the trailing token only, conservatively (see its docstring).
8. Tokens are joined with single spaces.

The result is idempotent (`normalise_label(normalise_label(x)) == normalise_label(x)`),
deterministic and case-insensitive. Empty or punctuation-only input gives "" (the caller
drops it); nothing here raises on any string.

Deliberately not done here: acronym expansion and synonyms (the alias table, step 2 of
section 11.2), near-duplicate merging such as word-order variants (embedding merge, step
3), irregular plurals ("matrices" stays), and joining split forms ("k-means" is "k
means", never "kmeans"; "3-D" is "3 d", never "3d").

Dependency rule: pure functions, standard library only; no application imports, no
I/O, no embedder, no database and no LLM.
"""

from __future__ import annotations

import re
import unicodedata

_WHITESPACE = re.compile(r"\s+")

# Step 1: characters unified before anything else. NFKC already maps the fullwidth
# forms ("－", "＊", "＃", "＋", "（"); these are the ones it leaves alone.
_UNIFY = str.maketrans(
    {
        **dict.fromkeys("‐‑‒–—―⁃−﹘﹣", "-"),
        **dict.fromkeys("‘’‚‛′´`", "'"),
        **dict.fromkeys("“”„‟″«»", '"'),
        **dict.fromkeys("∗⁎✱٭", "*"),
        "♯": "#",
    }
)

# Step 2: a trailing short form. Preceded by whitespace, 2-10 characters with no
# whitespace or nested brackets, at least two letters (so "(3D)", "(v2)" and "(L1)" stay
# part of the label).
_TRAILING_PAREN = re.compile(r"^(?P<base>.*\S)\s+\((?P<short>[^()\s]{2,10})\)$")
_MIN_SHORT_LETTERS = 2

# Step 4: possessive "'s" directly after a letter or digit, ending the word.
_POSSESSIVE = re.compile(r"(?<=[^\W_])'s(?![^\W_])")

# Step 5: a word is a run of letters/digits (any script; "_" excluded), with decimal
# points kept only between two digits, optionally ended by a run of "*", "+" or "#"
# that is not followed by another letter or digit.
_TOKEN = re.compile(r"(?:[^\W_]|(?<=\d)\.(?=\d))+(?:[*+#]+(?![^\W_]))?")

_ARTICLES = frozenset({"a", "an", "the"})

# Step 7 data. Singular words that end in "s" and are not caught by a suffix rule.
_INVARIANT = frozenset(
    {
        "alias",
        "atlas",
        "bayes",
        "bias",
        "canvas",
        "chaos",
        "cosmos",
        "diabetes",
        "ethos",
        "gas",
        "herpes",
        "kudos",
        "lens",
        "means",
        "measles",
        "mumps",
        "news",
        "pancreas",
        "pathos",
        "rabies",
        "scabies",
        "series",
        "species",
    }
)
# Suffixes of singular words: "loss", "class", "process", "robustness"; "corpus",
# "focus", "consensus", "continuous"; "analysis", "basis"; "physics", "dynamics".
_SINGULAR_SUFFIXES = ("ss", "us", "is", "ics")
# Irregular (Latin/Greek) plurals: left exactly as they are, never "matrice".
_IRREGULAR = frozenset(
    {
        "apices",
        "appendices",
        "axes",
        "cortices",
        "crises",
        "diagnoses",
        "indices",
        "matrices",
        "prognoses",
        "simplices",
        "vertices",
        "vortices",
    }
)
_IRREGULAR_SUFFIXES = ("yses", "eses")  # analyses, hypotheses, syntheses, theses
# Singulars in "-us"/"-s" whose plural adds "es": "focuses" -> "focus".
_ES_STEMS = frozenset(
    {
        "alias",
        "atlas",
        "bias",
        "bonus",
        "bus",
        "campus",
        "canvas",
        "census",
        "consensus",
        "corpus",
        "focus",
        "gas",
        "lens",
        "nexus",
        "status",
        "virus",
    }
)
# "-ies" words whose singular ends in "ie", not "y".
_IE_PLURALS = frozenset({"calories", "cookies", "movies", "rookies", "selfies", "zombies"})
# "-ches" words whose singular ends in "che".
_CHE_PLURALS = frozenset({"cliches", "niches", "psyches"})
_MIN_SINGULARISE_LEN = 4


def prepare(label: str) -> str:
    """Step 1: NFKC, unify unicode dashes/quotes/asterisks/sharps, collapse whitespace."""
    text = unicodedata.normalize("NFKC", label).translate(_UNIFY)
    return _WHITESPACE.sub(" ", text).strip()


def split_parenthetical(label: str) -> tuple[str, str | None]:
    """Split a trailing short form off a label: `(base, short)` or `(label, None)`.

    The rule: the prepared label ends with a single parenthetical that is preceded by
    whitespace, holds 2-10 characters with no whitespace and no nested brackets, and
    contains at least two letters; the text before it must be non-empty. Both parts
    come back prepared (step 1) with their original case, so
    "Fusion-Guided Inception Network (FGIN)" gives
    ("Fusion-Guided Inception Network", "FGIN").

    The short form is only a candidate: it is not checked to be an initialism of the
    base ("X (ours)" also splits), so the caller decides whether to register it as an
    alias. Anything else ("(3D)", "(v2)", a parenthetical mid-label) is left in place.
    """
    text = prepare(label)
    match = _TRAILING_PAREN.match(text)
    if match is None:
        return text, None
    short = match.group("short")
    if sum(ch.isalpha() for ch in short) < _MIN_SHORT_LETTERS:
        return text, None
    return match.group("base"), short


def fold_case(text: str) -> str:
    """Step 3: lowercase, re-applying NFKC until stable (lowercasing can denormalise)."""
    for _ in range(4):
        folded = unicodedata.normalize("NFKC", text.lower())
        if folded == text:
            break
        text = folded
    return text


def drop_apostrophes(text: str) -> str:
    """Step 4: remove a possessive "'s", then delete every remaining apostrophe."""
    return _POSSESSIVE.sub("", text).replace("'", "")


def tokenise(text: str) -> list[str]:
    """Step 5: the meaning-bearing tokens of `text` (see the module docstring)."""
    return _TOKEN.findall(text)


def strip_leading_articles(tokens: list[str]) -> list[str]:
    """Step 6: drop leading "a"/"an"/"the", always keeping at least one token."""
    start = 0
    while start < len(tokens) - 1 and tokens[start] in _ARTICLES:
        start += 1
    return tokens[start:]


def singularise(word: str) -> str:
    """Step 7: conservative singular of one lowercase word; unchanged when unsure.

    Only plain ASCII-letter words of at least 4 characters are touched, and only by
    these rules, first match wins:

    - unchanged: invariant words ("bias", "lens", "series", "means", "bayes"), words
      ending "ss", "us", "is", "ics" ("loss", "corpus", "analysis", "physics"), and
      irregular plurals ("matrices", "indices", "axes", "analyses", "hypotheses");
    - "-ies" -> "-y" ("policies" -> "policy"), except the listed "-ie" words
      ("movies" -> "movie") and 4-letter words ("ties" -> "tie");
    - "-es" -> drop "es" after a listed stem ("biases" -> "bias", "focuses" -> "focus"),
      after "ss", "x", "sh" ("processes", "boxes", "meshes"), and after "ch" unless the
      singular ends "che" ("approaches" -> "approach", "caches" -> "cache");
    - otherwise drop the final "s" ("retrievals", "transformers", "LLMs", "devices").

    Words are never upper-case here: case is folded first, which is what keeps
    `normalise_label` idempotent. An all-caps acronym ending in S is therefore treated
    like any other word ("DARTS" -> "dart"); the short-word guard protects "NAS", "GPS".
    """
    if len(word) < _MIN_SINGULARISE_LEN or not (word.isascii() and word.isalpha()):
        return word
    if word in _INVARIANT or word in _IRREGULAR:
        return word
    if word.endswith(_SINGULAR_SUFFIXES) or word.endswith(_IRREGULAR_SUFFIXES):
        return word
    if not word.endswith("s"):
        return word
    if word.endswith("ies"):
        if len(word) == _MIN_SINGULARISE_LEN or word in _IE_PLURALS:
            return word[:-1]
        return word[:-3] + "y"
    if word.endswith("es"):
        stem = word[:-2]
        if stem in _ES_STEMS or stem.endswith(("ss", "x", "sh")):
            return stem
        if stem.endswith("ch"):
            return word[:-1] if _is_che_plural(word) else stem
    return word[:-1]


def _is_che_plural(word: str) -> bool:
    """True for "-ches" plurals of "-che" words: "caches", "headaches", "niches".

    "-aches" is "-ache" + s unless the "a" follows "e" or "o" ("reaches", "approaches").
    """
    if word in _CHE_PLURALS:
        return True
    return word.endswith("aches") and (len(word) == 5 or word[-6] not in "eo")


def normalise_label(label: str) -> str:
    """The `label_norm` of a concept label; "" when nothing meaning-bearing is left.

    A trailing short form is dropped first, so "X (ADMM)" and "X" share a norm; use
    `split_parenthetical` to recover the short form.
    """
    base, _short = split_parenthetical(label)
    tokens = tokenise(drop_apostrophes(fold_case(base)))
    if not tokens:
        return ""
    tokens = strip_leading_articles(tokens)
    tokens[-1] = singularise(tokens[-1])
    return " ".join(tokens)
