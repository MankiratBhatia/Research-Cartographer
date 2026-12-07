"""The 14-part course spine (protocol CS1, `contract_v1` section 3.1), frozen.

Every course has these parts, in this order, with these stable ids. A part with no lesson
shows the contract's Part Gap sentence (`app.learn.outline`). Changing a part is a protocol
and contract change, never an edit here.

Dependency rule: standard library only.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SpinePart:
    id: str
    title: str


SPINE: tuple[SpinePart, ...] = (
    SpinePart("p01", "Introduction and prerequisites"),
    SpinePart("p02", "Concepts and terminology"),
    SpinePart("p03", "Why it exists"),
    SpinePart("p04", "How it works, step by step"),
    SpinePart("p05", "Every important component"),
    SpinePart("p06", "Architecture and workflows"),
    SpinePart("p07", "Worked demonstrations"),
    SpinePart("p08", "Approaches and techniques"),
    SpinePart("p09", "Advantages, disadvantages and limitations"),
    SpinePart("p10", "Papers and the field's history"),
    SpinePart("p11", "Comparisons"),
    SpinePart("p12", "Open questions"),
    SpinePart("p13", "Applications"),
    SpinePart("p14", "Further reading and advanced path"),
)

PART_IDS: tuple[str, ...] = tuple(part.id for part in SPINE)
PART_INDEX: dict[str, int] = {part.id: i for i, part in enumerate(SPINE)}
