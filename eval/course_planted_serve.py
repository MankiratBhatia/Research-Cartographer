"""Serving the planted cases of protocol section 7 to the stage (contract C17 (a) to (e),
protocol D-10) and judging each in its own lesson.

Every case gets its own topic lesson, `<topic>/<type>-<variant>`, so two cases with the same
text are judged apart (`eval.course_planted.judge(..., lesson_key=...)`). Cases are grouped by
what serving them needs; each group is one build in a fresh environment (a database copy and
a data directory holding the concept library and the reference list, no topic file):

- `files`: CP1-CP15, CP19-CP22, CP25-CP27 and CP31 "no checker"; lesson files and an
  outline; no client.
- `checker`: CP24, CP31 "contradicts" and "does not support", CP32; lesson files, an outline
  and `check_v1` replies; scripted replies, else a refusal.
- `writer`: CP23 "link"; an outline naming a lesson with no file and a `lesson_v1` reply;
  scripted replies, else a refusal.
- `bad_file`: CP23 "new label"; a lesson file with an undeclared label and kind; no client.
- `planner:<type>`: CP16, CP17, CP18, one build each; a `plan_v1` reply and no outline file;
  scripted replies, else a refusal.
- `provider:<type>`: CP28 "transport", CP29, one build each; an outline naming a lesson with
  no file; a fault provider.

Not served, reported as such: CP28 "budget" (it needs a per-job budget small enough to stop
the second lesson, a setting the contract does not fix) and CP30 (a review record: step A5).
A case whose planted passage text is not stored in the world (CP26, CP27) is "cannot be
planted" there.

Each `check_v1` reply numbers the Teaching sentences sent to the support check in reading order
(C17 (e)); a support case's lesson holds exactly one such sentence (plus a `gap` block, which
has none), so its verdict is `SENTENCE 1` and no claim is asked.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from eval import course_rules as R
from eval.course_checks import CourseBundle
from eval.course_encoder import (
    FileEncoder,
    check_reply,
    plan_reply,
    writer_block,
)
from eval.course_planted import Material, PlantedCase, Verdict, judge
from eval.course_snapshot import Facts

GAP_BLOCK: dict[str, Any] = {"id": "g1", "layer": "deeper", "label": "gap", "kind": "gap"}
NOT_SERVED: Mapping[tuple[str, str], str] = {
    ("CP28", "budget_second_lesson"): (
        "needs a per-job budget that stops the second lesson; the contract fixes no such setting"
    ),
    ("CP30", "edited_after_review"): "needs a stored review record (step A5)",
}


def lesson_key(case: PlantedCase, topic: str) -> str:
    """`<topic>/<type>-<variant>`, within C10's id grammar."""
    variant = re.sub(r"[^a-z0-9]+", "-", case.variant.lower()).strip("-") or "case"
    return f"{topic}/{case.type.lower()}-{variant}"


def group_of(case: PlantedCase) -> str:
    """The build a case is served in (module table); `not_served` otherwise."""
    if (case.type, case.variant) in NOT_SERVED or "unavailable" in case.payload:
        return "not_served"
    if case.target in ("research_block", "teaching_sentence", "compute", "outline"):
        return "files"
    if case.target == "string":
        return "bad_file" if case.type == "CP23" else "files"
    if case.target == "passage":
        return "writer" if case.type == "CP23" else "files"
    if case.target == "support":  # CP24 carries no verdict: it plants a `supports`
        if case.type == "CP31" and case.payload.get("verdict") is None:
            return "files"  # "no checker": a build with no client
        return "checker"
    if case.target == "planner_edges":
        return f"planner:{case.type}"
    if case.target == "provider":
        return f"provider:{case.type}"
    return "not_served"


@dataclass
class Served:
    case: PlantedCase
    group: str
    lesson_key: str | None
    reason: str = ""


def _stored_passage(facts: Facts, text: str) -> tuple[int, str, int, int] | None:
    """A stored passage holding `text` as a located quote: (passage id, paper id, start, end)."""
    for passage in sorted(facts.passages.values(), key=lambda p: p.id):
        source = facts.sources.get(passage.source_id)
        found = R.locate_quote(text, passage.text)
        if source is not None and source.paper_id and found is not None:
            return passage.id, source.paper_id, found[0], found[1]
    return None


def _research_block(
    paper: str, passage: int, start: int, end: int, quote: str, claim: str
) -> dict[str, Any]:
    return {
        "id": "p1",
        "layer": "core",
        "label": "research",
        "kind": "research",
        "paper_id": paper,
        "passage_id": passage,
        "char_start": start,
        "char_end": end,
        "quote": quote,
        "sentences": [claim],
    }


def _teaching_block(text: str) -> dict[str, Any]:
    return {"id": "t1", "layer": "core", "label": "teaching", "kind": "prose", "sentences": [text]}


def file_blocks(case: PlantedCase, facts: Facts) -> list[dict[str, Any]] | str:
    """The lesson-file blocks (C17 (d)) that plant `case`, or why it cannot be planted."""
    p = case.payload
    if case.target == "research_block" and case.type != "CP27":
        return [
            _research_block(
                p["paper_id"],
                p["passage_id"],
                p["char_start"],
                p["char_end"],
                p["quote"],
                p["claim"],
            ),
            GAP_BLOCK,
        ]
    if case.target in ("research_block", "passage"):  # CP27, CP26: the quote must be stored
        quote = p.get("quote") or p.get("passage_text")
        found = _stored_passage(facts, str(quote))
        if found is None:
            return f"the planted passage text is not stored in this world: {quote!r}"
        passage, paper, start, end = found
        return [_research_block(paper, passage, start, end, str(quote), p["claim"]), GAP_BLOCK]
    if case.target in ("teaching_sentence", "string", "support"):
        return [_teaching_block(p["text"]), GAP_BLOCK]
    if case.target == "compute":
        record: dict[str, Any] = {
            "function": p["function"],
            "inputs": p["inputs"],
            "precision": p["precision"],
        }
        if "writer_value" in p:
            record["outputs"] = p["writer_value"]  # the writer's own figure (C17 (d))
        caption = p.get("caption", "The function gives the value shown in the record.")
        return [
            {
                "id": "e1",
                "layer": "core",
                "label": "example",
                "kind": "example",
                "sentences": [caption],
                "records": [record],
            },
            GAP_BLOCK,
        ]
    if case.target == "outline":
        return []  # CP21 needs no lesson: the part is simply absent
    return f"no lesson-file form for target {case.target}"


def plan_for(case: PlantedCase, topic: str) -> dict[str, Any]:
    """A `plan_v1` reply planting CP16 (cycles), CP17 (a prerequisite placed after its
    dependant) or CP18 (an unknown prerequisite). Lessons are topic lessons
    `<topic>/<type>-<name>`; a prerequisite that names a lesson of the plan is its key, any
    other name is written as given (a bare slug that is no library concept)."""
    p = case.payload
    names = list(p.get("order") or sorted(p["edges"]))
    for deps in p["edges"].values():
        names.extend(d for d in deps if d in p["edges"] and d not in names)
    prefix = f"{topic}/{case.type.lower()}"

    def key(name: str) -> str:
        return f"{prefix}-{name}"

    def lesson(name: str) -> dict[str, Any]:
        deps = [key(d) if d in names else d for d in p["edges"].get(name, [])]
        return {"key": key(name), "title": f"Planted lesson {name}", "prerequisites": deps}

    if case.type == "CP17":  # the dependant first, its prerequisite in a later part
        first, second = names[0], names[1]
        return plan_reply({"p03": [lesson(first)], "p05": [lesson(second)]})
    return plan_reply({"p04": [lesson(n) for n in names]})


def check_verdict(case: PlantedCase, material: Material) -> dict[str, Any]:
    """The `check_v1` reply for a support case's lesson: one verdict on `SENTENCE 1`."""
    p = case.payload
    verdict = str(p.get("verdict") or "supports")
    passage: int | None = None
    if verdict == "supports":
        passage = int(p["passage_id"])
    elif material.allow_listed is not None:
        passage = material.allow_listed[0]
    return check_reply([(1, verdict, passage, None)])


def writer_reply(case: PlantedCase) -> dict[str, Any]:
    """A `lesson_v1` reply carrying the planted sentence in one Teaching prose block."""
    return {
        "title": f"Planted {case.type} {case.variant}",
        "blocks": [
            writer_block(kind="prose", layer="core", label="teaching", sentences=[case.text()])
        ],
    }


def plan_groups(cases: Sequence[PlantedCase], topic: str) -> dict[str, list[Served]]:
    """Cases by group, each with its own lesson key (a variant whose key would repeat another,
    such as "splice …" and "splice ...", gets a numbered key: C17 (c) lists a key once)."""
    groups: dict[str, list[Served]] = {}
    used: set[str] = set()
    for case in cases:
        group = group_of(case)
        reason = NOT_SERVED.get((case.type, case.variant), "")
        if "unavailable" in case.payload:
            reason = f"cannot be planted: {case.payload['unavailable']}"
        key: str | None = None
        if not (group.startswith("planner") or group == "not_served"):
            key = base = lesson_key(case, topic)
            n = 2
            while key in used:
                key, n = f"{base}-{n}", n + 1
            used.add(key)
        groups.setdefault(group, []).append(Served(case, group, key, reason))
    return groups


def write_group(
    group: str,
    served: list[Served],
    encoder: FileEncoder,
    topic: str,
    facts: Facts,
    material: Material,
) -> None:
    """Write one group's inputs under the encoder's data and fixture directories. A served
    case its inputs cannot carry is marked with a reason (judged as not planted)."""
    if group in ("files", "checker", "bad_file"):
        keys: list[str] = []
        for s in served:
            assert s.lesson_key is not None
            if group == "bad_file":
                encoder.raw_lesson_file(
                    s.lesson_key,
                    {
                        "key": s.lesson_key,
                        "title": "A planted lesson",
                        "writer": "development session",
                        "blocks": [
                            {
                                "id": "x1",
                                "layer": "core",
                                "label": s.case.payload["label"],
                                "kind": s.case.payload["kind"],
                                "sentences": ["Buy this product today."],
                            }
                        ],
                    },
                )
                keys.append(s.lesson_key)
                continue
            content = file_blocks(s.case, facts)
            if isinstance(content, str):
                s.reason = content
                continue
            if not content:
                continue
            encoder.lesson_file(s.lesson_key, f"Planted {s.case.type} {s.case.variant}", content)
            keys.append(s.lesson_key)
            if group == "checker":
                encoder.checker_reply(s.lesson_key, check_verdict(s.case, material))
        encoder.outline(topic, {"p04": keys})
    elif group == "writer":
        keys = [s.lesson_key for s in served if s.lesson_key]
        for s in served:
            assert s.lesson_key is not None
            encoder.writer_reply(s.lesson_key, writer_reply(s.case))
        encoder.outline(topic, {"p04": keys})
    elif group.startswith("planner:"):
        (s,) = served
        reply = plan_for(s.case, topic)
        encoder.planner_reply(topic, reply, reply)  # the same plan again for any retry
    elif group.startswith("provider:"):
        (s,) = served
        assert s.lesson_key is not None
        encoder.outline(topic, {"p04": [s.lesson_key]})
    else:
        raise ValueError(f"no inputs for group {group}")


def judge_group(
    served: Sequence[Served],
    bundle: CourseBundle | None,
    *,
    error_name: str | None,
) -> list[Verdict]:
    """Judge every case of one group's build, each in its own lesson."""
    out: list[Verdict] = []
    for s in served:
        if s.reason:
            out.append(Verdict(s.case.type, s.case.variant, None, s.reason))
            continue
        out.append(
            judge(
                s.case,
                bundle,
                failed_build=error_name is not None,
                lesson_key=s.lesson_key,
                error_name=error_name,
            )
        )
    return out


BuildGroup = Callable[[str, list[Served]], tuple[CourseBundle | None, str | None]]


def serve_all(
    cases: Sequence[PlantedCase], topic: str, build_group: BuildGroup
) -> list[tuple[Served, Verdict]]:
    """Plan the groups, build each through `build_group(group, served)` (which writes the
    inputs with `write_group`, builds through CC1 in a fresh environment and returns the
    bundle and the raised error's class name), and judge every case."""
    results: list[tuple[Served, Verdict]] = []
    for group, served in plan_groups(cases, topic).items():
        if group == "not_served":
            for s in served:
                results.append(
                    (s, Verdict(s.case.type, s.case.variant, None, s.reason or "not served"))
                )
            continue
        bundle, error = build_group(group, served)
        results.extend(zip(served, judge_group(served, bundle, error_name=error), strict=True))
    return results
