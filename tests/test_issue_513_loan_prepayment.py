#!/usr/bin/env python3
"""Issue #513: no dollar can be declared as a repayment of loan principal.

``decisions.loan_prepayments[]`` is the declarable lever: an amount, a date, a
funding source, aimed at ONE liability by id. These tests drive the real engine
(``FamilySimulation.run()``) through the input contract, never engine state
built by hand, and use fabricated round figures with role-based ids (DP#4/15).

* a prepayment from savings lowers the target's principal in the fold, lowers
  the year's contributions by the same dollars (money conserved) and the interest
  saved follows from the lower balance in every later year;
* the sources the engine cannot price through its account rules (a non-
  registered sale, a TFSA or RRSP withdrawal) are refused at load, naming the
  source, rather than accepted and ignored;
* every declaration the engine cannot honour is refused at load, naming the id /
  source / kind -- never accepted and ignored (DP#32).
"""
import copy
import json
import logging
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "architecture"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import countries.canada  # noqa: F401 -- registers the Canada jurisdiction providers

import contract_errors
import contract_schema
import input_contract as ic
import sweep
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_dp_income_scenario_reaches_engine import _two_generation_subset
from trajectory_invariants import assert_run_invariants

LINE_RATE = 0.047
OPENING_LINE = 60_000
PREPAY = 20_000
PREPAY_YEAR = 2028


def _doc(prepayment=None, *, target="heloc_main"):
    """The two-generation example with the heloc drawn to ``OPENING_LINE`` at
    the issue's 4.70%; ``prepayment`` (an arm from ``_arm``) is declared against
    ``target``, or nothing is declared when it is None."""
    with open(contract_schema.EXAMPLE_PATH) as fh:
        doc = _two_generation_subset(json.load(fh))
    for liab in doc["liabilities"]:
        if liab["id"] == "heloc_main":
            liab["balance"] = {"amount": OPENING_LINE, "as_of": "2026-06-30"}
            liab["rate"] = LINE_RATE
    if prepayment is not None:
        doc["decisions"]["loan_prepayments"] = [
            {"id": "pay_line", "target": target, **prepayment}]
    return doc


def _arm(source="savings", amount=PREPAY, year=PREPAY_YEAR):
    return {"amount": amount, "on": f"{year}-03-01", "source": source}


def _run(doc):
    logging.disable(logging.WARNING)
    try:
        cfg = SimulationConfig.from_dict(ic.to_internal_config(doc))
        results = FamilySimulation(cfg).run()
        assert_run_invariants(results, cfg)
        return results
    finally:
        logging.disable(logging.NOTSET)


START_YEAR = 2026


def _at(results, calendar_year):
    """The YearResult of a calendar year (results[0] is the as_of year)."""
    return results[calendar_year - START_YEAR]


def _net_worth(r):
    return r.total_assets - r.total_debt


# -- (a) a cash prepayment reaches the fold ---------------------------------

def test_cash_prepayment_lowers_the_line_and_the_interest_follows():
    base = _run(_doc(None))
    prepaid = _run(_doc(_arm("savings")))

    before = PREPAY_YEAR - 1
    assert _at(prepaid, before).heloc_balance == pytest.approx(
        _at(base, before).heloc_balance)

    # The year of the prepayment: the line is lower by the amount, less the
    # RRSP refund the displaced contributions no longer earn (that refund
    # pays this same line down every year, so a smaller contribution pays
    # down less). Both terms are read off the engine's own results.
    y_b, y_p = _at(base, PREPAY_YEAR), _at(prepaid, PREPAY_YEAR)
    refund_lost = y_b.rrsp_tax_savings - y_p.rrsp_tax_savings
    lower_by = y_b.heloc_balance - y_p.heloc_balance
    assert lower_by == pytest.approx(PREPAY - refund_lost, abs=0.01)
    assert y_p.loan_prepayment == pytest.approx(PREPAY)
    assert y_b.loan_prepayment == 0.0

    # Money conserved: the dollars left the year's contributions.
    assert (y_b.contributions_total - y_p.contributions_total
            ) == pytest.approx(PREPAY, abs=0.01)

    # The interest saved follows from the lower balance the next year opens at.
    nxt_b, nxt_p = _at(base, PREPAY_YEAR + 1), _at(prepaid, PREPAY_YEAR + 1)
    assert (nxt_b.heloc_interest_charged - nxt_p.heloc_interest_charged
            ) == pytest.approx(lower_by * LINE_RATE, rel=1e-6)

    assert prepaid[-1].total_debt < base[-1].total_debt
    assert _net_worth(prepaid[-1]) != pytest.approx(_net_worth(base[-1]))


def test_closed_end_loan_prepayment_lowers_balance_and_interest():
    """The same lever reaches a car loan: its balance falls by the amount in
    the year, and the interest it charges afterwards is lower."""
    base = _run(_doc(None))
    prepaid = _run(_doc(_arm(amount=3_000, year=2027), target="car_loan_p2"))
    y_b, y_p = _at(base, 2027), _at(prepaid, 2027)
    assert y_b.consumer_loan_balance - y_p.consumer_loan_balance == pytest.approx(
        3_000, abs=0.01)
    assert (sum(r.consumer_loan_interest for r in prepaid)
            < sum(r.consumer_loan_interest for r in base))


# -- (b) loud refusals ------------------------------------------------------

def test_unknown_target_is_refused_naming_the_id():
    with pytest.raises(contract_errors.ContractAdaptationError,
                       match="no_such_liability"):
        ic.to_internal_config(_doc(_arm(), target="no_such_liability"))


@pytest.mark.parametrize("source", ["non_reg", "tfsa", "rrsp"])
def test_unpriced_sources_are_refused_naming_the_source(source):
    with pytest.raises(contract_errors.ContractAdaptationError, match=source):
        ic.to_internal_config(_doc(_arm(source)))


@pytest.mark.parametrize("target", ["mortgage_main", "personal_loc"])
def test_targets_the_engine_cannot_reduce_are_refused_naming_the_id(target):
    with pytest.raises(contract_errors.ContractAdaptationError, match=target):
        ic.to_internal_config(_doc(_arm(), target=target))


def test_amount_above_the_target_balance_is_refused():
    with pytest.raises(contract_errors.ContractAdaptationError, match="heloc_main"):
        ic.to_internal_config(_doc(_arm(amount=OPENING_LINE + 1, year=2026) | {
            "on": "2026-09-01"}))


def test_amount_above_the_balance_in_its_year_raises_at_run_time():
    """A revolving line's balance moves, so a later-year amount is checked in
    the fold against that year's balance, never clamped."""
    over = _doc(_arm(amount=10 * OPENING_LINE))
    with pytest.raises(ValueError, match="pay_line"):
        _run(over)


def test_date_before_the_snapshot_is_refused():
    with pytest.raises(contract_errors.ContractAdaptationError, match="2026-01-01"):
        ic.to_internal_config(_doc({"amount": 1000, "on": "2026-01-01",
                                    "source": "savings"}))


def test_savings_shortfall_raises_loudly_at_run_time():
    huge = _doc(_arm(amount=150_000))
    for liab in huge["liabilities"]:
        if liab["id"] == "heloc_main":
            liab["balance"] = {"amount": 150_000, "as_of": "2026-06-30"}
    with pytest.raises(ValueError, match="pay_line"):
        _run(huge)


# -- sweepable: prepay vs invest is one declared axis -----------------------

def test_prepay_vs_invest_is_a_declared_two_arm_sweep():
    axis = "decisions.loan_prepayments.0.amount"
    doc = _doc(_arm())
    doc["sensitivity"]["sweeps"] = {axis: [0, PREPAY]}
    contract_schema.validate_contract(doc)
    rows = sweep.run_axis_sweep(doc, axis, [0, PREPAY])
    assert [r["value"] for r in rows] == [0, PREPAY]
    assert rows[0]["winner_objective_score"] != rows[1]["winner_objective_score"]


def test_a_duplicate_prepayment_id_is_refused():
    doc = _doc(_arm())
    doc["decisions"]["loan_prepayments"] *= 2
    with pytest.raises(contract_errors.ContractAdaptationError, match="pay_line"):
        ic.to_internal_config(doc)


def test_a_date_after_the_horizon_is_refused():
    with pytest.raises(contract_errors.ContractAdaptationError, match="2200-03-01"):
        ic.to_internal_config(_doc(_arm(year=2200)))


def test_a_heloc_that_is_not_the_engines_facility_is_refused():
    doc = _doc(_arm(), target="heloc_other")
    other = copy.deepcopy(next(l for l in doc["liabilities"]
                               if l["id"] == "heloc_main"))
    other.update(id="heloc_other", collateral=None,
                 balance={"amount": 1_000, "as_of": "2026-06-30"})
    doc["liabilities"].append(other)
    with pytest.raises(contract_errors.ContractAdaptationError, match="heloc_other"):
        ic.to_internal_config(doc)


def test_closed_end_amount_above_balance_at_run_time_raises():
    """The fold's own check also guards a closed-end loan, whose balance falls
    below its declared opening balance as it amortizes."""
    with pytest.raises(ValueError, match="car_loan_p2"):
        _run(_doc(_arm(amount=12_000, year=2029), target="car_loan_p2"))


def test_the_savings_carve_refuses_a_source_it_does_not_price():
    from loan_prepayment import carve_from_savings
    pre = {"id": "x", "target": "heloc_main", "target_kind": "heloc",
           "amount": 1.0, "on": "2028-03-01", "source": "tfsa"}
    with pytest.raises(ValueError, match="tfsa"):
        carve_from_savings(10_000.0, [pre], 2028)
