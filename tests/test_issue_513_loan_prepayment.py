#!/usr/bin/env python3
"""Issue #513: no dollar can be declared as a repayment of loan principal.

``decisions.loan_prepayments[]`` is the declarable lever: an amount, a date, a
funding source, aimed at ONE liability by id. These tests drive the real engine
(``FamilySimulation.run()``) through the input contract, never engine state
built by hand, and use fabricated round figures with role-based ids (DP#4/15).

* a prepayment from savings lowers the target's principal in the fold, lowers
  the year's contributions by the same dollars (money conserved) and the interest
  saved follows from the lower balance in every later year;
* a prepayment from a non-registered sale realises its capital gain through the
  existing waterfall cost function, and the gain reaches the AMT, loss
  carry-forward and superficial-loss rules;
* a MORTGAGE prepayment lands in the amortization schedule itself (the payment
  is kept, the amortization shortens), and a closed term's break penalty is
  priced through ``ird_penalty`` or refused when the declared data cannot price it;
* the sources the engine cannot price (a TFSA or RRSP withdrawal) are refused at
  load, naming the source, rather than accepted and ignored;
* every declaration the engine cannot honour is refused at load, naming the id /
  source / kind -- never accepted and ignored (DP#32).
"""
import copy
import json
import logging
import os
import sys

from unittest import mock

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
        # Issue #113: this file pins the earlier prepayment lever. The shipped
        # example now carries an illustrative privilege block for the schema
        # guard; each test here declares the term/penalty case it actually pins.
        liab.pop("prepayment_privileges", None)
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
        # Issue #576: this fixture tests prepayment mechanics, not the RESP
        # wind-down, so keep the study-year withdrawal's reinvestment out of it.
        with mock.patch('rules_registered_plans._reinvest_study_withdrawals'):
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


@pytest.mark.parametrize("source", ["tfsa", "rrsp"])
def test_unpriced_sources_are_refused_naming_the_source(source):
    with pytest.raises(contract_errors.ContractAdaptationError,
                       match=f"{source}.*savings.*non_reg"):
        ic.to_internal_config(_doc(_arm(source)))


def test_every_source_the_schema_allows_is_either_priced_or_refused_by_name():
    from contract_liabilities import _UNPRICED_SOURCES
    from loan_prepayment import PRICED_SOURCES
    with open(os.path.join(os.path.dirname(__file__), "..", "schema", "defs",
                           "decisions.json")) as fh:
        prepayment = json.load(fh)["$defs"]["loan_prepayment"]
    assert (sorted(prepayment["properties"]["source"]["enum"])
            == sorted([*PRICED_SOURCES, *_UNPRICED_SOURCES]))


@pytest.mark.parametrize("target", ["personal_loc"])
def test_targets_the_engine_cannot_reduce_are_refused_naming_the_id(target):
    with pytest.raises(contract_errors.ContractAdaptationError, match=target):
        ic.to_internal_config(_doc(_arm(), target=target))


def test_amount_above_the_target_balance_is_refused():
    with pytest.raises(contract_errors.ContractAdaptationError, match="heloc_main"):
        ic.to_internal_config(_doc(_arm(amount=OPENING_LINE + 1, year=2026) | {
            "on": "2026-09-01"}))


def test_amount_above_the_balance_in_its_year_raises_at_run_time():
    """A revolving line's balance moves, so a later-year amount is checked in
    the fold against that year's balance, never clamped. The amount is within the
    year's savings, so the savings check cannot be what refuses it."""
    over = _doc(_arm())
    _liability(over, "heloc_main")["balance"]["amount"] = 1_000
    with pytest.raises(ValueError, match="heloc_main.*whose balance that year is"):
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
    with pytest.raises(ValueError, match="pay_line.*from savings in 2028"):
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
           "amount": 1.0, "on": "2028-03-01", "source": "tfsa",
           "penalty": 0.0}
    with pytest.raises(ValueError, match="tfsa"):
        carve_from_savings(10_000.0, [pre], 2028)


# -- non-registered source: the gain is priced by the existing waterfall -------

def test_non_reg_prepayment_realises_gain_through_the_existing_rules():
    base = _run(_doc(None))
    prepaid = _run(_doc(_arm("non_reg")))
    y_b, y_p = _at(base, PREPAY_YEAR), _at(prepaid, PREPAY_YEAR)
    # the line falls by the NET proceeds delivered
    assert y_b.heloc_balance - y_p.heloc_balance == pytest.approx(PREPAY, abs=0.01)
    # the realised gain reaches the year's realised capital gains ...
    gain = y_p.realized_capital_gains - y_b.realized_capital_gains
    assert gain > 0
    tax = y_p.loan_prepayment_tax
    assert 0 < tax < gain * 0.5 * 0.6      # inclusion x a marginal rate below 60%
    # ... the pot falls by the sale (net proceeds + the tax paid out of it)
    assert (y_b.non_reg_balance - y_p.non_reg_balance
            ) == pytest.approx(PREPAY + tax, abs=0.01)
    # ... so wealth is lower than the no-prepayment run by exactly that tax
    assert (_net_worth(y_b) - _net_worth(y_p)) == pytest.approx(tax, abs=0.01)
    # the savings are not touched: the year's contributions are unchanged
    assert y_p.contributions_total == pytest.approx(y_b.contributions_total)
    # and it is dearer than repaying out of savings, which pays no gain tax
    savings = _run(_doc(_arm("savings")))
    assert y_p.loan_prepayment_tax > _at(savings, PREPAY_YEAR).loan_prepayment_tax


def test_non_reg_prepayment_below_cost_reports_the_loss_and_keeps_it():
    """Issue #140: the loss of a sale that repays a loan is denied, held or allowed."""
    doc = _doc(_arm("non_reg"))
    for acct in doc["accounts"]:
        if acct["kind"] == "non_reg":
            acct["acb"] = 10 * acct["balance"]["amount"]
    year = _at(_run(doc), PREPAY_YEAR)
    assert year.loan_prepayment_tax == 0
    assert year.realized_capital_loss > PREPAY
    assert (year.superficial_loss_denied + year.superficial_loss_pended + year.capital_loss_allowed
            ) == pytest.approx(year.realized_capital_loss, abs=0.01)


def test_non_reg_prepayment_larger_than_the_pot_raises():
    doc = _doc(_arm("non_reg", amount=40_000))
    for acct in doc["accounts"]:
        if acct.get("kind") == "non_reg":
            acct["balance"]["amount"] = 1_000
    with pytest.raises(ValueError, match="non-registered pot"):
        _run(doc)


# -- mortgage target: the schedule is computed WITH the lump sum -------------

def _mortgage_doc(prepayment, *, open_term=True, rate_type=None):
    doc = _doc(prepayment, target="mortgage_main")
    for liab in doc["liabilities"]:
        if liab["id"] == "mortgage_main":
            if open_term is not None:
                liab["open"] = open_term
            if rate_type:
                liab["rate_type"] = rate_type
    return doc


def test_mortgage_prepayment_shortens_the_amortization_and_saves_interest():
    base = _run(_mortgage_doc(None))
    prepaid = _run(_mortgage_doc(_arm("savings")))
    y_b, y_p = _at(base, PREPAY_YEAR), _at(prepaid, PREPAY_YEAR)
    # the balance falls by at least the lump sum (plus the interest it saves)
    assert y_b.mortgage_balance - y_p.mortgage_balance >= PREPAY
    assert y_p.loan_prepayment == pytest.approx(PREPAY)
    # money conserved: contributions fall by the same dollars
    assert (y_b.contributions_total - y_p.contributions_total
            ) == pytest.approx(PREPAY, abs=0.01)
    # the payment is KEPT, so the mortgage ends sooner and costs less interest
    assert _at(prepaid, PREPAY_YEAR + 1).mortgage_payment == pytest.approx(
        _at(base, PREPAY_YEAR + 1).mortgage_payment)
    ended = lambda rs: next(i for i, r in enumerate(rs) if r.mortgage_balance <= 0)
    assert ended(prepaid) < ended(base)
    assert (sum(r.mortgage_interest for r in prepaid)
            < sum(r.mortgage_interest for r in base))


def test_closed_fixed_term_mortgage_prepayment_is_refused_naming_why():
    with pytest.raises(contract_errors.ContractAdaptationError,
                       match="posted"):
        ic.to_internal_config(_mortgage_doc(_arm(), open_term=False))


def test_closed_variable_term_prices_three_months_interest_via_ird_module():
    from countries.canada.ird_penalty import compute_breakage_penalty
    prepaid = _run(_mortgage_doc(_arm(), open_term=False, rate_type="variable"))
    base = _run(_mortgage_doc(None, open_term=False, rate_type="variable"))
    y_b, y_p = _at(base, PREPAY_YEAR), _at(prepaid, PREPAY_YEAR)
    expected = compute_breakage_penalty(
        PREPAY, 0.045, 12, rate_type="variable")["total_penalty"]
    assert y_p.loan_prepayment_penalty == pytest.approx(expected)
    assert y_b.loan_prepayment_penalty == 0.0
    # the penalty is cash out of savings on top of the principal repaid
    assert (y_b.contributions_total - y_p.contributions_total
            ) == pytest.approx(PREPAY + expected, abs=0.01)


def test_open_term_mortgage_prepayment_pays_no_penalty():
    prepaid = _run(_mortgage_doc(_arm()))
    assert _at(prepaid, PREPAY_YEAR).loan_prepayment_penalty == 0.0


def test_a_mortgage_that_is_not_the_engines_is_refused():
    """With the principal residence mortgaged, a second mortgage is not the one
    the engine amortizes, so a lump against it is refused, naming both."""
    doc = _mortgage_doc(_arm())
    other = copy.deepcopy(_liability(doc, "mortgage_main"))
    other.update(id="mortgage_other", collateral=None)
    doc["liabilities"].append(other)
    doc["decisions"]["loan_prepayments"][0]["target"] = "mortgage_other"
    with pytest.raises(contract_errors.ContractAdaptationError,
                       match="mortgage_other.*mortgage_main"):
        ic.to_internal_config(doc)


def test_mortgage_prepayment_above_the_balance_raises():
    with pytest.raises(ValueError, match="exceeds the mortgage balance"):
        _run(_mortgage_doc(_arm(amount=5_000_000)))


def test_amortization_helpers_refuse_what_they_cannot_honour():
    from countries.canada.rate_model import (
        amortization_schedule, build_rate_path, months_to_amortize)
    assert months_to_amortize(0, 0.05, 100) == 0
    assert months_to_amortize(1200, 0.0, 100) == 12
    with pytest.raises(ValueError, match="interest"):
        months_to_amortize(100_000, 0.06, 100)
    path = build_rate_path("p", 0.05, 5, "fixed", [0.05])
    with pytest.raises(ValueError, match="outside"):
        amortization_schedule(100_000, path, 25, 24, lump_sums={30: 1_000.0})


def test_a_zero_non_reg_prepayment_is_the_do_not_prepay_arm():
    base = _run(_doc(None))
    zero = _run(_doc(_arm("non_reg", amount=0)))
    assert _at(zero, PREPAY_YEAR).non_reg_balance == pytest.approx(
        _at(base, PREPAY_YEAR).non_reg_balance)
    assert _at(zero, PREPAY_YEAR).loan_prepayment == 0.0


# -- review of #545: the mortgage the engine amortizes is the one to prepay ----

def _liability(doc, liab_id):
    return next(l for l in doc["liabilities"] if l["id"] == liab_id)


def test_a_mortgage_without_collateral_is_prepaid_when_it_is_the_engines():
    """A legacy mortgage that declares no ``collateral`` is still the one the
    engine amortizes (``resolve_liability_facilities``' fallback lookup)."""
    def doc(pre):
        d = _mortgage_doc(pre)
        _liability(d, "mortgage_main")["collateral"] = None
        return d
    base, prepaid = _run(doc(None)), _run(doc(_arm()))
    assert (_at(base, PREPAY_YEAR).mortgage_balance
            - _at(prepaid, PREPAY_YEAR).mortgage_balance) >= PREPAY


def test_a_tranche_of_a_multi_tranche_mortgage_is_refused():
    """The engine amortizes the SUM of the tranches on one schedule, so a lump
    against one tranche has no balance of its own to reduce."""
    doc = _mortgage_doc(_arm())
    second = copy.deepcopy(_liability(doc, "mortgage_main"))
    second["id"] = "mortgage_b"
    # two halves of one charge, so the document passes the charge-limit check
    for tranche in (_liability(doc, "mortgage_main"), second):
        tranche["balance"]["amount"] = 100_000
    doc["liabilities"].append(second)
    for target in ("mortgage_main", "mortgage_b"):
        doc["decisions"]["loan_prepayments"][0]["target"] = target
        with pytest.raises(contract_errors.ContractAdaptationError,
                           match="tranche"):
            ic.to_internal_config(doc)


# -- review of #545: the regular tax the AMT compares against sees the gain ----

def test_the_amt_base_holds_the_taxable_slice_of_the_prepayment_gain(monkeypatch):
    import countries.canada.amt as amt
    real, seen = amt.total_tax_with_amt, []

    def record(**kw):
        seen.append(kw)
        return real(**kw)

    monkeypatch.setattr(amt, "total_tax_with_amt", record)

    def run(gain_share):
        """The prepayment year's AMT call, with an ACB that leaves ``gain_share`` of the non-registered pot as accrued gain."""
        doc = _doc(_arm("non_reg", year=2026) | {"on": "2026-09-01"})
        for acct in doc["accounts"]:
            if acct["kind"] == "non_reg":
                acct["balance"]["amount"] = 200_000
                acct["acb"] = 200_000 * (1 - gain_share)
        seen.clear()
        _run(doc)
        # the marginal-rate calls carry no gain; the year-end AMT rule's does
        return next(kw for kw in seen if kw["taxable_capital_gains"] > 0)

    small, large = run(0.10), run(0.60)
    slice_small = small["taxable_capital_gains"]
    slice_large = large["taxable_capital_gains"]
    assert slice_large > slice_small > 0
    # everything else about the two years' ordinary income is the same, so the
    # taxable income must move by exactly the extra taxable gain
    assert (large["taxable_income"] - small["taxable_income"]
            ) == pytest.approx(slice_large - slice_small)



# -- review of #545: a lump the schedule never applies must not cost cash ------

def test_a_mortgage_prepayment_dated_after_the_payoff_raises():
    """The schedule stops at the payoff month, so a later lump is never read."""
    doc = _mortgage_doc(_arm(amount=1_000, year=2030))
    main = _liability(doc, "mortgage_main")
    main["balance"]["amount"] = 20_000
    main["amortization"]["years"] = 2
    with pytest.raises(ValueError, match="pay_line"):
        _run(doc)


def test_a_mortgage_prepayment_dated_after_the_home_is_sold_raises():
    doc = _mortgage_doc(_arm(amount=1_000, year=2030))
    home = next(p for p in doc["properties"] if p["kind"] == "principal")
    home["sale"] = {"date": "2028-06-01", "selling_costs": 0}
    with pytest.raises(ValueError, match="pay_line"):
        _run(doc)


def test_the_optimizer_engine_prepays_the_same_mortgage():
    """``optimizer.Optimizer`` builds its own amortization schedule; the lump
    must reach that one too, or the ranking charges cash and retires no debt."""
    from optimizer import GridOptimizer
    from strategy import list_strategies
    strategy = next(iter(list_strategies().values()))
    balances = {}
    for name, pre in (("base", None), ("prepaid", _arm())):
        cfg = SimulationConfig.from_dict(ic.to_internal_config(_mortgage_doc(pre)))
        results, _ = GridOptimizer(cfg)._run_simulation(cfg, strategy)
        balances[name] = _at(results, PREPAY_YEAR).mortgage_balance
    assert balances["base"] - balances["prepaid"] >= PREPAY


# -- the edges of the lever: savings, horizon, time step ----------------------

def _config(doc, **overrides):
    cfg = SimulationConfig.from_dict(ic.to_internal_config(doc))
    for name, value in overrides.items():
        assert hasattr(cfg, name), name
        setattr(cfg, name, value)
    return cfg


def test_a_prepayment_may_take_all_of_the_years_savings_and_not_a_dollar_more():
    saved = _at(_run(_doc(None)), PREPAY_YEAR).annual_savings
    assert saved > 0
    spent = _at(_run(_doc(_arm(amount=saved))), PREPAY_YEAR)
    assert spent.loan_prepayment == pytest.approx(saved)
    assert spent.contributions_total == pytest.approx(0.0, abs=0.01)
    with pytest.raises(ValueError, match="pay_line.*from savings"):
        _run(_doc(_arm(amount=saved + 1)))


def test_a_year_without_savings_funds_no_prepayment_but_accepts_a_zero_one():
    retired = 2045
    assert _at(_run(_doc(None)), retired).contributions_total == 0.0
    with pytest.raises(ValueError, match="pay_line.*from savings in 2045.*non_reg"):
        _run(_doc(_arm(amount=1, year=retired)))
    assert _at(_run(_doc(_arm(amount=0, year=retired))),
               retired).loan_prepayment == 0.0


def test_the_last_projected_year_is_inside_the_horizon_and_the_next_is_not():
    def doc(year):
        d = _doc(_arm(year=year))
        d["decisions"]["horizon"]["until_age"] = 50  # p1 is 50 in 2030
        return d
    results = _run(doc(2030))
    assert len(results) == 2030 - START_YEAR + 1
    assert results[-1].loan_prepayment == PREPAY
    with pytest.raises(contract_errors.ContractAdaptationError, match="2031-03-01"):
        ic.to_internal_config(doc(2031))


def test_an_undated_horizon_does_not_let_an_unreachable_prepayment_through():
    """A horizon naming nobody in the document gives the contract no last year to
    check against, so the run itself refuses a date its fold never reaches."""
    def doc(year):
        d = _doc(_arm(year=year))
        d["decisions"]["horizon"]["person"] = "nobody"
        return d
    with pytest.raises(ValueError, match="pay_line.*2099"):
        _run(doc(2099))
    assert _at(_run(doc(PREPAY_YEAR)), PREPAY_YEAR).loan_prepayment == PREPAY


def test_the_optimizer_fold_refuses_an_unreachable_prepayment_too():
    from optimizer import GridOptimizer
    from strategy import list_strategies
    cfg = _config(_doc(_arm()), projection_years=2)  # 2026 and 2027
    with pytest.raises(ValueError, match="pay_line.*2028"):
        GridOptimizer(cfg)._run_simulation(
            cfg, next(iter(list_strategies().values())))


@pytest.mark.parametrize("source", ["savings", "non_reg"])
@pytest.mark.parametrize("lump_sum", [0, 20_000])
def test_a_monthly_run_applies_a_first_year_prepayment_once(source, lump_sum):
    """A first-year prepayment lowers the loan once in a monthly run, with or
    without a year-0 lump sum (issue #278)."""
    amount = 2_000

    def first_year(prepayment):
        doc = _doc(prepayment, target="car_loan_p2")
        cfg = _config(doc, time_step="monthly", capitalize_interest=True)
        return FamilySimulation(cfg, lump_sum=lump_sum).run()[0]

    base = first_year(None)
    prepaid = first_year(_arm(source, amount, START_YEAR) | {"on": "2026-09-01"})
    assert (base.consumer_loan_balance - prepaid.consumer_loan_balance
            ) == pytest.approx(amount)
    assert prepaid.loan_prepayment == amount


def test_a_target_kind_the_fold_cannot_reduce_raises_instead_of_charging_cash():
    """A config built without the contract can carry any kind; the rule must not
    take the cash and leave every balance as it was."""
    cfg = _config(_doc(_arm()))
    cfg.loan_prepayments = [{**cfg.loan_prepayments[0], "target_kind": "line_of_credit"}]
    with pytest.raises(ValueError, match="pay_line.*line_of_credit"):
        FamilySimulation(cfg).run()


def test_an_optimizer_scenario_uses_its_own_prepayments_not_the_bases():
    """The optimizer keeps one schedule for its base config. A scenario that
    declares other prepayments needs its own, and the base's must come back
    afterwards."""
    from optimizer import GridOptimizer
    from strategy import list_strategies
    strategy = next(iter(list_strategies().values()))
    plain, prepaid = _config(_mortgage_doc(None)), _config(_mortgage_doc(_arm()))

    def balance(optimizer, cfg):
        results, _ = optimizer._run_simulation(cfg, strategy)
        return _at(results, PREPAY_YEAR).mortgage_balance

    alone = {id(cfg): balance(GridOptimizer(cfg), cfg) for cfg in (plain, prepaid)}
    assert alone[id(plain)] - alone[id(prepaid)] >= PREPAY
    for base, scenario in ((plain, prepaid), (prepaid, plain)):
        optimizer = GridOptimizer(base)
        assert balance(optimizer, scenario) == pytest.approx(alone[id(scenario)])
        assert balance(optimizer, base) == pytest.approx(alone[id(base)])


def test_no_path_sells_the_non_registered_pot_for_a_source_it_does_not_name():
    """A run refuses an unpriced source in the savings carve. The rule itself must
    refuse it too: ``simulate_year_pure`` can be called without that carve."""
    from types import SimpleNamespace
    from rules_debt import apply_loan_prepayment

    cfg = _config(_doc(_arm()))
    cfg.loan_prepayments = [{**cfg.loan_prepayments[0], "source": "tfsa"}]
    with pytest.raises(ValueError, match="pay_line.*tfsa"):
        FamilySimulation(cfg).run()

    ws = SimpleNamespace(new_heloc_balance=OPENING_LINE, new_nonreg_bal=100_000.0,
                         new_nonreg_acb=100_000.0, mortgage_prepayment=0.0,
                         opening_mortgage_balance=0.0)
    ctx = SimpleNamespace(config=cfg, calendar_year=PREPAY_YEAR)
    with pytest.raises(ValueError, match="pay_line.*tfsa"):
        apply_loan_prepayment(ws, ctx)
    assert ws.new_nonreg_bal == 100_000.0


def test_a_renewal_after_a_prepayment_keeps_the_shortened_term():
    """The prepayment leaves a term that is not a whole number of years. The
    renewal must price that term: rounding it up to a year lowers the payment
    and gives back part of the interest the prepayment saved."""
    from countries.canada.rate_model import (
        RatePath, RateStep, months_to_amortize, monthly_payment)

    renewal = PREPAY_YEAR + 1 - START_YEAR
    path = RatePath(name="renews higher", steps=[
        RateStep(rate=0.045, start_year=0, end_year=renewal),
        RateStep(rate=0.06, start_year=renewal, end_year=60)])
    results = FamilySimulation(
        _config(_mortgage_doc(_arm("savings"))), rate_path=path).run()
    before = results[renewal - 1]
    months_left = months_to_amortize(
        before.mortgage_balance, 0.045, before.mortgage_payment / 12)
    assert months_left % 12 != 0, "the fixture must leave a part-year"
    assert results[renewal].mortgage_payment == pytest.approx(
        12 * monthly_payment(before.mortgage_balance, 0.06, months_left / 12))
