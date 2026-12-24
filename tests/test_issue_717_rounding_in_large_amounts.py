"""Issue #717: the yearly check on forced withdrawals took rounding for lost money.

A balance of quadrillions of dollars is no longer exact to the dollar, and the
check allowed $1 at any size. One Monte Carlo path of the two-adult example grew
that large, until each year of a path drew its own return (#606). A document can
still declare such amounts.
"""

import pytest

from test_issue_601_lif_minimum_reaches_household import START, _run
from trajectory_invariants import run_invariant


def _breaches(results):
    return run_invariant("forced_withdrawals_accounted", results, {"start_year": START})


def _gaps(results):
    return [abs(r.forced_rrif_withdrawal + r.lif_withdrawal - r.forced_withdrawal_tax
                - r.forced_withdrawal_to_spending - r.forced_withdrawal_reinvested)
            for r in results]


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
