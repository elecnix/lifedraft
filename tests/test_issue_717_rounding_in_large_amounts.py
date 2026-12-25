"""Issue #717: the yearly check on forced withdrawals took rounding for lost money.

A balance of quadrillions of dollars is no longer exact to the dollar, and the
check allowed $1 at any size. In both shipped examples, a Monte Carlo path grew
that large, until each year of a path drew its own return (#606). A document can
still declare such amounts, or such a return.
"""

import json
from types import SimpleNamespace

import pytest

import input_contract
import simulate
from test_issue_601_lif_minimum_reaches_household import EXAMPLE, START, _run
from trajectory_invariants import run_invariant

# The highest of the 1,500 returns that compare-scenarios drew by itself for this
# example, when a path kept one return for all its years: path 847, in the second
# plan (seed 42, mean 6%, volatility 15%).
RETURN_OF_PATH_847 = 0.6885108050594926
PLAN_OF_PATH_847 = (
    "Current income | Current mortgage rate | Refinance to 80% LTV | "
    "No Readvancing (Baseline) | SM: Yes | Deduction: Immediate | Retire @ 70")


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


def test_a_plan_of_the_shipped_example_finishes_at_path_847s_return(tmp_path):
    """The document declares the return, as a fixed yearly rate. The run checks
    itself: before #717 it raised InvariantBreachedError for 2074 and 2075."""
    doc = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    doc["assumptions"]["return_model"] = {"type": "fixed", "rate": RETURN_OF_PATH_847}
    document = tmp_path / "input.json"
    document.write_text(json.dumps(doc), encoding="utf-8")
    household = input_contract.load_and_map(str(document))
    plan, = [c for c in simulate.build_all_overlays(
                 household, simulate.discover_anchors(household))
             if c["overlay"].label == PLAN_OF_PATH_847]
    row = simulate.evaluate_overlay(
        household, plan["overlay"], strategy_alloc=plan["strategy_alloc"])
    results = [SimpleNamespace(**year) for year in row["year_by_year"]]
    assert len(results) == 50
    assert max(_gaps(results)) > 1.0, "no rounding above $1, so this proves nothing"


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
