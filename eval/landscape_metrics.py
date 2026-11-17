"""Rates and summaries of the Phase 6 protocol (sections 6.1, 6.2, 8, 9 and 12).

Everything here is computed from recorded documents (`LandscapeDTO` JSON), their coverage and
the run's records; nothing calls the stage. Rates pool items over the in-scope topics with a
topic-level bootstrap (`eval.landscape_rules.pooled_rate`); every figure keeps its counts.

Evidence levels: every rate here is **Diagnostic**; the structural checks are "structural,
under Diagnostic" (section 1.1). No Phase 6 figure is verified or provisional.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from statistics import median
from typing import Any

import numpy as np

from app.landscape.dto import LandscapeDTO
from eval import landscape_rules as rules
from eval.landscape_checks import known_numbers

EVIDENCE = "Diagnostic"
STRUCTURAL = "Structural (under Diagnostic)"
COST_TARGET_INR = 15.0


def _entries(dto: LandscapeDTO) -> list[Mapping[str, Any]]:
    return list((dto.coverage.get("labels", {}) or {}).get("themes", []) or [])


def _vocab(entry: Mapping[str, Any]) -> rules.Vocabulary:
    supplied = entry.get("vocabulary") or {}
    return rules.Vocabulary.of([*supplied.get("concepts", []), *supplied.get("titles", [])])


@dataclass(frozen=True)
class ReplyRates:
    """One landscape's first-reply counts (M1 to M7), the evaluator's and the application's."""

    titles: int
    titles_violating: int  # evaluator (M1)
    titles_violating_app: int
    descriptions: int
    descriptions_violating: int  # evaluator (M2)
    descriptions_violating_app: int
    contrasts: int  # distinguishes_from clauses returned
    contrasts_violating: int  # evaluator, against the union of the two themes' vocabularies
    contrasts_violating_app: int
    contrasts_unresolved: int  # clauses whose contrasted theme is not recorded (not scored)
    label_retry: bool  # M3
    themes: int
    fallback_themes: int
    sentences: int  # first reply, application's split (M4, M5)
    invalid_cited: int  # evaluator's marker rule
    uncited: int
    invalid_cited_app: int
    uncited_app: int
    stripped: int  # M6: every status other than `kept`, `stripped_unsafe` included
    unsafe: int  # M6u, evaluator: every unsafe condition, numbers from the fact sheet
    unsafe_app: int  # M6u, application: status `stripped_unsafe`
    template: bool
    events: dict[str, int]  # M7: "section/kind" -> count
    disagreements: list[dict[str, Any]]  # where evaluator and application differ
    contract_failures: list[str]  # e.g. no `coverage.overview.sheet` (2026-11-17)


def reply_rates(dto: LandscapeDTO) -> ReplyRates:
    titles = t_bad = t_app = descs = d_bad = d_app = contrasts = c_bad = c_app = c_none = 0
    disagreements: list[dict[str, Any]] = []
    by_rank = {e.get("rank"): e for e in _entries(dto)}
    for entry in _entries(dto):
        raw = entry.get("raw")
        if not isinstance(raw, Mapping):
            continue
        vocab = _vocab(entry)
        for key in ("title", "description"):
            # A non-plain title or description makes the whole reply unusable (no record), so a
            # record holding one is an inconsistency, listed (2026-11-16).
            value = raw.get(key)
            if value is not None and not rules.plain_text(rules.collapse_whitespace(str(value))):
                disagreements.append(
                    {
                        "rank": entry.get("rank"),
                        "field": f"{key}_not_plain_but_recorded",
                        "text": value,
                        "evaluator": "unusable reply (no record expected)",
                        "application": "recorded",
                    }
                )
        if raw.get("title") is not None:
            titles += 1
            ours = rules.violates(str(raw["title"]), vocab)
            theirs = bool(raw.get("title_violations"))
            t_bad += ours
            t_app += theirs
            if ours != theirs:
                disagreements.append(
                    {
                        "rank": entry.get("rank"),
                        "field": "title",
                        "text": raw["title"],
                        "evaluator": rules.violations(str(raw["title"]), vocab),
                        "application": raw.get("title_violations"),
                    }
                )
        if raw.get("description") is not None:
            descs += 1
            ours = rules.violates(str(raw["description"]), vocab)
            theirs = bool(raw.get("description_violations"))
            d_bad += ours
            d_app += theirs
            if ours != theirs:
                disagreements.append(
                    {
                        "rank": entry.get("rank"),
                        "field": "description",
                        "text": raw["description"],
                        "evaluator": rules.violations(str(raw["description"]), vocab),
                        "application": raw.get("description_violations"),
                    }
                )
        if raw.get("distinguishes_from"):
            # The contrasted theme: the raw reply's cluster if recorded, else the shown
            # clause's `distinguishes_from_rank`; a dropped clause may have neither.
            other = raw.get("distinguishes_from_cluster", entry.get("distinguishes_from_rank"))
            theirs = bool(raw.get("distinguishes_from_violations"))
            if other is None or other not in by_rank:
                c_none += 1
            else:
                contrasts += 1
                union = vocab.union(_vocab(by_rank[other]))
                ours = rules.violates(str(raw["distinguishes_from"]), union)
                c_bad += ours
                c_app += theirs
                # A clause dropped for the plain-text rule may or may not be listed among its
                # violations (the contract does not say): no disagreement is drawn for one.
                plain = rules.plain_text(str(raw["distinguishes_from"]))
                if ours != theirs and plain:
                    disagreements.append(
                        {
                            "rank": entry.get("rank"),
                            "field": "distinguishes_from",
                            "text": raw["distinguishes_from"],
                            "evaluator": rules.violations(str(raw["distinguishes_from"]), union),
                            "application": raw.get("distinguishes_from_violations"),
                        }
                    )
    overview = dto.coverage.get("overview", {}) or {}
    allowed = overview.get("allowed_ids") or []
    replies = overview.get("replies") or []
    sentences = invalid = uncited = invalid_app = uncited_app = stripped = 0
    unsafe = unsafe_app = 0
    known = known_numbers(dto)
    contract_failures = [known.contract_failure] if known.contract_failure else []
    if replies:
        for s in replies[0].get("sentences", []):
            sentences += 1
            text = str(s.get("text", ""))
            found = rules.markers(text, allowed)
            invalid += bool(found.invalid)
            uncited += not found.well_formed
            status = s.get("status")
            invalid_app += status == "stripped_invalid"
            uncited_app += status == "stripped_uncited"
            unsafe_app += status == "stripped_unsafe"
            stripped += status != "kept"
            # Fully recomputable since 2026-11-17 (the sheet is in coverage): a status the
            # evaluator does not reproduce is a disagreement, never "unconfirmable".
            verdict = rules.sentence_status(text, allowed, known.numbers)
            unsafe += verdict == "stripped_unsafe"
            if verdict != status:
                disagreements.append(
                    {
                        "field": "sentence",
                        "text": s.get("text"),
                        "evaluator": verdict,
                        "application": status,
                    }
                )
    events = Counter(
        f"{e.get('section')}/{e.get('kind')}"
        for e in (dto.coverage.get("llm", {}) or {}).get("events", []) or []
    )
    return ReplyRates(
        titles=titles,
        titles_violating=t_bad,
        titles_violating_app=t_app,
        descriptions=descs,
        descriptions_violating=d_bad,
        descriptions_violating_app=d_app,
        contrasts=contrasts,
        contrasts_violating=c_bad,
        contrasts_violating_app=c_app,
        contrasts_unresolved=c_none,
        label_retry=bool((dto.coverage.get("labels", {}) or {}).get("retried")),
        themes=len(dto.themes),
        fallback_themes=sum(t.label_source == "fallback" for t in dto.themes),
        sentences=sentences,
        invalid_cited=invalid,
        uncited=uncited,
        invalid_cited_app=invalid_app,
        uncited_app=uncited_app,
        stripped=stripped,
        unsafe=unsafe,
        unsafe_app=unsafe_app,
        template=dto.overview_source == "template",
        events=dict(sorted(events.items())),
        disagreements=disagreements,
        contract_failures=contract_failures,
    )


def _rate(parts: Sequence[tuple[float, float]]) -> dict[str, Any]:
    return asdict(rules.pooled_rate(parts))


def pooled_reply_rates(per_topic: Mapping[str, ReplyRates]) -> dict[str, Any]:
    """M1 to M6 pooled over the given (in-scope) topics."""
    r = list(per_topic.values())
    m1 = rules.pooled_rate([(x.titles_violating, x.titles) for x in r])
    return {
        "evidence": EVIDENCE,
        "topics": len(r),
        "M1_title_violation": {
            **asdict(m1),
            "application": _rate([(x.titles_violating_app, x.titles) for x in r]),
            "target": rules.TITLE_VIOLATION_TARGET,
            "verdict": rules.verdict_upper(m1, rules.TITLE_VIOLATION_TARGET),
        },
        "M2_description_violation": {
            **_rate([(x.descriptions_violating, x.descriptions) for x in r]),
            "application": _rate([(x.descriptions_violating_app, x.descriptions) for x in r]),
        },
        "M2_distinguishes_from_violation": {
            **_rate([(x.contrasts_violating, x.contrasts) for x in r]),
            "application": _rate([(x.contrasts_violating_app, x.contrasts) for x in r]),
            "unresolved_clauses": sum(x.contrasts_unresolved for x in r),
        },
        "M3_label_retry": _rate([(float(x.label_retry), 1.0) for x in r]),
        "M3_fallback_theme": _rate([(x.fallback_themes, x.themes) for x in r]),
        "M4_invalid_citation": {
            **_rate([(x.invalid_cited, x.sentences) for x in r]),
            "application": _rate([(x.invalid_cited_app, x.sentences) for x in r]),
        },
        "M5_uncited_sentence": {
            **_rate([(x.uncited, x.sentences) for x in r]),
            "application": _rate([(x.uncited_app, x.sentences) for x in r]),
        },
        "M6_strip": _rate([(x.stripped, x.sentences) for x in r]),
        # Added 2026-11-16, diagnostic, no target. Since 2026-11-17 every condition is
        # recomputed (the fact sheet is in coverage); disagreements are listed per topic.
        "M6u_unsafe_sentence": {
            **_rate([(x.unsafe, x.sentences) for x in r]),
            "application": _rate([(x.unsafe_app, x.sentences) for x in r]),
            "status_disagreements": sum(
                1 for x in r for d in x.disagreements if d.get("field") == "sentence"
            ),
        },
        "contract_failures": {
            k: v.contract_failures for k, v in per_topic.items() if v.contract_failures
        },
        "M6_template": _rate([(float(x.template), 1.0) for x in r]),
        "M7_events": dict(sum((Counter(x.events) for x in r), Counter())),
    }


# ------------------------------------------------------------------- structural rolls


def structural_summary(
    topics: Sequence[Mapping[str, Any]], in_scope: Sequence[str]
) -> dict[str, Any]:
    """S1 to S19 across landscapes: passes, failures, not-applicable; the S1 share in range and
    the S3 mean silhouette with intervals over the in-scope topics; the "every landscape"
    verdicts of S18 and S19 (section 12, 2026-11-17)."""
    counts: dict[str, Counter[str]] = {}
    for topic in topics:
        for check in topic.get("checks", {}).values():
            state = {True: "passed", False: "failed", None: "not_applicable"}[check["passed"]]
            counts.setdefault(check["id"], Counter())[state] += 1
    built = [t for t in topics if t.get("checks")]
    scoped = [t for t in built if t["topic"] in set(in_scope)]
    sil = [t["checks"]["S3"]["details"].get("evaluator") for t in scoped if "S3" in t["checks"]]
    sil_values = [float(s) for s in sil if s is not None]
    mean = rules.mean_interval(sil_values)
    in_range = [
        float(rules.THEMES_MIN <= t["checks"]["S1"]["details"]["themes"] <= rules.THEMES_MAX)
        for t in built
        if "S1" in t["checks"]
    ]
    return {
        "evidence": STRUCTURAL,
        "by_check": {k: dict(v) for k, v in sorted(counts.items())},
        "S1_share_in_range_all_built": asdict(rules.pooled_rate([(x, 1.0) for x in in_range])),
        "S1_verdict": "met"
        if in_range and all(in_range)
        else "missed"
        if in_range
        else "not measured",
        **{f"{c}_verdict": _every_landscape(built, c) for c in ("S18", "S19")},
        "S3_mean_silhouette_in_scope": {
            **asdict(mean),
            "target": rules.SILHOUETTE_TARGET,
            "verdict": rules.verdict_lower(mean, rules.SILHOUETTE_TARGET),
            "note": "separation in bge-small space only; k was chosen to maximise it (P6-D14)",
        },
    }


def _every_landscape(built: Sequence[Mapping[str, Any]], check: str) -> str:
    """Section 12's "met if every landscape": no partial credit; a built landscape without the
    check counts against it."""
    if not built:
        return "not measured"
    ok = all(t["checks"].get(check, {}).get("passed") is True for t in built)
    return "met" if ok else "missed"


def planted_summary(outcomes: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Per planted type: cases, applicable cases and the share handled as expected."""
    by_type: dict[str, dict[str, Any]] = {}
    for o in outcomes:
        row = by_type.setdefault(
            o["type"],
            {
                "cases": 0,
                "applicable": 0,
                "as_expected": 0,
                "expected_caught": o["expected_caught"],
            },
        )
        row["cases"] += 1
        if o["applicable"]:
            row["applicable"] += 1
            row["as_expected"] += bool(o["handled_as_expected"])
    for row in by_type.values():
        row["share_as_expected"] = (
            row["as_expected"] / row["applicable"] if row["applicable"] else None
        )
    return dict(sorted(by_type.items(), key=lambda kv: int(kv[0][1:])))


# ----------------------------------------------------------------------------- cost


def landscape_worst_inr(
    requests: Sequence[Mapping[str, Any]], usd_to_inr: float, *, per_section: int = 8
) -> float | None:
    """A landscape's worst case from real request sizes: `per_section` requests (2 logical
    calls x 4 attempts) at the largest label request seen, plus as many at the largest
    overview request seen. None if a section was never seen."""
    worst: dict[str, float] = {}
    for r in requests:
        section = "label" if str(r["purpose"]).startswith("label") else "overview"
        worst[section] = max(worst.get(section, 0.0), float(r["worst_case_usd"]))
    if set(worst) != {"label", "overview"}:
        return None
    return per_section * (worst["label"] + worst["overview"]) * usd_to_inr


def cost_bound(extraction_inr: float | None, landscape_worst: float | None) -> dict[str, Any]:
    """M9 as an upper bound (section 8): recorded extraction cost + landscape worst case."""
    if extraction_inr is None or landscape_worst is None:
        return {"bound_inr": None, "verdict": "not measured"}
    bound = extraction_inr + landscape_worst
    return {
        "extraction_inr": extraction_inr,
        "landscape_worst_inr": landscape_worst,
        "bound_inr": bound,
        "within_target": bound <= COST_TARGET_INR,
    }


def latency(seconds: Sequence[float]) -> dict[str, Any]:
    """M10: p50 and p95 of build wall-clock times (diagnostic)."""
    if not seconds:
        return {"n": 0, "p50": None, "p95": None}
    return {
        "n": len(seconds),
        "p50": float(median(seconds)),
        "p95": float(np.quantile(np.array(seconds, dtype=float), 0.95)),
    }
