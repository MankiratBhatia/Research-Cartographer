"""The shapes of the two model replies of Phase 6 (plan sections 12.2 and 12.3).

Part of the scoring contract (`docs/EVALUATION_PROTOCOL_PHASE_6.md`, section 3): the
evaluation harness scripts replies in these shapes, so a change here is a change to that
contract. These are the shapes only. Whether a reply is acceptable (closed vocabulary, word
and sentence limits, citation markers) is decided by the labeller and the narrator, never by
the schema: the provider cannot enforce those rules, and a rejected reply must be recorded.

Dependency rule: Pydantic only.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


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
