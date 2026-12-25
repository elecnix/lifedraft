"""Issue #717: the yearly check on forced withdrawals took rounding for lost money.

One Monte Carlo path of the two-adult example grows to quadrillions of dollars,
where a floating-point number is no longer exact to the dollar. The check
allowed $1 at any size, so compare-scenarios stopped before writing its files.
"""

import csv
import sys
from pathlib import Path

import pytest

import output_paths
import simulate
import trajectory_invariants
from test_issue_601_lif_minimum_reaches_household import START, _run
from trajectory_invariants import run_invariant

EXAMPLE = (Path(__file__).resolve().parent.parent
           / "examples/lifedraft/minimal-two-adult/input.json")


def _breaches(results):
    return run_invariant("forced_withdrawals_accounted", results, {"start_year": START})


def _gaps(results):
    return [abs(r.forced_rrif_withdrawal + r.lif_withdrawal - r.forced_withdrawal_tax
                - r.forced_withdrawal_to_spending - r.forced_withdrawal_reinvested)
            for r in results]


def test_the_two_adult_example_finishes_when_a_path_reaches_quadrillions(
        tmp_path, monkeypatch, capsys):
    """The whole command, with two changes to save time. At the higher volatility,
    path 9 of the third plan returns 93% a year; the default needs hundreds of
    paths to get that far. The grid keeps the plans around the best one, because
    ranking all 4,320 takes over ten minutes.
    """
    build = simulate.build_all_overlays

    def around_the_best(*args, **options):
        kept = [c for c in build(*args, **options)
                if c["overlay"].label.startswith(
                    "Primary promoted to director | Renewal: ")
                and c["overlay"].retirement_age == 70
                and c["overlay"].cash_out == 100_000
                and c["overlay"].resp_cash_out == 0
                and c["overlay"].use_readvanceable]
        assert len(kept) >= 3, "Monte Carlo tests the three best plans"
        return kept

    check = trajectory_invariants._REGISTRY["forced_withdrawals_accounted"]
    largest_gap = 0.0

    def watched(results, ctx):
        nonlocal largest_gap
        largest_gap = max(largest_gap, *_gaps(results))
        return check(results, ctx)

    monkeypatch.setitem(
        trajectory_invariants._REGISTRY, "forced_withdrawals_accounted", watched)
    monkeypatch.setattr(simulate, "build_all_overlays", around_the_best)
    # Even an absolute path makes the command create its folder in the real home.
    monkeypatch.setattr(output_paths, "CACHE_DIR", str(tmp_path))
    exported = tmp_path / "ranking.csv"
    monkeypatch.setattr(sys, "argv", ["compare-scenarios", "--input", str(EXAMPLE),
                                      "--csv", str(exported),
                                      "--mc", "11", "--return-sigma", "0.3"])
    simulate.main()

    printed = capsys.readouterr().out
    assert "MONTE CARLO: 11 stochastic paths" in printed
    with open(exported, newline="") as f:
        assert len(list(csv.DictReader(f))) >= 3
    assert largest_gap > 1.0, (
        "no path rounds by more than $1 any more, so finishing proves nothing about "
        "the check; the tests below still do. Fixing #606 would cause this, and so "
        "would a change in the plans or in the order of the random draws")


@pytest.mark.parametrize("lif", [500_000.0, 1e18 / 7])
def test_rounding_in_very_large_balances_is_not_lost_money(lif):
    """The run checks itself: before #717 it raised InvariantBreachedError. With
    the ordinary LIF, only the size of the other savings explains the rounding."""
    results = _run(lif, non_reg=1e18 / 3)
    assert results[0].non_reg_balance == pytest.approx(1e18 / 3)
    assert max(_gaps(results)) > 1.0, "no rounding above $1, so this proves nothing"
    assert _breaches(results) == []


def test_a_real_loss_in_very_large_balances_is_still_caught():
    results = _run(1e18 / 7, non_reg=1e18 / 3)
    results[3].forced_withdrawal_reinvested *= 1 - 1e-6
    assert [v.year for v in _breaches(results)] == [START + 3]


@pytest.mark.parametrize("non_reg", [0.0, 50_000_000.0, 5e13])
def test_two_missing_dollars_are_caught(non_reg):
    results = _run(non_reg=non_reg)
    assert results[0].non_reg_balance == pytest.approx(non_reg)
    assert _breaches(results) == []
    assert results[3].forced_withdrawal_tax > 2
    results[3].forced_withdrawal_tax -= 2
    assert [v.year for v in _breaches(results)] == [START + 3]
