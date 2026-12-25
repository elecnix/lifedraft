"""ranking.py owns the order of ranked scenarios (related: issue #479).

Unit tests of the pure builder. The rows here are bare dicts because the
builder is a pure function of already-evaluated rows; that the real command
ranks real engine output this way is proved in
``test_compare_scenarios_ranking.py``.
"""
import math

import pytest

from decumulation import ranking_key
from objective import MAX_AFTER_TAX_ESTATE, MAX_NET_BENEFIT
from ranking import UnrankableRowError, rank_results


def _row(label, score, *, exhausted=False, unpaid=None, objective=MAX_NET_BENEFIT, **extra):
    """``unpaid`` is the total of the bills left unpaid by a ruined plan."""
    return {"label": label, "objective_name": objective.name,
            "objective_score": score, "exhausted": exhausted,
            "ruined": unpaid is not None,
            "solvency": {"uncovered_shortfall": 0.0 if unpaid is None else unpaid}, **extra}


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


@pytest.mark.parametrize("missing", ["objective_name", "exhausted", "ruined"])
def test_row_missing_a_ranking_fact_raises(missing):
    """DP#32: a row that never says whether its money runs out is unknown, not
    solvent; one that never names its objective is unknown, not a match."""
    row = _row("partial", 1.0)
    del row[missing]
    with pytest.raises(UnrankableRowError, match=missing):
        rank_results([row], MAX_NET_BENEFIT)


@pytest.mark.parametrize("verdict", ["exhausted", "ruined"])
def test_a_verdict_that_is_not_a_boolean_raises(verdict):
    with pytest.raises(UnrankableRowError, match=f"{verdict}.*None"):
        rank_results([{**_row("unsure", 1.0), verdict: None}], MAX_NET_BENEFIT)


# ── Unpaid bills decide the place before the score does (#822) ──────────────

def test_plans_rank_by_what_they_fail_to_pay_before_their_score():
    ranking = rank_results([
        _row("unpaid_and_short", 900_000, exhausted=True, unpaid=5_000.0),
        _row("unpaid", 800_000, unpaid=6_000.0),
        _row("short_low", 10_000, exhausted=True),
        _row("short_high", 700_000, exhausted=True),
        _row("pays_low", -50_000),
        _row("pays_high", 100_000),
    ], MAX_NET_BENEFIT)
    assert _labels(ranking) == [
        "pays_high", "pays_low", "short_high", "short_low", "unpaid_and_short", "unpaid"]


def test_the_smallest_unpaid_total_comes_first_and_equal_totals_follow_the_score():
    ranking = rank_results([
        _row("most_unpaid", 900_000, unpaid=9_000.0),
        _row("equal_low", 100_000, unpaid=2_000.0),
        _row("equal_high", 200_000, unpaid=2_000.0),
        _row("least_unpaid", -50_000, unpaid=1_000.0),
    ], MAX_NET_BENEFIT)
    assert _labels(ranking) == ["least_unpaid", "equal_high", "equal_low", "most_unpaid"]


def test_totals_equal_to_the_cent_follow_the_score():
    """Two sums of the same bills can differ by a billionth."""
    ranking = rank_results([
        _row("low", 100_000, unpaid=2_000.0),
        _row("high", 200_000, unpaid=2_000.000000001),
    ], MAX_NET_BENEFIT)
    assert _labels(ranking) == ["high", "low"]


@pytest.mark.parametrize("unpaid, exhausted, expected", [
    (0.009, False, ["edge", "pays", "short"]),
    (0.01, False, ["pays", "short", "edge"]),
    (0.009, True, ["pays", "edge", "short"]),
    (0.01, True, ["pays", "short", "edge"]),
])
def test_less_than_one_cent_unpaid_counts_as_nothing(unpaid, exhausted, expected):
    """0.009 rounds to one cent, so the limit is compared and never rounded."""
    ranking = rank_results([
        _row("edge", 900_000, exhausted=exhausted, unpaid=unpaid),
        _row("short", 500_000, exhausted=True),
        _row("pays", 100_000),
    ], MAX_NET_BENEFIT)
    assert _labels(ranking) == expected


@pytest.mark.parametrize("solvency", [
    None, {}, {"uncovered_shortfall": None}, {"uncovered_shortfall": math.nan},
    {"uncovered_shortfall": True}])
def test_a_ruined_plan_without_its_unpaid_total_raises(solvency):
    row = {**_row("unknown", 1.0, unpaid=1.0), "solvency": solvency}
    with pytest.raises(UnrankableRowError, match="unknown.*uncovered_shortfall"):
        rank_results([row], MAX_NET_BENEFIT)
    with pytest.raises(UnrankableRowError, match="unknown.*uncovered_shortfall"):
        ranking_key(row, 1.0)


def test_what_counts_when_the_unpaid_bills_are_not_known():
    """The key lets a row without ``ruined`` pass, ``rank_results`` refuses it, and
    a plan that was never checked ranks above one with unpaid bills in both."""
    unpaid = _row("unpaid", 900_000, unpaid=1.0)
    never_checked = _row("never_checked", 0.0, solvency={
        "engaged": False, "uncovered_shortfall": 0.0})
    no_verdict = _row("no_verdict", 0.0)
    del no_verdict["ruined"]

    def first_by_key(*rows):
        return max(rows, key=lambda r: ranking_key(r, 0.0))["label"]

    assert first_by_key(unpaid, no_verdict) == "no_verdict"
    assert first_by_key(unpaid, {"label": "only_a_label"}) == "only_a_label"
    with pytest.raises(UnrankableRowError, match="no_verdict.*'ruined'"):
        rank_results([unpaid, no_verdict], MAX_NET_BENEFIT)
    assert first_by_key(unpaid, never_checked) == "never_checked"
    assert _labels(rank_results([unpaid, never_checked], MAX_NET_BENEFIT)) == [
        "never_checked", "unpaid"]
