"""The owner-read sample (protocol 9.2), the pilot draw and blinding (11.1, 11.2), score sheets,
and the fixed reporting rules (9.2.5, 9.2.6, 11.4).

Everything a reader is given is drawn by code from seeds fixed in the protocol:

- sample: `random.Random("20261205:sample:" + course version hash)`, 6 lessons, simple random
  sampling without replacement from the lesson keys sorted as strings, lessons whose every block
  is `about` excluded (Appendix B, item 5);
- pilot: `random.Random("20261205:pilot:" + outline hash)`, one lesson from each stratum of
  11.1 in the order (i), (ii), (iii); arms per lesson by `random.Random("20261205:arms:" +
  lesson key)`; read order by `random.Random("20261205:read")`. Reading: the outline hash is the
  sha256 of the canonical JSON (sorted keys, no spaces, UTF-8) of the course document's
  `outline` field (the protocol names the hash, not its bytes; fixed here before any outline is
  frozen);
- blinding letters: a fresh permutation per unit from the operating system's random source,
  so the key cannot be recomputed from public seeds; the key file's sha256 is shown before
  reading, the key is not opened until the score sheet is complete and its sha256 recorded.

A score sheet is one CSV (columns fixed below, a `row_type` per row). "Unsure" stays unsure.
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import random
import secrets
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eval import course_rules as R

SEED = 20261205
SAMPLE_LESSONS = 6
LAYERS = R.LAYERS
DIMENSIONS = ("accurate", "complete", "clear", "labelled")
SCORES = ("1", "2", "3", "4", "unsure")
JUDGEMENTS = ("yes", "no", "unsure")
FAMILIARITY = ("none", "some", "working", "expert")
ERROR_TYPES = ("factual_teaching", "research_unsupported", "mislabel", "omission", "unclear")
SEVERITIES = ("central", "detail")
STRATA: tuple[tuple[str, ...], ...] = (
    ("library",),
    ("p04", "p05"),
    ("p06", "p08", "p09", "p10", "p11", "p12"),
)
ARMS = ("claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5")
MARGIN = 0.25
COLUMNS = (
    "row_type",  # reader | unit | research | referenced | error | guess
    "unit",  # <lesson key>@<layer>
    "version",  # blinded letter (A, B, C) for pilot sheets; empty for the A5 sample
    "block_id",
    "sentence_idx",
    "sentence",
    "checker_verdict",
    "accurate",
    "complete",
    "clear",
    "labelled",
    "judgement",
    "error_type",
    "severity",
    "source_checked",
    "source",
    "note",
)


class SheetError(ValueError):
    """A sheet, draw or key would break a rule of 9.2 or 11.2."""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_sha(path: Path) -> str:
    return _sha(path.read_bytes())


def outline_hash(course: Mapping[str, Any]) -> str:
    return R.json_sha256(course.get("outline", []))


def about_only(lesson: Mapping[str, Any]) -> bool:
    items = lesson.get("blocks", [])
    return bool(items) and all(b.get("label") == "about" for b in items)


# --------------------------------------------------------------------- the A5 draw (9.2.2)


@dataclass(frozen=True)
class Draw:
    course_hash: str
    eligible: tuple[str, ...]
    drawn: tuple[str, ...]
    excluded_about: tuple[str, ...]


def draw_sample(
    course_hash: str, lessons: Mapping[str, Mapping[str, Any]], n: int = SAMPLE_LESSONS
) -> Draw:
    excluded = tuple(sorted(k for k, lesson in lessons.items() if about_only(lesson)))
    eligible = tuple(sorted(k for k in lessons if k not in excluded))
    rng = random.Random(f"{SEED}:sample:{course_hash}")
    drawn = tuple(rng.sample(list(eligible), min(n, len(eligible))))
    return Draw(course_hash, eligible, drawn, excluded)


def write_draw(draw: Draw, path: Path) -> None:
    """Written before the reader is given anything; never overwritten."""
    if path.exists():
        raise SheetError(f"{path} exists: a draw is never redrawn or overwritten")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "course_version_hash": draw.course_hash,
        "seed": f"{SEED}:sample:{draw.course_hash}",
        "eligible": list(draw.eligible),
        "excluded_about_only": list(draw.excluded_about),
        "drawn": list(draw.drawn),
        "drawn_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


@dataclass(frozen=True)
class Unit:
    key: str
    layer: str
    present: bool

    @property
    def id(self) -> str:
        return f"{self.key}@{self.layer}"


def units_of(keys: Sequence[str], lessons: Mapping[str, Mapping[str, Any]]) -> list[Unit]:
    """Every layer of each drawn lesson; a layer with no block is an absent unit (9.2.3)."""
    units: list[Unit] = []
    for key in keys:
        layers = {b.get("layer") for b in lessons[key].get("blocks", [])}
        units.extend(Unit(key, layer, layer in layers) for layer in LAYERS)
    return units


# ------------------------------------------------------------------------ score sheets


def _row(**values: str) -> dict[str, str]:
    row = dict.fromkeys(COLUMNS, "")
    row.update(values)
    return row


def sheet_rows(
    units: Sequence[Unit], lessons: Mapping[str, Mapping[str, Any]], *, version: str = ""
) -> list[dict[str, str]]:
    """Pre-filled rows: one reader row, one row per unit, one per Research claim and per
    Teaching·referenced sentence of the units read (9.2.3). Error and guess rows are added by
    the reader."""
    rows = [_row(row_type="reader", note="familiarity: none | some | working | expert")]
    for unit in units:
        rows.append(
            _row(
                row_type="unit",
                unit=unit.id,
                version=version,
                note="" if unit.present else "absent",
            )
        )
        if not unit.present:
            continue
        for block in lessons[unit.key].get("blocks", []):
            if block.get("layer") != unit.layer:
                continue
            if block.get("kind") == "research":
                for i, sentence in enumerate(block.get("sentences", [])):
                    rows.append(
                        _row(
                            row_type="research",
                            unit=unit.id,
                            version=version,
                            block_id=str(block.get("id")),
                            sentence_idx=str(i),
                            sentence=sentence,
                        )
                    )
            elif block.get("label") == "teaching":
                supports = block.get("sentence_support", []) or []
                for i, sentence in enumerate(block.get("sentences", [])):
                    if i < len(supports) and supports[i].get("support") == "referenced":
                        rows.append(
                            _row(
                                row_type="referenced",
                                unit=unit.id,
                                version=version,
                                block_id=str(block.get("id")),
                                sentence_idx=str(i),
                                sentence=sentence,
                                checker_verdict="supports",
                            )
                        )
    return rows


def write_sheet(rows: Sequence[Mapping[str, str]], path: Path) -> None:
    if path.exists():
        raise SheetError(f"{path} exists: a score sheet is never overwritten")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def read_sheet(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise SheetError(f"no score sheet at {path}")
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise SheetError("the sheet's columns are not the harness's")
        return [dict(r) for r in reader]


def sheet_problems(rows: Sequence[Mapping[str, str]]) -> list[str]:
    """Why a sheet is not complete and valid (empty = complete)."""
    problems: list[str] = []
    readers = [r for r in rows if r["row_type"] == "reader"]
    if len(readers) != 1 or readers[0]["judgement"] not in FAMILIARITY:
        problems.append(
            "the reader row must state familiarity in `judgement` (none/some/working/expert)"
        )
    for r in rows:
        kind = r["row_type"]
        where = f"{kind} {r['unit']} {r['block_id']}[{r['sentence_idx']}]"
        if kind == "unit" and r["note"] != "absent":
            for dim in DIMENSIONS:
                if r[dim] not in SCORES:
                    problems.append(f"{where}: {dim} is {r[dim]!r}")
        elif kind in ("research", "referenced") and r["judgement"] not in JUDGEMENTS:
            problems.append(f"{where}: judgement {r['judgement']!r}")
        elif kind == "error":
            if r["error_type"] not in ERROR_TYPES or r["severity"] not in SEVERITIES:
                problems.append(f"{where}: error type or severity not in the fixed sets")
            if not r["sentence"]:
                problems.append(f"{where}: an error row needs the exact sentence")
        elif kind not in ("reader", "unit", "research", "referenced", "error", "guess"):
            problems.append(f"unknown row type {kind!r}")
    return problems


def declare_complete(sheet: Path, record: Path) -> str:
    """Record the complete sheet's sha256 (9.2.4); refuses an incomplete sheet or a second
    declaration."""
    problems = sheet_problems(read_sheet(sheet))
    if problems:
        raise SheetError("the sheet is not complete: " + "; ".join(problems[:5]))
    if record.exists():
        raise SheetError(f"{record} exists: completion is declared once")
    digest = file_sha(sheet)
    record.write_text(
        json.dumps(
            {
                "sheet": sheet.name,
                "sha256": digest,
                "declared_at": datetime.now(UTC).isoformat(timespec="seconds"),
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return digest


# ------------------------------------------------------------------------ reporting (9.2.5)


@dataclass
class SampleReport:
    units_read: int
    units_absent: int
    sentences_judged: int
    errors: dict[str, int]  # "<type>/<severity>" -> count
    dimension_means: dict[str, tuple[float | None, int]]
    ct4: dict[str, int]
    ct3: dict[str, int]
    familiarity: str
    lessons_with_central_error: int
    zero_errors_wording: str | None = None


def report_sample(rows: Sequence[Mapping[str, str]], *, sentences_read: int) -> SampleReport:
    units = [r for r in rows if r["row_type"] == "unit"]
    read = [r for r in units if r["note"] != "absent"]
    means: dict[str, tuple[float | None, int]] = {}
    for dim in DIMENSIONS:
        scores = [int(r[dim]) for r in read if r[dim] in SCORES[:4]]
        means[dim] = (sum(scores) / len(scores) if scores else None, len(scores))
    errors = Counter(f"{r['error_type']}/{r['severity']}" for r in rows if r["row_type"] == "error")
    research = Counter(r["judgement"] for r in rows if r["row_type"] == "research")
    referenced = Counter(r["judgement"] for r in rows if r["row_type"] == "referenced")
    central = {
        r["unit"].split("@", 1)[0]
        for r in rows
        if r["row_type"] == "error" and r["severity"] == "central"
    }
    reader = next((r["judgement"] for r in rows if r["row_type"] == "reader"), "")
    report = SampleReport(
        units_read=len(read),
        units_absent=len(units) - len(read),
        sentences_judged=sum(research.values()) + sum(referenced.values()),
        errors=dict(errors),
        dimension_means=means,
        ct4={k: research.get(k, 0) for k in JUDGEMENTS},
        ct3={f"reader_{k}/checker_supports": referenced.get(k, 0) for k in JUDGEMENTS},
        familiarity=reader,
        lessons_with_central_error=len(central),
    )
    if not errors:
        report.zero_errors_wording = (
            f"0 found in {len(read)} lesson-layers ({sentences_read} sentences)"
        )
    return report


def hypergeometric_upper(found: int, sample: int, population: int, *, alpha: float = 0.05) -> int:
    """9.2.6: the exact one-sided 95% upper bound on the number of lessons with at least one
    central error in a course of `population` lessons, given `found` of `sample` drawn. The
    largest K with P(X <= found | K) > alpha."""
    if not 0 <= found <= sample <= population:
        raise ValueError("needs 0 <= found <= sample <= population")
    total = math.comb(population, sample)

    def cdf(k: int) -> float:
        return (
            sum(
                math.comb(k, x) * math.comb(population - k, sample - x)
                for x in range(0, min(found, k) + 1)
            )
            / total
        )

    best = found
    for k in range(found, population - (sample - found) + 1):
        if cdf(k) > alpha:
            best = k
    return best


# ------------------------------------------------------------------------ pilot (11.1)


def stratum(key: str, part: str | None) -> int | None:
    if key.startswith("library/"):
        return 0
    if part in STRATA[1]:
        return 1
    if part in STRATA[2]:
        return 2
    return None


def draw_pilot(
    course: Mapping[str, Any],
    lessons: Mapping[str, Mapping[str, Any]],
    *,
    exclude: Sequence[str],
) -> list[str]:
    """One lesson per stratum, in stratum order, excluding the owner-read sample and the
    about-only lessons. A lesson in several parts takes its first part. An empty stratum gives
    no lesson (reported, never filled from another stratum)."""
    part_of: dict[str, str] = {}
    for part in course.get("outline", []):
        for key in part.get("lessons", []):
            part_of.setdefault(key, str(part.get("part")))
    rng = random.Random(f"{SEED}:pilot:{outline_hash(course)}")
    chosen: list[str] = []
    for index in range(len(STRATA)):
        pool = sorted(
            k
            for k in part_of
            if stratum(k, part_of[k]) == index
            and k not in exclude
            and not about_only(lessons.get(k, {}))
        )
        if pool:
            chosen.append(rng.choice(pool))
    return chosen


def arm_order(lesson_key: str, arms: Sequence[str] = ARMS) -> list[str]:
    order = sorted(arms)
    random.Random(f"{SEED}:arms:{lesson_key}").shuffle(order)
    return order


# ------------------------------------------------------------------------ blinding (11.2)


@dataclass
class BlindKey:
    letters: dict[str, dict[str, str]]  # unit id -> letter -> arm
    read_order: list[str]


def make_key(unit_ids: Sequence[str], arms: Sequence[str] = ARMS) -> BlindKey:
    letters: dict[str, dict[str, str]] = {}
    for unit in unit_ids:
        shuffled = list(arms)
        secrets.SystemRandom().shuffle(shuffled)
        letters[unit] = dict(zip("ABC", shuffled, strict=True))
    order = sorted(unit_ids)
    random.Random(f"{SEED}:read").shuffle(order)
    return BlindKey(letters, order)


def write_key(key: BlindKey, path: Path) -> str:
    """Write the key and return its sha256 (shown to the main session before reading)."""
    if path.exists():
        raise SheetError(f"{path} exists: a key is never rewritten")
    path.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps(
        {"letters": key.letters, "read_order": key.read_order}, indent=2, sort_keys=True
    )
    path.write_text(data + "\n", encoding="utf-8")
    return file_sha(path)


def unblind(key_path: Path, key_sha: str, sheet: Path, completion: Path) -> BlindKey:
    """Open the key only with a complete sheet whose recorded sha256 still matches, and a key
    whose sha256 is the one shown before reading."""
    if not completion.exists():
        raise SheetError("no completion record: declare the sheet complete first")
    record = json.loads(completion.read_text(encoding="utf-8"))
    if record.get("sha256") != file_sha(sheet):
        raise SheetError("the sheet changed after its completion was declared")
    if sheet_problems(read_sheet(sheet)):
        raise SheetError("the sheet is not complete")
    if file_sha(key_path) != key_sha:
        raise SheetError("the key file is not the one whose sha256 was shown")
    data = json.loads(key_path.read_text(encoding="utf-8"))
    return BlindKey(data["letters"], data["read_order"])


STRIPPED = frozenset(
    {"writer", "coverage", "review", "footer", "needs_review", "needs_review_reasons", "version"}
)


def render_unit(lesson: Mapping[str, Any], layer: str) -> str:
    """The same plain-text rendering for every arm, with writer identity and request metadata
    removed (11.2): the title, then each block of the layer as `[label] sentences`, quotes
    after their claims."""
    lines = [str(lesson.get("title", ""))]
    for block in lesson.get("blocks", []):
        if block.get("layer") != layer:
            continue
        text = " ".join(block.get("sentences", []))
        lines.append(f"[{block.get('label')}] {text}".rstrip())
        if block.get("kind") == "code":
            lines.extend(f"    {line}" for line in block.get("lines", []))
        if block.get("kind") == "research":
            lines.append(f'    quote: "{R.display_quote(str(block.get("quote", "")))}"')
    return "\n".join(lines) + "\n"


def guess_share(rows: Sequence[Mapping[str, str]], key: BlindKey) -> tuple[int, int]:
    """Blinding check: correct guesses of `guess` rows (`version` letter, model in `note`;
    "no idea" counts as not correct) out of guesses made. Chance is 1/3."""
    made = correct = 0
    for r in rows:
        if r["row_type"] != "guess":
            continue
        made += 1
        if key.letters.get(r["unit"], {}).get(r["version"]) == r["note"]:
            correct += 1
    return correct, made


# ------------------------------------------------------------------ recommendation (11.4)


@dataclass
class ArmResult:
    model: str
    lessons_written: int
    structural_pass: bool
    central_accuracy_errors: int
    unit_scores: list[dict[str, str]] = field(default_factory=list)  # dimension -> score
    mean_cost_inr: float | None = None
    list_price: float = 0.0  # for the last tie-break (cheaper list price)

    def quality(self) -> float | None:
        means: list[float] = []
        for unit in self.unit_scores:
            scored = [int(unit[d]) for d in DIMENSIONS if unit.get(d) in SCORES[:4]]
            if scored:
                means.append(sum(scored) / len(scored))
        return sum(means) / len(means) if means else None

    def accuracy(self) -> float | None:
        scores = [int(u["accurate"]) for u in self.unit_scores if u.get("accurate") in SCORES[:4]]
        return sum(scores) / len(scores) if scores else None


@dataclass(frozen=True)
class Recommendation:
    model: str | None
    not_measured: tuple[str, ...]
    eligible: tuple[str, ...]
    not_worse: tuple[str, ...]
    reason: str


COST_TIE_INR = 0.01


def recommend(arms: Sequence[ArmResult], *, lessons: int = 3) -> Recommendation:
    """The pre-registered rule of 11.4. A recommendation, not the decision."""
    measured = [a for a in arms if a.lessons_written == lessons]
    missing = tuple(a.model for a in arms if a.lessons_written != lessons)
    eligible = [a for a in measured if a.structural_pass and a.central_accuracy_errors == 0]
    if not eligible:
        return Recommendation(
            None, missing, (), (), "no eligible arm: the pilot gives no evidence for any arm"
        )
    q_star = max(a.quality() or 0.0 for a in eligible)
    a_star = max(a.accuracy() or 0.0 for a in eligible)
    not_worse = [
        a
        for a in eligible
        if (a.quality() or 0.0) >= q_star - MARGIN and (a.accuracy() or 0.0) >= a_star - MARGIN
    ]
    costed = [a for a in not_worse if a.mean_cost_inr is not None]
    if not costed:
        return Recommendation(
            None,
            missing,
            tuple(a.model for a in eligible),
            tuple(a.model for a in not_worse),
            "no settled cost for a not-worse arm",
        )

    # 11.4 step 5: the lowest c_m; arms whose c_m is equal to it "to Rs 0.01" tie. Reading:
    # equal to Rs 0.01 means within Rs 0.01 of the lowest c_m (a tie group anchored at the
    # cheapest arm, not rounding, which could split two costs 0.002 apart across a boundary).
    lowest = min(a.mean_cost_inr or 0.0 for a in costed)
    tied = [a for a in costed if (a.mean_cost_inr or 0.0) - lowest <= COST_TIE_INR + 1e-9]

    def key(a: ArmResult) -> tuple[float, float, float]:
        return (-(a.quality() or 0.0), -(a.accuracy() or 0.0), a.list_price)

    best = min(tied, key=key)
    return Recommendation(
        best.model,
        missing,
        tuple(a.model for a in eligible),
        tuple(a.model for a in not_worse),
        "the cheapest not-worse arm (ties: Q, then A, then list price)",
    )
