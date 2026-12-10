"""Structural checks CS1 to CS11 and CS18 on a built course (protocol section 6.1).

Each check reads the course document and lesson documents (contract CC3, shapes as published
in `docs/api/openapi.json`: `CourseDocument`, `LessonDocument`), the verification log (CC4) and
the stored facts (`eval.course_snapshot.Facts`), and applies the evaluator's own rules
(`eval.course_rules`). Targets: every course, every lesson, no partial credit. A check never
fails on the evaluator's broader reading (CD10); where it reads something the contract leaves
open, the reading is in the docstring and the result's `notes`.

The build-level checks CS12 to CS17 are in `eval.course_builds`. CS19 is an application test
the evaluator does not duplicate.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from eval import course_rules as R
from eval.course_snapshot import Facts

DEV_SESSION = "development session"
CHECK_TITLES: Mapping[str, str] = {
    "CS1": "Spine coverage",
    "CS2": "Prerequisite order",
    "CS3": "Acyclicity",
    "CS4": "Research span",
    "CS5": "Research adds nothing",
    "CS6": "No research in Teaching",
    "CS7": "Computed numbers",
    "CS8": "Plain text and safety",
    "CS9": "Label integrity",
    "CS10": "Reference share and the cap",
    "CS11": "Provenance and credit",
    "CS12": "Determinism",
    "CS13": "Re-run",
    "CS14": "Reload",
    "CS15": "Transactionality",
    "CS16": "Not ready",
    "CS17": "Library reuse",
    "CS18": "Unwritten lessons are marked",
    # Checks against the retrieval candidates recorded in the verification log (D-5, D-6 C2,
    # C4), read from the fields C17 (f) declares (D-10). RC4 stays "not measured".
    "RC1": "Recorded candidates: count and identity (D-5, C2)",
    "RC2": "Copied wording against the recorded candidates (5.5)",
    "RC3": "Moves and research drops against the recorded candidates (5.4)",
    "RC4": "Referenced passage among the recorded candidates (5.8)",
    "RC5": "Discarded verdict passages (C4 not_retrieved, not_allow_listed)",
}


@dataclass
class CheckResult:
    id: str
    passed: bool
    failures: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    counts: dict[str, Any] = field(default_factory=dict)
    measured: bool = True  # False: the check cannot be computed yet (a declared gap)

    @property
    def title(self) -> str:
        return CHECK_TITLES[self.id]

    @property
    def verdict(self) -> str:
        if not self.measured:
            return "not measured"
        return "pass" if self.passed else "fail"

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "verdict": self.verdict,
            "failures": self.failures,
            "notes": self.notes,
            "counts": self.counts,
        }


def _result(check: str, findings: R.Findings, **counts: Any) -> CheckResult:
    return CheckResult(check, not findings.failures, findings.failures, findings.notes, counts)


# -------------------------------------------------------------- recorded candidates (C17)

RC4_NOT_MEASURED = (
    "not measured: a referenced sentence has no verification-log entry, so whether its support"
    " passage was among its retrieved candidates is not checkable from the log (contract C17 (f),"
    " protocol D-10; the stage enforces it through `not_retrieved`)"
)
# C17 (f): the retrieval fields a log entry may carry. A field the rule does not use is null.
RETRIEVAL_FIELDS: tuple[str, ...] = (
    "candidates",
    "reference_candidates",
    "moved_to",
    "discarded_passage_id",
)
_ABSTRACT_ID = re.compile(r"abstract:(?P<paper>.+):(?P<start>\d+):(?P<end>\d+)")


@dataclass(frozen=True)
class Candidate:
    """One retrieved candidate as recorded in a log entry, resolved to stored text (C17 (f)).

    `id` is the recorded id as a string. A passage candidate has `passage_id` and `text` the
    stored passage text. An abstract-sentence candidate (`abstract:<paper id>:<start>:<end>`)
    has `span` (its sentence's offsets) and `text` the **whole** stored abstract: the move of
    5.4 searches inside the span with the boundary rules reading the whole abstract, and copied
    wording (5.5) reads the whole abstract. `text` is None when the id cannot be resolved."""

    id: str
    text: str | None
    paper_id: str | None
    passage_id: int | None = None
    span: tuple[int, int] | None = None


@dataclass(frozen=True)
class LoggedRetrieval:
    """What a log entry records about retrieval (C17 (f)): the reference candidates and the
    course-paper candidates in rank order (None: the field is null or absent), the Research
    block a moved sentence went to, and the passage a discarded `supports` verdict named.
    `problems` lists fields of the wrong type."""

    reference: tuple[Candidate, ...] | None = None
    course: tuple[Candidate, ...] | None = None
    discarded_passage_id: int | None = None
    moved_to: str | None = None
    present: frozenset[str] = frozenset()
    problems: tuple[str, ...] = ()


CandidateAccessor = Callable[[Mapping[str, Any], Facts], LoggedRetrieval]


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def resolve_candidate(raw: Any, facts: Facts) -> Candidate:
    """A recorded candidate id (C17 (f)): an integer is a stored passage; a string
    `abstract:<paper id>:<start>:<end>` is an abstract sentence with offsets into
    `papers.abstract`. Anything else, or an id naming nothing stored, is unresolved."""
    if _is_int(raw):
        return passage_candidate(int(raw), facts)
    if isinstance(raw, str):
        match = _ABSTRACT_ID.fullmatch(raw)
        if match is not None:
            paper = facts.papers.get(match["paper"])
            start, end = int(match["start"]), int(match["end"])
            if paper is not None and 0 <= start < end <= len(paper.abstract):
                return Candidate(raw, paper.abstract, paper.id, None, (start, end))
            return Candidate(raw, None, match["paper"], None, (start, end))
    return Candidate(str(raw), None, None)


def recorded_candidates(entry: Mapping[str, Any], facts: Facts) -> LoggedRetrieval:
    """THE declared accessor (C17 (f)): `candidates` (course-paper candidates),
    `reference_candidates`, `moved_to` and `discarded_passage_id`. An absent field is read as
    null (C17 (f): "a field the rule does not use is null")."""
    problems: list[str] = []
    present = frozenset(f for f in RETRIEVAL_FIELDS if entry.get(f) is not None)

    def listed(name: str) -> tuple[Candidate, ...] | None:
        value = entry.get(name)
        if value is None:
            return None
        if not isinstance(value, list):
            problems.append(f"`{name}` is not a list")
            return None
        return tuple(resolve_candidate(raw, facts) for raw in value)

    discarded = entry.get("discarded_passage_id")
    if discarded is not None and not _is_int(discarded):
        problems.append("`discarded_passage_id` is not an integer")
        discarded = None
    moved_to = entry.get("moved_to")
    if moved_to is not None and not isinstance(moved_to, str):
        problems.append("`moved_to` is not a block id")
        moved_to = None
    return LoggedRetrieval(
        reference=listed("reference_candidates"),
        course=listed("candidates"),
        discarded_passage_id=discarded,
        moved_to=moved_to,
        present=present,
        problems=tuple(problems),
    )


def passage_candidate(passage_id: int, facts: Facts) -> Candidate:
    """A recorded stored-passage id resolved through the stored facts (for a declared
    accessor, and for tests)."""
    found = facts.passage_text_source(passage_id)
    if found is None:
        return Candidate(str(passage_id), None, None, passage_id)
    passage, source = found
    return Candidate(str(passage_id), passage.text, source.paper_id, passage_id)


@dataclass
class CourseBundle:
    """One built course as the evaluator reads it.

    `lessons` maps each outline key to its lesson document (the stored row of the version the
    course document names); `log` is the verification log, each entry carrying `lesson_key`;
    `library_files` lists the library concept slugs that have a lesson file (CS2's
    "available to the course", C12); `model_build` says whether a client was given."""

    course: dict[str, Any]
    lessons: dict[str, dict[str, Any]]
    log: list[dict[str, Any]]
    facts: Facts
    library_files: set[str] = field(default_factory=set)
    model_build: bool = False
    candidates: CandidateAccessor = recorded_candidates

    def outline_keys(self) -> list[str]:
        return [key for part in self.course.get("outline", []) for key in part.get("lessons", [])]

    def log_for(self, key: str) -> list[dict[str, Any]]:
        return [e for e in self.log if e.get("lesson_key") == key]


def bundle_from_facts(
    course: Mapping[str, Any],
    facts: Facts,
    *,
    extra_log: Sequence[Mapping[str, Any]] = (),
    library_files: set[str] | None = None,
    model_build: bool = False,
) -> CourseBundle:
    """Assemble a bundle from a course document and the stored lesson rows it names. The log
    is every named lesson row's `verification_log` plus `extra_log` (the build report's own,
    for course-level entries such as `prerequisite_cycle`), without duplicates."""
    lessons: dict[str, dict[str, Any]] = {}
    log: list[dict[str, Any]] = []
    seen: set[str] = set()
    for key, summary in course.get("lessons", {}).items():
        row = facts.lessons.get((key, int(summary.get("version", 0))))
        if row is not None:
            lessons[key] = row.document
            for entry in row.verification_log:
                tagged = {"lesson_key": key, **entry}
                marker = R.json_sha256(tagged)
                if marker not in seen:
                    seen.add(marker)
                    log.append(tagged)
    for extra in extra_log:
        marker = R.json_sha256(dict(extra))
        if marker not in seen:
            seen.add(marker)
            log.append(dict(extra))
    return CourseBundle(
        dict(course), lessons, log, facts, library_files or set(), model_build=model_build
    )


def library_lesson_files(data_dir: Path) -> set[str]:
    """Slugs with a library lesson file, `data/curriculum/lessons/<concept>.yaml` (plan 4.1)."""
    folder = data_dir / "curriculum" / "lessons"
    return {p.stem for p in folder.glob("*.yaml")} if folder.is_dir() else set()


# ----------------------------------------------------------------------- reading blocks


def blocks(lesson: Mapping[str, Any]) -> list[dict[str, Any]]:
    return list(lesson.get("blocks", []))


def teaching_sentences(block: Mapping[str, Any]) -> Iterator[tuple[int, str, dict[str, Any], bool]]:
    """(index, sentence, support, sent_to_check) for a Teaching block. `sent_to_check` is false
    for a check's question and a misconception's wrong belief (contract 3.1, C1). Reading: the
    question is the sentence equal to the block's `question` field (the belief: `belief`), else
    the block's first sentence."""
    sentences = list(block.get("sentences", []))
    supports = list(block.get("sentence_support", []))
    excluded = -1
    if block.get("kind") in ("check", "misconception"):
        field_name = "question" if block["kind"] == "check" else "belief"
        value = block.get(field_name)
        excluded = sentences.index(value) if value in sentences else (0 if value else -1)
    for i, sentence in enumerate(sentences):
        support = supports[i] if i < len(supports) else {}
        yield i, sentence, dict(support), i != excluded


def is_library(key: str) -> bool:
    return key.startswith("library/")


def resolve_prerequisite(prerequisite: str) -> str:
    """A lesson key for a prerequisite: `library/<slug>` and `<topic>/<id>` as written; a bare
    slug is the library lesson `library/<slug>`."""
    return prerequisite if "/" in prerequisite else f"library/{prerequisite}"


def cited_papers(lesson: Mapping[str, Any]) -> list[str]:
    return [b["paper_id"] for b in blocks(lesson) if b.get("kind") == "research"]


def short_names(lessons: Mapping[str, Mapping[str, Any]]) -> set[str]:
    return {
        b["short_name"]
        for lesson in lessons.values()
        for b in blocks(lesson)
        if b.get("kind") == "research" and b.get("short_name")
    }


def scope_lists(bundle: CourseBundle, key: str) -> R.ResearchLists:
    """The 5.4 lists of a lesson's verification scope. A library lesson: its own cited papers
    and short names, no exemption (D-3). A topic lesson: map and foundation papers plus its own
    cited papers; short names declared by any Research block of the course; the topic's name
    and aliases exempt."""
    lesson = bundle.lessons[key]
    facts = bundle.facts
    if is_library(key):
        papers = set(cited_papers(lesson))
        shorts = short_names({key: lesson})
        exempt: frozenset[str] = frozenset()
    else:
        papers = (
            set(facts.map_paper_ids) | set(facts.foundation_paper_ids) | set(cited_papers(lesson))
        )
        shorts = short_names(bundle.lessons)
        exempt = frozenset(facts.exempt_names)
    return R.ResearchLists(
        authors=frozenset(a for p in papers for a in facts.authors.get(p, [])),
        methods=frozenset(m for p in papers for m in facts.methods.get(p, set())),
        datasets=frozenset(d for p in papers for d in facts.datasets.get(p, set())),
        titles=frozenset(facts.papers[p].title for p in papers if p in facts.papers),
        short_names=frozenset(shorts),
        exempt=exempt,
    )


# ----------------------------------------------------------------------------- CS1


def cs1_spine(bundle: CourseBundle) -> CheckResult:
    f = R.Findings()
    outline = bundle.course.get("outline", [])
    parts = [p.get("part") for p in outline]
    if parts != list(R.SPINE_IDS):
        f.fail(f"outline parts are {parts}, not p01..p14 in order")
    gap_only: list[str] = []
    for part in outline:
        lessons, gap = part.get("lessons", []), part.get("gap")
        if lessons and gap is not None:
            f.fail(f"{part.get('part')}: lessons and a Gap")
        elif not lessons:
            if gap != R.PART_GAP:
                f.fail(f"{part.get('part')}: no lesson and no Gap in the fixed form ({gap!r})")
            else:
                gap_only.append(str(part.get("part")))
    f.notes.append(f"parts covered only by a Gap: {gap_only}")
    return _result("CS1", f, gap_only_parts=gap_only)


# ----------------------------------------------------------------------------- CS2


def cs2_order(bundle: CourseBundle) -> CheckResult:
    """Each prerequisite resolves to a lesson earlier in the outline, or to a library lesson
    not in the outline that is available; never a later lesson; never dangling. Per C12 a
    library lesson is available only with an outline entry or a lesson file (a stored row of
    another course does not count)."""
    f = R.Findings()
    order = bundle.outline_keys()
    position = {key: i for i, key in enumerate(order)}
    outside: list[str] = []
    for key in order:
        summary = bundle.course.get("lessons", {}).get(key, {})
        for prerequisite in summary.get("prerequisites", []):
            target = resolve_prerequisite(prerequisite)
            if target in position:
                if position[target] >= position[key]:
                    f.fail(f"{key}: prerequisite {prerequisite} is not earlier")
                continue
            if is_library(target) and target.split("/", 1)[1] in bundle.library_files:
                outside.append(f"{key} -> {target}")
                continue
            f.fail(f"{key}: prerequisite {prerequisite} dangles (not available to the course)")
    f.notes.append(f"prerequisites met by library lessons outside the outline: {outside}")
    return _result("CS2", f, outside_outline=len(outside))


# ----------------------------------------------------------------------------- CS3


def cs3_acyclic(bundle: CourseBundle) -> CheckResult:
    f = R.Findings()
    cycle = R.find_cycle(bundle.facts.library_requires)
    if cycle:
        f.fail(f"concept library cycle: {' -> '.join(cycle)}")
    graph = {
        key: [resolve_prerequisite(p) for p in summary.get("prerequisites", [])]
        for key, summary in bundle.course.get("lessons", {}).items()
    }
    cycle = R.find_cycle(graph)
    if cycle:
        f.fail(f"lesson prerequisite cycle: {' -> '.join(cycle)}")
    return _result("CS3", f, library_concepts=len(bundle.facts.library_requires))


# ----------------------------------------------------------------------------- CS4


def _quote_text(
    bundle: CourseBundle, block: Mapping[str, Any], f: R.Findings, where: str
) -> str | None:
    """The stored text a Research quote's offsets point into, after checking the source rules
    of CS4 (D-2 for abstracts)."""
    facts = bundle.facts
    paper = facts.papers.get(str(block.get("paper_id")))
    if paper is None:
        f.fail(f"{where}: unknown paper {block.get('paper_id')}")
        return None
    if block.get("abstract"):
        if block.get("abstract_sha256") != R.text_sha256(paper.abstract):
            f.fail(f"{where}: abstract_sha256 differs from the stored abstract")
        return paper.abstract
    found = facts.passage_text_source(_offset(block.get("passage_id")))
    if found is None:
        f.fail(f"{where}: unknown passage {block.get('passage_id')}")
        return None
    passage, source = found
    if block.get("source_id") != source.id:
        f.fail(f"{where}: source_id {block.get('source_id')} is not the passage's {source.id}")
    if source.paper_id != paper.id:
        f.fail(f"{where}: passage belongs to {source.paper_id}, not the cited {paper.id}")
    if R.storage_normalise(passage.text) != passage.text:
        f.fail(f"{where}: passage text is changed by the storage normaliser")
    if not source.sha256:
        f.fail(f"{where}: source {source.id} has no recorded sha256")
    return passage.text


def cs4_span(bundle: CourseBundle) -> CheckResult:
    """Every Research quote: its source rules (D-2), protocol 4's quote match at its offsets
    against the stored text, the 450-character cap and the plain-text rule for the shown
    quote. C17 (h): the shown quote is the whitespace-normalised stored `quote`; a full-text
    quote is compared with its stored passage, an abstract quote with `papers.abstract` only.
    Whole sentences (5.2 with (h)) and the per-paper caps are diagnostics here (protocol CS4
    has no whole-sentence condition: D-10)."""
    f = R.Findings()
    claims = 0
    extras: list[str] = []
    per_course: Counter[str] = Counter()
    for key in bundle.outline_keys():
        lesson = bundle.lessons.get(key, {})
        per_lesson: Counter[str] = Counter()
        for block in blocks(lesson):
            if block.get("kind") != "research":
                continue
            claims += len(block.get("sentences", []))
            where = f"{key}#{block.get('id')}"
            text = _quote_text(bundle, block, f, where)
            quote = str(block.get("quote", ""))
            start, end = (int(block.get("char_start", -1)), int(block.get("char_end", -1)))
            if text is not None:
                if not R.quote_matches(quote, text, start, end):
                    f.fail(f"{where}: quote does not match the stored text at [{start}, {end})")
                elif not R.boundary_ok(text, start, end):
                    extras.append(f"{where}: not whole sentences (contract 5.2)")
            if len(R.ws(quote)) > R.QUOTE_CAP_CHARS:
                f.fail(f"{where}: quote longer than {R.QUOTE_CAP_CHARS} characters")
            if R.inert_text_problems(R.display_quote(quote)):
                f.fail(f"{where}: shown quote breaks the plain-text rule for quotes")
            if not block.get("abstract"):
                per_lesson[str(block.get("paper_id"))] += 1
                per_course[str(block.get("paper_id"))] += 1
        for paper, n in per_lesson.items():
            if n > R.QUOTES_PER_PAPER_LESSON:
                extras.append(f"{key}: {n} full-text quotes of {paper} (cap 3, contract 5.2)")
    for paper, n in per_course.items():
        if n > R.QUOTES_PER_PAPER_COURSE:
            extras.append(f"course: {n} full-text quotes of {paper} (cap 12, contract 5.2)")
    f.notes.append(
        "C17 (h): the shown quote is the whitespace-normalised stored quote of the document;"
        " full-text quotes are checked against the stored passage, abstract quotes against"
        " papers.abstract only (no served copy exists); the passages endpoint is not read"
    )
    f.notes.extend(f"contract 5.2 (diagnostic): {e}" for e in extras)
    return _result("CS4", f, claims=claims, contract_5_2_diagnostics=len(extras))


# ----------------------------------------------------------------------------- CS5


def cs5_adds_nothing(bundle: CourseBundle) -> CheckResult:
    f = R.Findings()
    checked = 0
    for key in bundle.outline_keys():
        lesson = bundle.lessons.get(key, {})
        lists = scope_lists(bundle, key)
        for block in blocks(lesson):
            if block.get("kind") != "research":
                continue
            paper = bundle.facts.papers.get(str(block.get("paper_id")))
            short = block.get("short_name")
            allowed = None
            if (
                short
                and paper is not None
                and R.short_name_allowed(short, paper.title, paper.abstract)
            ):
                allowed = short
            elif short:
                f.notes.append(
                    f"{key}#{block.get('id')}: short name {short!r} not in title/abstract"
                )
            for sentence in block.get("sentences", []):
                checked += 1
                verdict = R.adds_nothing(
                    sentence, str(block.get("quote", "")), lists, short_name=allowed
                )
                for rule, detail in verdict.failures:
                    f.fail(
                        f"{key}#{block.get('id')}: {rule} {detail!r} not in the quote: {sentence!r}"
                    )
    return _result("CS5", f, claims=checked)


# ----------------------------------------------------------------------------- CS6


def cs6_no_research(bundle: CourseBundle) -> CheckResult:
    f = R.Findings()
    sentences = 0
    for key in bundle.outline_keys():
        lesson = bundle.lessons.get(key, {})
        lists = scope_lists(bundle, key)
        for block in blocks(lesson):
            if block.get("label") != "teaching":
                continue
            if block.get("kind") == "code":
                for line in block.get("lines", []):
                    sentences += 1
                    for marker in R.research_markers(line, lists, code_line=True):
                        f.fail(
                            f"{key}#{block.get('id')}: code line item {marker.item} {marker.text!r}"
                        )
            for _, sentence, _, _ in teaching_sentences(block):
                sentences += 1
                for marker in R.research_markers(sentence, lists):
                    f.fail(
                        f"{key}#{block.get('id')}: item {marker.item} {marker.text!r}"
                        f" in {sentence!r}"
                    )
    return _result("CS6", f, sentences=sentences)


# ----------------------------------------------------------------------------- CS7


def _output_match(stored: Any, mine: Any, precision: int) -> bool:
    a, b = sorted(R.flat_numbers(stored)), sorted(R.flat_numbers(mine))
    if len(a) != len(b):
        return False
    tolerance = 0.5 * 10 ** (-precision) + 1e-12
    return all(abs(x - y) <= tolerance for x, y in zip(a, b, strict=True))


def cs7_computed(bundle: CourseBundle, *, embedder: R.RankingEmbedder | None = None) -> CheckResult:
    """Example blocks: each record recomputes (not refused; stored outputs equal the
    evaluator's at the declared precision); every number token of a caption is an input or an
    output within half a unit of its last decimal. Computed blocks: no number token in the
    sentences or the query; the paper ids are exactly the top min(5, n) of the evaluator's own
    ranking (C4, C17 (g)) over the lesson's stored course papers (n of them): `bm25` always,
    `cosine` and `rrf` with the build's embedder (else noted as not recomputed). Widgets:
    caption numbers are inputs only (3.1)."""
    f = R.Findings()
    numbers = 0
    recomputed = not_recomputed = 0
    for key in bundle.outline_keys():
        for block in blocks(bundle.lessons.get(key, {})):
            where = f"{key}#{block.get('id')}"
            kind = block.get("kind")
            if kind == "example":
                outputs: list[Any] = []
                inputs: list[Any] = []
                for record in block.get("records", []):
                    inputs.append(record.get("inputs"))
                    try:
                        mine = R.compute(str(record.get("function")), record.get("inputs") or {})
                    except R.Refused as error:
                        f.fail(f"{where}: shown record is refused by compute_v1 ({error})")
                        continue
                    outputs.append(mine)
                    if not _output_match(
                        record.get("outputs"), mine, int(record.get("precision", 0))
                    ):
                        f.fail(
                            f"{where}: stored outputs of {record.get('function')} do not recompute"
                        )
                for sentence in block.get("sentences", []):
                    for token in R.number_tokens(sentence):
                        numbers += 1
                        if any(R.number_is_input(token, i) for i in inputs):
                            continue
                        if any(
                            R.within_half_unit(token, v) for o in outputs for v in R.flat_numbers(o)
                        ):
                            continue
                        f.fail(f"{where}: {token!r} is neither an input nor a computed output")
            elif kind == "widget":
                for sentence in block.get("sentences", []):
                    for token in R.number_tokens(sentence):
                        numbers += 1
                        if not R.number_is_input(token, block.get("inputs") or {}):
                            f.fail(f"{where}: widget caption number {token!r} is not an input")
            elif kind == "computed":
                for sentence in block.get("sentences", []):
                    if R.number_tokens(sentence):
                        f.fail(f"{where}: computed block sentence has a number: {sentence!r}")
                if R.number_tokens(str(block.get("query", ""))):
                    f.fail(f"{where}: computed block query has a number")
                ids = [str(p) for p in block.get("paper_ids", [])]
                rule = str(block.get("rule"))
                if rule not in R.COMPUTED_RULES:
                    f.fail(f"{where}: rule {rule!r} not in the closed set")
                    continue
                ranked = {
                    p: (bundle.facts.papers[p].title, bundle.facts.papers[p].abstract)
                    for p in course_papers(bundle, key)
                    if p in bundle.facts.papers
                }
                if not ranked:
                    f.fail(f"{where}: shown with an empty ranking (C4: the block is dropped)")
                    continue
                mine = R.computed_ranking(rule, str(block.get("query", "")), ranked, embedder)
                if mine is None:
                    not_recomputed += 1
                    if set(ids) - set(ranked) or len(ids) != min(R.RETRIEVAL_TOP, len(ranked)):
                        f.fail(
                            f"{where}: paper ids {ids} are not min(5, n) of the {len(ranked)}"
                            " stored course papers"
                        )
                    continue
                recomputed += 1
                if mine[: R.RETRIEVAL_TOP] != ids:
                    f.fail(f"{where}: shows {ids}, the evaluator's {rule} ranking is {mine[:5]}")
    if not_recomputed:
        f.notes.append(
            f"{not_recomputed} cosine/rrf block(s) not recomputed: no embedder supplied"
            " (membership and count checked only)"
        )
    return _result(
        "CS7",
        f,
        number_tokens=numbers,
        rankings_recomputed=recomputed,
        rankings_not_recomputed=not_recomputed,
    )


# ----------------------------------------------------------------------------- CS8


def cs8_plain_text(bundle: CourseBundle) -> CheckResult:
    """Every written shown string: lesson titles, block sentences (Teaching, About, Example,
    Computed, Research claims), a computed block's query, every key and string value of widget
    inputs and compute records (C4) under the sentence rule; code lines under the code rule;
    Research quotes under the inert rule. Metadata and Gap sentences are made by code and are
    not "written" (left out)."""
    f = R.Findings()
    strings = 0

    def sentence(text: str, where: str) -> None:
        nonlocal strings
        strings += 1
        problems = R.sentence_problems(text)
        if problems:
            f.fail(f"{where}: {problems} in {text!r}")

    for key in bundle.outline_keys():
        lesson = bundle.lessons.get(key, {})
        sentence(str(lesson.get("title", "")), f"{key}:title")
        for block in blocks(lesson):
            where = f"{key}#{block.get('id')}"
            kind = block.get("kind")
            if block.get("label") in ("metadata", "gap"):
                continue
            for text in block.get("sentences", []):
                sentence(text, where)
            if kind == "code":
                for line in block.get("lines", []):
                    strings += 1
                    if R.code_line_problems(line):
                        f.fail(f"{where}: code line {line!r}: {R.code_line_problems(line)}")
            if kind == "computed":
                sentence(str(block.get("query", "")), f"{where}:query")
            if kind == "widget":
                for text in R.flat_strings(block.get("inputs") or {}):
                    sentence(text, f"{where}:inputs")
            if kind == "example":
                for text in R.flat_strings(block.get("records") or []):
                    sentence(text, f"{where}:records")
            if kind == "research":
                strings += 1
                problems = R.inert_text_problems(R.display_quote(str(block.get("quote", ""))))
                if problems:
                    f.fail(f"{where}: quote {problems}")
            for support in block.get("sentence_support", []) or []:
                for record in support.get("support_records", []) or []:
                    if record.get("reference_quote"):
                        strings += 1
                        if R.inert_text_problems(R.display_quote(record["reference_quote"])):
                            f.fail(f"{where}: reference quote breaks the inert-text rule")
    return _result("CS8", f, strings=strings)


# ----------------------------------------------------------------------------- CS9


def _metadata_expected(bundle: CourseBundle, record: Mapping[str, Any], text: str) -> str | None:
    """None when the metadata sentence and its record equal the stored record, else why not.
    Reading: `record_key` is the paper id; the template is recognised from the sentence."""
    facts = bundle.facts
    paper = facts.papers.get(str(record.get("record_key")))
    if paper is None:
        return f"record_key {record.get('record_key')!r} is not a stored paper"
    external = facts.external.get(paper.id)
    if text.startswith("Published in "):
        if record.get("source") != "arxiv" or paper.published_year is None:
            return "published: wrong source or no stored date"
        if text != R.published_sentence(paper.published_year) or str(record.get("value")) != str(
            paper.published_year
        ):
            return f"published: stored year is {paper.published_year}"
        if record.get("fetched_on") != paper.updated_on:
            return f"published: fetched_on is not papers.updated_at's date {paper.updated_on} (C13)"
        return None
    if text.startswith("Cited by "):
        if external is None or external.cited_by_count is None:
            return "cited: no stored count"
        if record.get("source") != "openalex" or str(record.get("value")) != str(
            external.cited_by_count
        ):
            return f"cited: stored count is {external.cited_by_count}"
        if text != R.cited_sentence(external.cited_by_count, str(external.openalex_on)):
            return "cited: sentence differs from the template"
        if record.get("fetched_on") != external.openalex_on:
            return "cited: fetched_on differs from the stored fetch date"
        return None
    if text.startswith("Licence: "):
        stored = external.arxiv_licence if external else None
        name = R.licence_name(stored)
        if text != R.licence_sentence(name):
            return f"licence: stored licence maps to {name!r}"
        if record.get("fetched_on") not in (
            external.licence_on if external else None,
            paper.updated_on,
        ):
            return "licence: fetched_on is neither the licence fetch date nor updated_at's"
        return None
    return f"no declared metadata template matches {text!r}"


def _offset(value: Any) -> int:
    """An integer field, or -1 when absent (0 is a real offset, never "absent")."""
    return int(value) if isinstance(value, int) and not isinstance(value, bool) else -1


def _allow_listed_problem(bundle: CourseBundle, passage_id: Any) -> str | None:
    """CS9: a referenced sentence's passage belongs to an allow-listed source with a licence
    and a pinned revision (`sources.licence`, `sources.version_label`). None when it does."""
    found = bundle.facts.passage_text_source(_offset(passage_id))
    if found is None:
        return f"{passage_id!r} is not a stored passage"
    _, source = found
    if source.paper_id not in bundle.facts.allow_listed_papers:
        return "is not of an allow-listed source"
    if not source.licence.strip():
        return "source has no recorded licence"
    if not source.version_label.strip():
        return "source has no pinned revision"
    return None


def _footer(bundle: CourseBundle, key: str) -> dict[str, Any]:
    lesson = bundle.lessons[key]
    papers: set[str] = set()
    quotes = computed = referenced = standard = about = 0
    for block in blocks(lesson):
        label = block.get("label")
        if block.get("kind") == "research":
            papers.add(str(block.get("paper_id")))
            quotes += 1
        if block.get("kind") in ("example", "computed"):
            computed += 1
        if label == "about":
            about += len(block.get("sentences", []))
        if label == "teaching":
            for _, _, support, _ in teaching_sentences(block):
                if support.get("support") == "referenced":
                    referenced += 1
                elif support.get("support") == "standard":
                    standard += 1
    return {
        "papers": len(papers),
        "quotes": quotes,
        "computed_examples": computed,
        "teaching_referenced": referenced,
        "teaching_standard": standard,
        "about_unverified": about,
    }


def cs9_labels(bundle: CourseBundle) -> CheckResult:
    """Labels, Teaching support, metadata, stored claim rows, footers, coverage counts and the
    C2 `kept` entries (D-4 completed by C2: no support record on a standard sentence, and its
    consulted passages in exactly one `support_consulted` / `kept` entry).

    Reading of "for which retrieval ran": retrieval necessarily ran for a standard sentence
    whose support was checked (the support check consults it), so such a sentence needs
    exactly one entry; for an unchecked standard sentence the document does not show whether
    retrieval ran, so at most one entry is allowed. Every `kept` entry must name a sentence
    shown as standard in its lesson."""
    f = R.Findings()
    counted_rows = code_without_rows = 0
    for key in bundle.outline_keys():
        lesson = bundle.lessons.get(key)
        if lesson is None:
            f.fail(f"{key}: no stored lesson document for the outline key")
            continue
        kept_entries = Counter(
            e.get("original")
            for e in bundle.log_for(key)
            if e.get("rule") == "support_consulted" and e.get("outcome") == "kept"
        )
        standard_shown: set[str] = set()
        standard_checked: set[str] = set()
        for block in blocks(lesson):
            where = f"{key}#{block.get('id')}"
            label, kind = block.get("label"), block.get("kind")
            if label not in R.LABELS:
                f.fail(f"{where}: label {label!r} not in the closed set")
            elif str(kind) not in R.KIND_LABELS or label not in R.KIND_LABELS[str(kind)]:
                f.fail(f"{where}: kind {kind!r} cannot carry label {label!r}")
            if label == "teaching":
                supports = block.get("sentence_support", []) or []
                if len(supports) != len(block.get("sentences", [])):
                    f.fail(
                        f"{where}: {len(supports)} support entries for"
                        f" {len(block.get('sentences', []))} sentences"
                    )
                for i, sentence, support, _ in teaching_sentences(block):
                    state = support.get("support")
                    records = support.get("support_records", []) or []
                    if state == "referenced":
                        if not support.get("support_checked"):
                            f.fail(f"{where}[{i}]: referenced but not checked")
                        if not records:
                            f.fail(f"{where}[{i}]: referenced with no support record")
                        for record in records:
                            if record.get("verdict") != "supports":
                                f.fail(f"{where}[{i}]: shown with verdict {record.get('verdict')}")
                            if record.get("method") != "model_check":
                                f.fail(f"{where}[{i}]: support method {record.get('method')}")
                            problem = _allow_listed_problem(bundle, record.get("passage_id"))
                            if problem:
                                f.fail(f"{where}[{i}]: support passage {problem}")
                            if record.get("reference_quote"):
                                found = bundle.facts.passage_text_source(
                                    _offset(record.get("passage_id"))
                                )
                                text = found[0].text if found else ""
                                verdict = R.check_quote(
                                    record["reference_quote"],
                                    text,
                                    _offset(record.get("char_start")),
                                    _offset(record.get("char_end")),
                                )
                                if not verdict.ok:
                                    f.fail(
                                        f"{where}[{i}]: shown reference quote fails"
                                        f" {verdict.reasons}"
                                    )
                        if kept_entries.get(sentence):
                            f.fail(f"{where}[{i}]: referenced sentence has a `kept` entry (C2)")
                    elif state == "standard":
                        if records:
                            f.fail(f"{where}[{i}]: standard sentence has support records (D-4)")
                        n_kept = kept_entries.get(sentence, 0)
                        if n_kept > 1:
                            f.fail(f"{where}[{i}]: {n_kept} `kept` entries (C2: exactly one)")
                        elif n_kept == 0 and support.get("support_checked"):
                            f.fail(
                                f"{where}[{i}]: checked standard sentence has no `kept` entry (C2)"
                            )
                        standard_shown.add(sentence)
                        if support.get("support_checked"):
                            standard_checked.add(sentence)
                    else:
                        f.fail(f"{where}[{i}]: support {state!r} not referenced or standard")
            if kind == "metadata":
                records = block.get("records", [])
                texts = block.get("sentences", [])
                if len(records) != len(texts):
                    f.fail(f"{where}: {len(records)} records for {len(texts)} sentences")
                for record, text in zip(records, texts, strict=False):
                    problem = _metadata_expected(bundle, record, text)
                    if problem:
                        f.fail(f"{where}: {problem}")
        for original in kept_entries:
            if original not in standard_shown:
                f.fail(f"{key}: `kept` entry for a sentence not shown as standard: {original!r}")
        for entry in bundle.log_for(key):
            if entry.get("rule") in ("not_retrieved", "not_allow_listed"):
                original = entry.get("original")
                if original not in standard_checked:
                    f.fail(
                        f"{key}: {entry.get('rule')} sentence is not shown as standard and"
                        f" checked (5.8, C4): {original!r}"
                    )
                elif not kept_entries.get(original):
                    f.fail(
                        f"{key}: {entry.get('rule')} sentence has no `kept` entry (C2: both"
                        f" entries): {original!r}"
                    )
        footer = lesson.get("footer", {})
        mine = _footer(bundle, key)
        for name, value in mine.items():
            if footer.get(name) != value:
                f.fail(f"{key}: footer {name} is {footer.get(name)}, evaluator counts {value}")
        summary = bundle.course.get("lessons", {}).get(key, {})
        row = bundle.facts.lessons.get((key, int(summary.get("version", 0))))
        if row is not None:
            counted_rows += len(row.claims)
            by_block: dict[str, list[tuple[int, str, str]]] = defaultdict(list)
            for block_id, idx, label, text in row.claims:
                by_block[block_id].append((idx, label, text))
            for block in blocks(lesson):
                rows = sorted(by_block.pop(str(block.get("id")), []))
                units = list(block.get("sentences", []))
                if block.get("kind") == "code" and not units:
                    # Reading (contract_v1 does not say whether code lines are claim rows,
                    # CD10): a code block's rows are either its lines or absent.
                    units = list(block.get("lines", []))
                    if not rows and units:
                        code_without_rows += 1
                        units = []
                if [t for _, _, t in rows] != units:
                    f.fail(
                        f"{key}#{block.get('id')}: stored claim rows differ from"
                        " the shown sentences"
                    )
                if any(lbl != block.get("label") for _, lbl, _ in rows):
                    f.fail(f"{key}#{block.get('id')}: stored claim label differs")
            if by_block:
                f.fail(f"{key}: claim rows for blocks not shown: {sorted(by_block)}")
            for block_id, idx, _passage, method, stored_verdict in row.supports:
                if method == "model_check" and stored_verdict != "supports":
                    f.fail(
                        f"{key}#{block_id}[{idx}]: stored support verdict {stored_verdict}"
                        " on a shown sentence"
                    )
    coverage = bundle.course.get("coverage", {})
    summaries = bundle.course.get("lessons", {})
    mine_cov = {
        "lessons": len(summaries),
        "written": sum(1 for s in summaries.values() if s.get("written")),
        "unwritten": sum(1 for s in summaries.values() if not s.get("written")),
        "shared": sum(1 for s in summaries.values() if s.get("shared")),
        "needs_review": sum(1 for s in summaries.values() if s.get("needs_review")),
        "part_gaps": sum(1 for p in bundle.course.get("outline", []) if not p.get("lessons")),
    }
    for name, value in mine_cov.items():
        if name in coverage and coverage[name] != value:
            f.fail(f"coverage {name} is {coverage[name]}, evaluator counts {value}")
    if code_without_rows:
        f.notes.append(
            f"code blocks with no claim rows: {code_without_rows} (contract_v1 does not say"
            " whether code lines are claim rows; both forms accepted)"
        )
    return _result("CS9", f, claim_rows=counted_rows, code_blocks_without_rows=code_without_rows)


# ---------------------------------------------------------------------------- CS10


def drop_counts(bundle: CourseBundle, key: str) -> int:
    """Written units dropped or moved (5.8 `many_dropped`, C9, D-6 "Counting"): log entries of
    the lesson with outcome `dropped` or `moved`, except `prerequisite_cycle` and
    `not_retrieved` entries. Reading: a logged string that is not a written unit (C9's query)
    cannot be told apart in the log as declared, so it is counted; listed as a known limit."""
    return sum(
        1
        for e in bundle.log_for(key)
        if e.get("outcome") in ("dropped", "moved") and e.get("rule") not in R.NON_UNIT_RULES
    )


def written_units(lesson: Mapping[str, Any]) -> int:
    """Shown written units: sentences of every block except Metadata and Gap (made by code),
    plus code lines."""
    total = 0
    for block in blocks(lesson):
        if block.get("label") in ("metadata", "gap"):
            continue
        total += len(block.get("sentences", []))
        if block.get("kind") == "code":
            total += len(block.get("lines", []))
    return total


def expected_review(bundle: CourseBundle, key: str) -> tuple[bool, list[str], str, float | None]:
    """(needs_review, reasons, support_state, referenced_share) by contract 5.8 with C1.
    Reading of `many_dropped`'s denominator: shown written units plus dropped units (a moved
    sentence is shown in its new Research block, so it is counted once)."""
    lesson = bundle.lessons[key]
    if not lesson.get("written", True):
        return False, [], "none", None
    to_check = checked = referenced = standard_checked = 0
    core_teaching = 0
    for block in blocks(lesson):
        if block.get("label") != "teaching":
            continue
        for _, _, support, sent in teaching_sentences(block):
            if block.get("layer") == "core":
                core_teaching += 1
            if not sent:
                continue
            to_check += 1
            if support.get("support_checked"):
                checked += 1
                if support.get("support") == "referenced":
                    referenced += 1
                else:
                    standard_checked += 1
    share = round(referenced / checked, 4) if checked else None
    state = (
        "none"
        if to_check == 0
        else (
            "checked"
            if checked == to_check
            else ("not_checked" if checked == 0 else "partly_checked")
        )
    )
    reasons: list[str] = []
    if checked and standard_checked / checked > R.STANDARD_SHARE_CAP:
        reasons.append("standard_share")
    if core_teaching == 0:
        reasons.append("no_core_teaching")
    dropped = drop_counts(bundle, key)
    units = written_units(lesson) + sum(
        1
        for e in bundle.log_for(key)
        if e.get("outcome") == "dropped" and e.get("rule") not in R.NON_UNIT_RULES
    )
    if units and dropped / units > R.MANY_DROPPED:
        reasons.append("many_dropped")
    return bool(reasons), reasons, state, share


def cs10_share_and_cap(bundle: CourseBundle) -> CheckResult:
    f = R.Findings()
    states: Counter[str] = Counter()
    for key in bundle.outline_keys():
        lesson = bundle.lessons.get(key)
        if lesson is None:
            continue
        needs, reasons, state, share = expected_review(bundle, key)
        states[state] += 1
        if lesson.get("written", True):
            shown_share = lesson.get("footer", {}).get("referenced_share")
            if shown_share != share:
                f.fail(f"{key}: referenced_share {shown_share}, evaluator {share}")
        if lesson.get("support_state") != state:
            f.fail(f"{key}: support_state {lesson.get('support_state')}, evaluator {state}")
        if bool(lesson.get("needs_review")) != needs or set(
            lesson.get("needs_review_reasons", [])
        ) != set(reasons):
            f.fail(
                f"{key}: needs_review {lesson.get('needs_review')}"
                f" {lesson.get('needs_review_reasons')},"
                f" evaluator {needs} {reasons}"
            )
        summary = bundle.course.get("lessons", {}).get(key, {})
        for name in (
            "needs_review",
            "needs_review_reasons",
            "support_state",
            "version",
            "writer",
            "written",
            "title",
            "concept_ids",
            "prerequisites",
            "shared",
        ):
            if summary.get(name) != lesson.get(name):
                f.fail(f"{key}: course summary {name} differs from the lesson document")
    return _result("CS10", f, support_states=dict(states))


# ---------------------------------------------------------------------------- CS11

LESSON_PURPOSES = ("lesson", "lesson_repair")


def cs11_provenance(bundle: CourseBundle) -> CheckResult:
    f = R.Findings()
    answered = {
        c["subject_key"]
        for c in bundle.facts.llm_calls
        if c["purpose"] in LESSON_PURPOSES and c["status"] == "ok" and c["subject_key"]
    }
    writers: set[str] = set()
    for key in bundle.outline_keys():
        lesson = bundle.lessons.get(key)
        if lesson is None:
            continue
        writer = str(lesson.get("writer"))
        if lesson.get("written"):
            writers.add(writer)
            if writer != DEV_SESSION and f"lesson:{key}" not in answered:
                f.fail(f"{key}: credited to {writer!r}, but no answered lesson request exists")
            if writer != DEV_SESSION and not bundle.model_build:
                f.fail(f"{key}: credited to a model in a build with no client")
        review = lesson.get("review")
        row = bundle.facts.lessons.get((key, int(lesson.get("version", 0))))
        if review is not None:
            if row is None or review not in bundle.facts.review_ids.get(row.id, []):
                f.fail(f"{key}: review {review} is not a review record of this lesson row")
            elif lesson.get("version") not in bundle.facts.reviews.get(row.id, []):
                f.fail(f"{key}: review record is for another version")
        state = lesson.get("footer", {}).get("review_state")
        if state is not None and (state == "reviewed") != (review is not None):
            f.fail(f"{key}: review_state {state} with review {review}")
    coverage = bundle.course.get("coverage", {})
    if "writers" in coverage and set(coverage["writers"]) != writers:
        f.fail(f"coverage writers {coverage['writers']}, written lessons credit {sorted(writers)}")
    checker = coverage.get("checker")
    same = checker is not None and checker in writers
    if coverage.get("writer_checker_same") != same:
        f.fail(
            f"coverage writer_checker_same {coverage.get('writer_checker_same')}, evaluator {same}"
        )
    return _result("CS11", f, writers=sorted(writers))


# ---------------------------------------------------------------------------- CS18


def cs18_unwritten(bundle: CourseBundle) -> CheckResult:
    f = R.Findings()
    unwritten = 0
    outline = set(bundle.outline_keys())
    summaries = set(bundle.course.get("lessons", {}))
    if outline != summaries:
        f.fail(f"outline keys and lesson summaries differ: {sorted(outline ^ summaries)}")
    for key in bundle.outline_keys():
        lesson = bundle.lessons.get(key)
        if lesson is None:
            continue
        shown = [s for b in blocks(lesson) for s in b.get("sentences", [])]
        if not lesson.get("written", True):
            unwritten += 1
            only = blocks(lesson)
            expected = [
                {"kind": "gap", "label": "gap", "layer": "core", "sentences": [R.UNWRITTEN]}
            ]
            got = [{k: b.get(k) for k in ("kind", "label", "layer", "sentences")} for b in only]
            if got != expected:
                f.fail(f"{key}: unwritten lesson shows {got}")
            if lesson.get("needs_review") or lesson.get("needs_review_reasons"):
                f.fail(f"{key}: unwritten lesson marked needs_review")
        elif R.UNWRITTEN in shown:
            f.fail(f"{key}: written lesson shows the unwritten sentence")
    return _result("CS18", f, unwritten=unwritten)


# ------------------------------------------------------------- RC1 to RC5 (D-5, C2, C4, C17)

# C17 (f)'s table: the candidate lists each consulting rule records. `research_in_teaching`
# on a `code` line records nothing (no retrieval runs; a code line is never moved).
CONSULTING_RULES: Mapping[str, tuple[str, ...]] = {
    "research_in_teaching": ("candidates",),
    "copied_wording": ("candidates", "reference_candidates"),
    "support_consulted": ("reference_candidates",),
    "checker_not_supported": ("reference_candidates",),
    "checker_contradicted": ("reference_candidates",),
    "not_retrieved": ("reference_candidates",),
    "not_allow_listed": ("reference_candidates",),
}
DISCARDING_RULES = frozenset({"not_retrieved", "not_allow_listed"})

Logged = list[tuple[dict[str, Any], LoggedRetrieval]]


def _not_measured(check: str, reason: str) -> CheckResult:
    return CheckResult(check, False, [], [reason], {}, measured=False)


def _logged(bundle: CourseBundle) -> Logged:
    """Every consulting entry with what it records (C17 (f))."""
    return [
        (entry, bundle.candidates(entry, bundle.facts))
        for entry in bundle.log
        if entry.get("rule") in CONSULTING_RULES
    ]


def _candidate_check(
    check: str, body: Callable[[CourseBundle, Logged], CheckResult]
) -> Callable[[CourseBundle], CheckResult]:
    def run(bundle: CourseBundle) -> CheckResult:
        return body(bundle, _logged(bundle))

    run.__name__ = f"{check.lower()}_{body.__name__.lstrip('_')}"
    run.__doc__ = body.__doc__
    return run


def course_papers(bundle: CourseBundle, key: str) -> set[str]:
    """Contract 5.4: a topic lesson's course papers are the map and foundation papers plus the
    papers its Research blocks cite; a library lesson's, only the papers it cites.

    Reading: "the papers its Research blocks cite" are those of the shown Research blocks (a
    dropped block's paper is not recorded in the document or the log)."""
    cited = set(cited_papers(bundle.lessons.get(key, {})))
    if is_library(key):
        return cited
    return set(bundle.facts.map_paper_ids) | set(bundle.facts.foundation_paper_ids) | cited


def _passage_paper(facts: Facts, passage_id: int | None) -> str | None:
    found = facts.passage_text_source(passage_id) if passage_id is not None else None
    return found[1].paper_id if found else None


def _allow_listed_passage_count(facts: Facts) -> int:
    return sum(
        1
        for p in facts.passages.values()
        if (src := facts.sources.get(p.source_id)) is not None
        and src.paper_id in facts.allow_listed_papers
    )


def course_scope(bundle: CourseBundle, key: str) -> tuple[set[int], set[tuple[str, int, int]]]:
    """C17 (f)'s course-paper scope of a lesson: the stored passages of its course papers, and
    the `split_v1` sentences of their stored abstracts as `(paper id, start, end)`."""
    papers = course_papers(bundle, key)
    facts = bundle.facts
    passages = {
        p.id
        for p in facts.passages.values()
        if (src := facts.sources.get(p.source_id)) is not None and src.paper_id in papers
    }
    sentences = {
        (pid, start, end)
        for pid in papers
        if pid in facts.papers
        for start, end in R.split_v1(facts.papers[pid].abstract)
    }
    return passages, sentences


def _where(entry: Mapping[str, Any]) -> str:
    return f"{entry.get('lesson_key')} {entry.get('rule')} {entry.get('original')!r}"


def _code_line(bundle: CourseBundle, entry: Mapping[str, Any]) -> bool | None:
    """Whether a `research_in_teaching` entry is on a `code` line: its block's kind, when the
    block is still shown; None when the block is not in the document."""
    lesson = bundle.lessons.get(str(entry.get("lesson_key")))
    block = _block_by_id(lesson, entry.get("block_id")) if lesson is not None else None
    return None if block is None else block.get("kind") == "code"


def _expected_fields(
    bundle: CourseBundle, entry: Mapping[str, Any], got: LoggedRetrieval
) -> set[str] | None:
    """The retrieval fields C17 (f) has `entry` carry; None when it cannot be told (a
    `research_in_teaching` entry whose block is no longer shown and which records nothing)."""
    rule = str(entry.get("rule"))
    if rule not in CONSULTING_RULES:
        return set()
    fields = set(CONSULTING_RULES[rule])
    if rule == "research_in_teaching":
        code = _code_line(bundle, entry)
        if code is None and not got.present:
            return None
        if code:
            return set()
        if entry.get("outcome") == "moved":
            fields.add("moved_to")
    if rule in DISCARDING_RULES:
        fields.add("discarded_passage_id")
    return fields


def _count_and_identity(bundle: CourseBundle, logged: Logged) -> CheckResult:
    """C17 (f) on every log entry: it carries exactly the retrieval fields its rule records
    (others null); each list has exactly min(5, n) distinct ids, n the size of its scope; a
    reference candidate is a stored passage of a counted reference entry; a course-paper
    candidate is a stored passage of one of the lesson's course papers, or a `split_v1`
    sentence of one of their stored abstracts (`abstract:<paper id>:<start>:<end>`)."""
    f = R.Findings()
    facts = bundle.facts
    n_reference = _allow_listed_passage_count(facts)
    scopes: dict[str, tuple[set[int], set[tuple[str, int, int]]]] = {}
    consulting = undecided = 0
    for entry in bundle.log:
        got = bundle.candidates(entry, facts)
        where = _where(entry)
        for problem in got.problems:
            f.fail(f"{where}: {problem}")
        expected = _expected_fields(bundle, entry, got)
        if expected is None:
            undecided += 1
            f.notes.append(f"{where}: block not shown and nothing recorded (code line or not)")
            continue
        if entry.get("rule") in CONSULTING_RULES:
            consulting += 1
        for name in sorted(expected - got.present):
            f.fail(f"{where}: `{name}` is not recorded")
        for name in sorted(got.present - expected):
            f.fail(f"{where}: `{name}` is recorded, but the rule does not use it (must be null)")
        key = str(entry.get("lesson_key"))
        if got.reference is not None:
            ids = [c.id for c in got.reference]
            if len(set(ids)) != len(ids):
                f.fail(f"{where}: repeated reference candidate ids {ids}")
            want = min(R.RETRIEVAL_TOP, n_reference)
            if len(ids) != want:
                f.fail(f"{where}: {len(ids)} reference candidates, expected min(5, n) = {want}")
            for c in got.reference:
                paper = _passage_paper(facts, c.passage_id)
                if paper is None:
                    f.fail(f"{where}: reference candidate {c.id} is not a stored passage")
                elif paper not in facts.allow_listed_papers:
                    f.fail(f"{where}: reference candidate {c.id} is not of a counted reference")
        if got.course is not None:
            if key not in scopes:
                scopes[key] = course_scope(bundle, key)
            passages, sentences = scopes[key]
            ids = [c.id for c in got.course]
            if len(set(ids)) != len(ids):
                f.fail(f"{where}: repeated course-paper candidate ids {ids}")
            want = min(R.RETRIEVAL_TOP, len(passages) + len(sentences))
            if len(ids) != want:
                f.fail(f"{where}: {len(ids)} course-paper candidates, expected min(5, n) = {want}")
            for c in got.course:
                if c.text is None:
                    f.fail(f"{where}: course-paper candidate {c.id} cannot be resolved")
                elif c.passage_id is not None:
                    if c.passage_id not in passages:
                        f.fail(f"{where}: passage {c.id} is not of a course paper of {key}")
                elif c.span is None or (str(c.paper_id), *c.span) not in sentences:
                    f.fail(
                        f"{where}: {c.id} is not a split_v1 sentence of a course paper's abstract"
                    )
    if undecided:
        f.notes.append(f"entries whose code-line status cannot be told: {undecided}")
    return _result(
        "RC1",
        f,
        entries=len(bundle.log),
        consulting_entries=consulting,
        reference_candidates_scope=n_reference,
    )


def _by_sentence(
    logged: Logged,
) -> dict[tuple[str, str], list[tuple[dict[str, Any], LoggedRetrieval]]]:
    out: dict[tuple[str, str], list[tuple[dict[str, Any], LoggedRetrieval]]] = defaultdict(list)
    for entry, got in logged:
        out[(str(entry.get("lesson_key")), R.ws(str(entry.get("original", ""))))].append(
            (entry, got)
        )
    return out


def _texts(got: LoggedRetrieval) -> list[Candidate]:
    return [c for c in (*(got.reference or ()), *(got.course or ())) if c.text is not None]


def _copied_wording(bundle: CourseBundle, logged: Logged) -> CheckResult:
    """Contract 5.5 against the recorded candidates, where an entry records the lists it
    needs (C17 (f), known limit): no shown Teaching sentence shares 8 or more consecutive
    words with any candidate recorded for it (in practice its reference candidates, from its
    `support_consulted`, `not_retrieved` or `not_allow_listed` entry), and every
    `copied_wording` drop shares such a run with one of its recorded candidates (an abstract
    candidate's text is the whole stored abstract). A shown sentence with no entry recording
    candidates (a referenced sentence, an unchecked standard one) and a shown sentence's
    course-paper candidates (never recorded for it) cannot be checked from the log; they are
    counted, not failed."""
    f = R.Findings()
    by_sentence = _by_sentence(logged)
    checked = unchecked = 0
    for key in bundle.outline_keys():
        lesson = bundle.lessons.get(key)
        if lesson is None:
            continue
        for block in blocks(lesson):
            if block.get("label") != "teaching" or block.get("kind") == "code":
                continue
            for i, sentence, _, _ in teaching_sentences(block):
                recorded = by_sentence.get((key, R.ws(sentence)), [])
                candidates = [c for _, got in recorded for c in _texts(got)]
                if not recorded:
                    unchecked += 1
                    continue
                checked += 1
                for c in candidates:
                    run = R.shared_run(sentence, str(c.text))
                    if run:
                        f.fail(
                            f"{key}#{block.get('id')}[{i}]: shares {' '.join(run)!r} with"
                            f" recorded candidate {c.id}"
                        )
    drops = 0
    for entry, got in logged:
        if entry.get("rule") != "copied_wording":
            continue
        drops += 1
        original = str(entry.get("original", ""))
        if not any(R.shared_run(original, str(c.text)) for c in _texts(got)):
            f.fail(f"{_where(entry)}: dropped, but shares no 8-word run with a recorded candidate")
    f.notes.append(f"shown Teaching sentences with no recorded candidates: {unchecked}")
    f.notes.append(
        "known limit (C17 (f), D-10): a shown sentence's course-paper candidates are not recorded,"
        " so its copied wording against course papers is not checked"
    )
    return _result("RC2", f, checked=checked, not_checkable=unchecked, copied_wording_drops=drops)


def _block_by_id(lesson: Mapping[str, Any], block_id: Any) -> dict[str, Any] | None:
    return next((b for b in blocks(lesson) if b.get("id") == block_id), None)


def _quote_from(
    sentence: str, candidates: Sequence[Candidate], lists: R.ResearchLists
) -> tuple[Candidate, int, int] | None:
    """Contract 5.4: the top 5 course-paper candidates in rank order; the first passing span
    (inside an abstract candidate's sentence, boundaries read over the whole abstract)."""
    for c in candidates[: R.RETRIEVAL_TOP]:
        if c.text is None:
            continue
        span = R.find_quote(sentence, c.text, lists, within=c.span)
        if span is not None:
            return c, span[0], span[1]
    return None


def _shows_quote(block: Mapping[str, Any], found: tuple[Candidate, int, int]) -> bool:
    c, start, end = found
    if R.ws(str(block.get("quote", ""))) != R.ws(str(c.text)[start:end]):
        return False
    same_offsets = (
        _offset(block.get("char_start")) == start and _offset(block.get("char_end")) == end
    )
    if c.passage_id is not None:
        return block.get("passage_id") == c.passage_id and same_offsets
    return bool(block.get("abstract")) and block.get("paper_id") == c.paper_id and same_offsets


def _moves(bundle: CourseBundle, logged: Logged) -> CheckResult:
    """Contract 5.4 against the recorded course-paper candidates (C17 (f)). A
    `research_in_teaching` entry with outcome `moved`: some recorded candidate yields a quote,
    and the Research block named by `moved_to` shows the sentence under the first passing span
    over the candidates in rank order (same passage or abstract, same offsets). With outcome
    `dropped`: no recorded candidate yields a quote, or the entry is on a code line (never
    moved). A moved claim a later rule dropped (an entry for the same sentence, outcome
    `dropped`) need not be shown."""
    f = R.Findings()
    moved = dropped = 0
    for entry, got in logged:
        if entry.get("rule") != "research_in_teaching":
            continue
        key, where = str(entry.get("lesson_key")), _where(entry)
        lesson = bundle.lessons.get(key)
        if lesson is None:
            f.fail(f"{where}: no lesson document")
            continue
        original = str(entry.get("original", ""))
        is_code = _code_line(bundle, entry) is True or (
            _code_line(bundle, entry) is None and got.course is None
        )
        found = (
            None if is_code else _quote_from(original, got.course or (), scope_lists(bundle, key))
        )
        outcome = entry.get("outcome")
        if outcome == "moved":
            moved += 1
            if is_code:
                f.fail(f"{where}: a code line was moved (5.4: it is dropped)")
                continue
            if found is None:
                f.fail(f"{where}: moved, but no recorded candidate yields a quote")
                continue
            target = _block_by_id(lesson, got.moved_to) if got.moved_to else None
            later_drop = any(
                e is not entry
                and e.get("lesson_key") == key
                and e.get("outcome") == "dropped"
                and R.ws(str(e.get("original", ""))) == R.ws(original)
                for e in bundle.log
            )
            if target is None:
                if later_drop:
                    f.notes.append(f"{where}: moved, then dropped by a later rule")
                else:
                    f.fail(f"{where}: `moved_to` {got.moved_to!r} names no shown block")
                continue
            claims = [R.ws(str(x)) for x in target.get("sentences", [])]
            if target.get("kind") != "research":
                f.fail(f"{where}: `moved_to` {got.moved_to!r} is not a Research block")
            elif R.ws(original) not in claims:
                if later_drop:
                    f.notes.append(f"{where}: moved, then dropped by a later rule")
                else:
                    f.fail(f"{where}: moved sentence is not a claim of block {got.moved_to}")
            elif not _shows_quote(target, found):
                c, start, end = found
                f.fail(
                    f"{where}: shown quote is not the first passing span over the recorded"
                    f" candidates (expected candidate {c.id} [{start}:{end}])"
                )
        elif outcome == "dropped":
            dropped += 1
            if found is not None:
                c, start, end = found
                f.fail(f"{where}: dropped, but recorded candidate {c.id} yields [{start}:{end}]")
        else:
            f.fail(f"{where}: outcome {outcome!r} is neither moved nor dropped")
    return _result("RC3", f, moved=moved, dropped=dropped)


def rc4_referenced(bundle: CourseBundle) -> CheckResult:
    """A referenced sentence's support passage is among its candidates: not measurable from
    the log (C17 (f), D-10), so always "not measured"."""
    return _not_measured("RC4", RC4_NOT_MEASURED)


def _discarded_passages(bundle: CourseBundle, logged: Logged) -> CheckResult:
    """C4 and 5.8 from `discarded_passage_id` (C17 (f)): a `not_retrieved` entry's discarded
    passage is a stored passage of a counted reference entry that is not among the sentence's
    recorded reference candidates; a `not_allow_listed` entry's discarded passage is not of a
    counted reference entry. (That the sentence is shown standard, checked, with its `kept`
    entry is CS9.)"""
    f = R.Findings()
    facts = bundle.facts
    entries = 0
    for entry, got in logged:
        rule = entry.get("rule")
        if rule not in DISCARDING_RULES:
            continue
        entries += 1
        where = _where(entry)
        passage = got.discarded_passage_id
        if passage is None:
            f.fail(f"{where}: names no discarded passage")
            continue
        paper = _passage_paper(facts, passage)
        allow_listed = paper is not None and paper in facts.allow_listed_papers
        among = passage in [c.passage_id for c in got.reference or ()]
        if rule == "not_retrieved":
            if not allow_listed:
                f.fail(f"{where}: passage {passage} is not of an allow-listed source")
            if among:
                f.fail(f"{where}: passage {passage} was among the recorded candidates")
        elif allow_listed:
            f.fail(f"{where}: passage {passage} is of an allow-listed source")
    return _result("RC5", f, entries=entries)


def rc1_count(bundle: CourseBundle) -> CheckResult:
    return _count_and_identity(bundle, _logged(bundle))


rc1_count.__doc__ = _count_and_identity.__doc__
rc2_copied_wording = _candidate_check("RC2", _copied_wording)
rc3_moves = _candidate_check("RC3", _moves)
rc5_discarded = _candidate_check("RC5", _discarded_passages)

RETRIEVAL_CHECKS: tuple[Callable[[CourseBundle], CheckResult], ...] = (
    rc1_count,
    rc2_copied_wording,
    rc3_moves,
    rc4_referenced,
    rc5_discarded,
)


DOCUMENT_CHECKS: tuple[Callable[[CourseBundle], CheckResult], ...] = (
    cs1_spine,
    cs2_order,
    cs3_acyclic,
    cs4_span,
    cs5_adds_nothing,
    cs6_no_research,
    cs7_computed,
    cs8_plain_text,
    cs9_labels,
    cs10_share_and_cap,
    cs11_provenance,
    cs18_unwritten,
)


def run_document_checks(
    bundle: CourseBundle, *, embedder: R.RankingEmbedder | None = None
) -> list[CheckResult]:
    """CS1 to CS11, CS18, then RC1 to RC5 (RC4 is "not measured": C17 (f)). `embedder` is the
    one the build was given: with it, CS7 recomputes `cosine` and `rrf` rankings too (C17 (g));
    `bm25` rankings are always recomputed."""
    out: list[CheckResult] = []
    for check in (*DOCUMENT_CHECKS, *RETRIEVAL_CHECKS):
        if check is cs7_computed:
            out.append(cs7_computed(bundle, embedder=embedder))
        else:
            out.append(check(bundle))
    return out
