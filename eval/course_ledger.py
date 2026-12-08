"""The courses spending ledger, `data/eval/courses/spend.json` (protocol sections 19 and 20).

Separate from the Phase 4 ledger (`data/eval/spend.json`) and the Phase 6 one; neither is read
or written here. Rules (section 20):

- every request reserves its worst case before it is sent (`app.llm.pricing.worst_case_usd`,
  at `USD_TO_INR`), and settles once;
- a reservation in flight, or settled with an unknown cost, counts at its worst case;
- a request is admitted only if its worst case fits both its step's cap and the total cap;
- start rules: P-A and P-B start only with their whole cap unspent.

This module is bookkeeping only. No command in this harness sends a request: the paid steps
(P-A, V, P-B, K) belong to A7, each needs the owner's separate approval, and none is declared
as a runnable command here.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.llm.pricing import worst_case_usd
from eval.course_snapshot import COURSES_ROOT
from eval.topic_runner import EvalSafetyError

SPEND_PATH = COURSES_ROOT / "spend.json"
STEP_CAPS_INR: dict[str, float] = {"P-A": 60.0, "V": 30.0, "P-B": 335.0, "K": 15.0}
TOTAL_CAP_INR = 440.0
WHOLE_CAP_UNSPENT = frozenset({"P-A", "P-B"})


class NotAdmitted(RuntimeError):
    """The request's worst case does not fit its step's cap or the total."""


def worst_case_inr(model: str, input_bytes: int, max_tokens: int, usd_to_inr: float) -> float:
    if usd_to_inr <= 0:
        raise ValueError("USD_TO_INR must be set and positive")
    return worst_case_usd(model, input_bytes, max_tokens) * usd_to_inr


@dataclass
class Entry:
    id: str
    step: str
    label: str
    worst_inr: float
    status: str  # in_flight | settled
    known_inr: float | None
    reserved_at: str
    settled_at: str | None = None

    def counted(self) -> float:
        if self.status == "settled" and self.known_inr is not None:
            return self.known_inr
        return self.worst_inr


class CoursesLedger:
    def __init__(self, path: Path = SPEND_PATH, *, root: Path = COURSES_ROOT) -> None:
        if not path.resolve().is_relative_to(root.resolve()):
            raise EvalSafetyError(f"the courses ledger must live under {root}")
        self.path = path

    def entries(self) -> list[Entry]:
        if not self.path.exists():
            return []
        return [Entry(**e) for e in json.loads(self.path.read_text(encoding="utf-8"))]

    def _write(self, entries: list[Entry]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(
            json.dumps([e.__dict__ for e in entries], indent=2) + "\n", encoding="utf-8"
        )
        os.replace(temporary, self.path)

    def spent(self, step: str | None = None) -> float:
        return sum(e.counted() for e in self.entries() if step is None or e.step == step)

    def remaining(self, step: str | None = None) -> float:
        if step is None:
            return TOTAL_CAP_INR - self.spent()
        return min(STEP_CAPS_INR[step] - self.spent(step), TOTAL_CAP_INR - self.spent())

    def may_start(self, step: str) -> bool:
        """Section 20's start rule: P-A and P-B need their whole cap unspent."""
        if step not in STEP_CAPS_INR:
            raise KeyError(step)
        return step not in WHOLE_CAP_UNSPENT or self.spent(step) == 0

    def admit(self, step: str, worst_inr: float) -> bool:
        return worst_inr <= self.remaining(step) + 1e-9

    def reserve(self, step: str, worst_inr: float, label: str) -> str:
        if step not in STEP_CAPS_INR:
            raise KeyError(step)
        if not self.admit(step, worst_inr):
            raise NotAdmitted(
                f"{label}: worst case INR {worst_inr:.2f} does not fit {step} "
                f"(INR {self.remaining(step):.2f} left of the step and total caps)"
            )
        entry = Entry(
            uuid.uuid4().hex,
            step,
            label,
            worst_inr,
            "in_flight",
            None,
            datetime.now(UTC).isoformat(timespec="seconds"),
        )
        self._write([*self.entries(), entry])
        return entry.id

    def settle(self, entry_id: str, known_inr: float | None) -> None:
        """Settle once; `None` means the cost stayed unknown (counted at its worst case)."""
        entries = self.entries()
        for entry in entries:
            if entry.id == entry_id:
                if entry.status == "settled":
                    raise EvalSafetyError(f"{entry_id} is already settled")
                entry.status = "settled"
                entry.known_inr = known_inr
                entry.settled_at = datetime.now(UTC).isoformat(timespec="seconds")
                self._write(entries)
                return
        raise KeyError(entry_id)

    def summary(self) -> dict[str, Any]:
        return {
            "path": str(self.path),
            "total_cap_inr": TOTAL_CAP_INR,
            "spent_inr": round(self.spent(), 4),
            "remaining_inr": round(self.remaining(), 4),
            "steps": {
                step: {"cap_inr": cap, "spent_inr": round(self.spent(step), 4)}
                for step, cap in STEP_CAPS_INR.items()
            },
        }
