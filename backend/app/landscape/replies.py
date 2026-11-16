"""The shapes of the two model replies of Phase 6 (plan sections 12.2 and 12.3).

Part of the scoring contract (`docs/EVALUATION_PROTOCOL_PHASE_6.md`, section 3): the
evaluation harness scripts replies in these shapes, so a change here is a change to that
contract. These are the shapes only. Whether a reply is acceptable (closed vocabulary, word
and sentence limits, citation markers) is decided by the labeller and the narrator, never by
the schema: the provider cannot enforce those rules, and a rejected reply must be recorded.

`fault_places` names where a reply broke its shape without quoting the reply: a key the
model invented is reported as `(unknown field)`, never by its name, so reply text cannot
reach a log or the next request through an error message.

Dependency rule: Pydantic only.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, ValidationError

UNKNOWN_FIELD = "(unknown field)"
MAX_FAULT_PLACES = 10


class _Reply(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ThemeLabel(_Reply):
    cluster: int  # the cluster number shown in the fact sheet: the theme's rank, from 1
    title: str
    description: str
    distinguishes_from: str | None = None  # one clause; optional
    distinguishes_from_cluster: int | None = None  # the cluster that clause contrasts with


class LabelReply(_Reply):
    """`label_v1`: one entry per cluster of the fact sheet, each cluster exactly once."""

    themes: list[ThemeLabel]


class OverviewReply(_Reply):
    """`overview_v1`: Markdown paragraphs; every sentence ends with `[arXiv:ID]` markers."""

    overview_md: str


def _field_names(model: type[BaseModel], seen: set[type[BaseModel]]) -> set[str]:
    if model in seen:
        return set()
    seen.add(model)
    names = set(model.model_fields)
    for field in model.model_fields.values():
        for nested in _models_in(field.annotation):
            names |= _field_names(nested, seen)
    return names


def _models_in(annotation: object) -> list[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return [annotation]
    return [m for arg in getattr(annotation, "__args__", ()) for m in _models_in(arg)]


def fault_places(exc: ValidationError, model: type[BaseModel]) -> str:
    """Where a reply broke `model`'s shape: dotted paths made only of list indexes and the
    model's own field names (anything else reads `(unknown field)`), sorted, at most 10."""
    known = _field_names(model, set())
    places = set()
    for error in exc.errors():
        parts = [
            str(part) if isinstance(part, int) or part in known else UNKNOWN_FIELD
            for part in error["loc"]
        ]
        places.add(".".join(parts) or "(top level)")
    return ", ".join(sorted(places)[:MAX_FAULT_PLACES])
