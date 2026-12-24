"""ranking.py owns the order of ranked scenarios (related: issue #479).

Unit tests of the pure builder. The rows here are bare dicts because the
builder is a pure function of already-evaluated rows; that the real command
ranks real engine output this way is proved in
``test_compare_scenarios_ranking.py``.
"""
import math

import pytest

from objective import MAX_AFTER_TAX_ESTATE, MAX_NET_BENEFIT
from ranking import UnrankableRowError, rank_results


def _row(label, score, *, exhausted=False, objective=MAX_NET_BENEFIT, **extra):
    return {"label": label, "objective_name": objective.name,
            "objective_score": score, "exhausted": exhausted, **extra}


def _labels(ranking):
    return [row.result["label"] for row in ranking.rows]


def test_higher_score_ranks_first_and_each_row_carries_its_verdict():
    low, high = _row("low", 100_000), _row("high", 200_000)

    ranking = rank_results([low, high], MAX_NET_BENEFIT)

    assert ranking.objective is MAX_NET_BENEFIT
    assert [(r.rank, r.score, r.exhausted) for r in ranking.rows] == [
        (1, 200_000, False), (2, 100_000, False)]
    assert ranking.rows[0].result is high
    assert ranking.rows[1].result is low


def test_exhausted_plan_ranks_below_every_solvent_one():
    ranking = rank_results([
        _row("broke_high", 900_000, exhausted=True),
        _row("solvent_negative", -50_000),
        _row("broke_low", 10_000, exhausted=True),
        _row("solvent", 100_000),
    ], MAX_NET_BENEFIT)
    assert _labels(ranking) == ["solvent", "solvent_negative", "broke_high", "broke_low"]
    assert [r.exhausted for r in ranking.rows] == [False, False, True, True]


def test_ties_keep_input_order():
    ranking = rank_results(
        [_row(n, 100_000) for n in ("first", "second", "third")], MAX_NET_BENEFIT)
    assert _labels(ranking) == ["first", "second", "third"]


def test_a_score_of_zero_is_a_score():
    ranking = rank_results([_row("minus", -1.0), _row("zero", 0.0)], MAX_NET_BENEFIT)
    assert _labels(ranking) == ["zero", "minus"]


def test_no_rows_is_an_empty_ranking():
    assert rank_results([], MAX_NET_BENEFIT).rows == ()


def test_row_without_an_objective_score_raises():
    """(c) net_benefit is right there on the row, and must not be used."""
    row = _row("unscored", 1.0, net_benefit=500_000)
    del row["objective_score"]
    with pytest.raises(UnrankableRowError, match="unscored.*objective_score"):
        rank_results([_row("scored", 1.0), row], MAX_NET_BENEFIT)


@pytest.mark.parametrize("score", [None, math.nan, math.inf, -math.inf, "1", True])
def test_a_score_that_is_not_a_finite_number_raises(score):
    with pytest.raises(UnrankableRowError, match="objective_score"):
        rank_results([_row("bad", score)], MAX_NET_BENEFIT)


def test_row_scored_under_another_objective_raises():
    with pytest.raises(UnrankableRowError,
                       match="max_net_benefit.*max_after_tax_estate"):
        rank_results([_row("other", 1.0)], MAX_AFTER_TAX_ESTATE)


@pytest.mark.parametrize("missing", ["objective_name", "exhausted"])
def test_row_missing_a_ranking_fact_raises(missing):
    """DP#32: a row that never says whether its money runs out is unknown, not
    solvent; one that never names its objective is unknown, not a match."""
    row = _row("partial", 1.0)
    del row[missing]
    with pytest.raises(UnrankableRowError, match=missing):
        rank_results([row], MAX_NET_BENEFIT)


def test_an_exhausted_verdict_that_is_not_a_boolean_raises():
    with pytest.raises(UnrankableRowError, match="exhausted.*None"):
        rank_results([_row("unsure", 1.0, exhausted=None)], MAX_NET_BENEFIT)
