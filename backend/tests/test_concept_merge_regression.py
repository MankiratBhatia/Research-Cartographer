"""Concept-merge regression suite (protocol section 8.2, P5-D7). NOT EVIDENCE.

This test fails CI when a merge decision recorded at the Phase 5 system freeze changes, or when a
cross-kind trap pair merges at the embedding stage. It replays the embedding stage from the
vectors stored in `eval/regression/concept_merge_regression.npz`, so no model is loaded.

It asserts no precision figure and no threshold on one, and nothing computed here may be
reported: the pairs are SciCo train pairs the threshold was tuned on, there are far too few for
an interval, and the expected values are the frozen system's own decisions, not expert labels.
The count of recorded decisions that disagree with the expert labels is printed, never asserted.
"""

from __future__ import annotations

import pytest
from eval.regression_suite import SUITE, VECTORS, check


def test_merge_decisions_match_the_frozen_snapshot(capsys: pytest.CaptureFixture[str]):
    if not SUITE.exists() or not VECTORS.exists():
        pytest.skip(
            "the regression snapshot does not exist yet: it is written once, at the Phase 5 "
            "system freeze (protocol section 15, step 7), by `python -m eval.regression_suite "
            "snapshot --threshold <t*> --yes`"
        )
    from eval.merge_run import bind_resolver

    result = check(bind_resolver())  # no model is loaded: the vectors are replayed
    with capsys.disabled():
        print(
            f"\nregression suite: {result.disagree_with_experts} recorded decisions differ from "
            "the SciCo expert labels (information only, never gated on; not evidence)"
        )
    assert result.changed == (), "merge decisions changed:\n" + "\n".join(result.changed)
    assert result.trap_embedding_merges == (), "cross-kind embedding merges:\n" + "\n".join(
        result.trap_embedding_merges
    )
