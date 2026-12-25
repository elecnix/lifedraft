"""Issue #625: the yearly cash check must see the dated cash flows.

``cash_flows[]``, insurance premiums and transaction costs share one dated list.
It moved the year's savings, but the check that income covers spending never saw
it: a bonus looked like money the household did not have, and an expense larger
than the year's savings was partly never charged.

Every test starts from a household document and runs the engine, in yearly and
in monthly mode. The budget is set so that the household has exactly ``LEFTOVER``
dollars to spare in ``YEAR``, so a dollar counted twice or not at all shows up as
a wrong shortfall.
"""
import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import input_contract
from _example_doc import minimal_example
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation, SimulationConfig
from trajectory_invariants import check_cash_flow_solvency_identity

START = 2026
YEAR = 2028
RETIRED_YEAR = 2050
LEFTOVER = 1_000.0
MODES = pytest.mark.parametrize("mode", ["yearly", "monthly"])


def _flow(amount, year=YEAR, treatment="tax_free"):
    return {"id": f"flow_{year}_{abs(amount)}", "owner": None,
            "date": f"{year}-03-01", "amount": amount,
            "tax_treatment": treatment, "description": "round test amount"}


def _policy(premium, term_end):
    return {"id": "term_p1", "owner": "p1", "insured": "p1", "beneficiary": "p2",
            "kind": "term", "face_amount": 100_000, "premium_annual": premium,
            "as_of": "2026-01-01", "term_end_date": term_end}


def _cost(amount, *, direction="cost", event="account_transfer_in", **extra):
    return {"id": "cost_a", "event": event, "amount": amount,
            "direction": direction, **extra}


def _doc(mode, savings_rate, until_age, budget):
    doc = copy.deepcopy(minimal_example())
    doc["assumptions"]["time_step"] = mode
    doc["assumptions"]["savings_rate"] = savings_rate
    doc["decisions"]["horizon"]["until_age"] = until_age
    doc["cash_flows"] = []
    # The example's parent-to-child gift is made even without the cash for it, and
    # the check does not count it as spent (issue #646).
    doc["gifts"] = []
    if budget is None:
        doc.pop("household_budget", None)
    else:
        doc["household_budget"] = {"annual_living_costs": budget}
    return doc


def _simulate(tmp_path, doc, loan=0.0):
    path = tmp_path / "input.json"
    path.write_text(json.dumps(doc))
    config = SimulationConfig.from_dict(input_contract.load_and_map(str(path)))
    results = FamilySimulation(config, adapter=CanadaAdapter(config), lump_sum=loan).run()
    return {START + i: r for i, r in enumerate(results)}


@pytest.fixture
def household(tmp_path):
    """``run(...)``: one household, with the given dated amounts added to it."""
    def run(mode, *, savings_rate=0.15, until_age=50, tight=True, flows=(),
            policies=(), costs=(), loan=0.0):
        budget = None
        if tight:
            budget = 50_000.0
            probe = _simulate(tmp_path, _doc(mode, savings_rate, until_age, budget))[YEAR]
            assert probe.solvency_shortfall == 0
            budget += (probe.after_tax_income - probe.debt_service
                       - probe.contributions_total - probe.solvency_spending_outflow
                       - LEFTOVER)
        doc = _doc(mode, savings_rate, until_age, budget)
        doc["cash_flows"] = list(flows)
        doc["estate"]["life_insurance"] = list(policies)
        if costs:
            doc["transaction_costs"] = list(costs)
        return _simulate(tmp_path, doc, loan)
    return run


@MODES
def test_a_bonus_is_received_before_it_is_invested(household, mode):
    before, after = household(mode)[YEAR], household(mode, flows=[_flow(15_000)])[YEAR]
    assert before.solvency_shortfall == 0
    assert after.contributions_total - before.contributions_total == pytest.approx(15_000)
    assert after.solvency_shortfall == pytest.approx(0, abs=0.01)
    assert after.forced_liquidation_events == []


@MODES
@pytest.mark.parametrize("amount", [15_000, -10_000])
def test_a_dated_amount_changes_what_the_household_owns_exactly_once(
        tmp_path, mode, amount):
    """Money in equals money out plus what is kept. Without children, returns or fund
    costs, the tax refund of the year is the only other thing that changes. The
    household is 5,000 short: counting a bonus twice would hide that, and not
    counting it would add 15,000 to it."""
    def run(flows, budget):
        doc = _doc(mode, 0.15, 50, budget)
        adults = {"p1", "p2"}
        doc["people"] = [p for p in doc["people"] if p["id"] in adults]
        for person in doc["people"]:
            person["relationships"] = [
                r for r in person["relationships"] if r["person"] in adults]
        doc["accounts"] = [a for a in doc["accounts"] if a["kind"] != "resp"]
        doc["assumptions"]["mortality"] = [
            m for m in doc["assumptions"]["mortality"] if m["person"] in adults]
        for product in doc["assumptions"]["products"].values():
            product.update(mer=0.0, foreign_income=0.0, capital_gains=0.0,
                           withholding_exposure=0.0)
        doc["cash_flows"] = flows
        path = tmp_path / "input.json"
        path.write_text(json.dumps(doc))
        cfg = input_contract.load_and_map(str(path))
        cfg["return_model"] = {"type": "fixed", "rate": 0.0}
        config = SimulationConfig.from_dict(cfg)
        results = FamilySimulation(config, adapter=CanadaAdapter(config)).run()
        return results[YEAR - START]

    probe = run([], 50_000)
    budget = (50_000 + 5_000 + probe.after_tax_income - probe.debt_service
              - probe.contributions_total - probe.solvency_spending_outflow)
    before, after = run([], budget), run([_flow(amount)], budget)
    assert before.solvency_shortfall == pytest.approx(5_000, abs=0.01)
    # Issue #796: the 10,000 bill leaves 3,950 less in the taxable account, so half of
    # its 2% income, 39.50, is missing from the primary's Quebec limit. Of the 30.21 of
    # interest above it, 500 / 2,016.93 is for the private loan: 7.49, taxed at 24%.
    # The whole 30.21 is carried forward.
    limit_tax = 1.80 if amount < 0 else 0
    assert after.solvency_shortfall == pytest.approx(5_000 + limit_tax, abs=0.01)
    assert before.sm_qc_carry_forward == pytest.approx(0, abs=0.01)
    assert after.sm_qc_carry_forward == pytest.approx(
        30.21 if amount < 0 else 0, abs=0.01)
    refund = after.rrsp_tax_savings - before.rrsp_tax_savings
    assert _worth(after) - _worth(before) == pytest.approx(
        amount + refund - limit_tax, abs=0.01)


@MODES
def test_an_expense_within_savings_is_spent_once(household, mode):
    """It leaves the contributions and joins the spending: no shortfall."""
    before, after = household(mode)[YEAR], household(mode, flows=[_flow(-10_000)])[YEAR]
    assert before.contributions_total - after.contributions_total == pytest.approx(10_000)
    assert (after.solvency_spending_outflow - before.solvency_spending_outflow
            == pytest.approx(10_000))
    assert after.solvency_shortfall == pytest.approx(0, abs=0.01)


@MODES
@pytest.mark.parametrize("savings_rate", [0.0, 0.15])
def test_an_expense_larger_than_savings_is_charged_in_full(household, mode, savings_rate):
    """Savings pay first, then the leftover, then the household's assets."""
    before = household(mode, savings_rate=savings_rate)[YEAR]
    after = household(mode, savings_rate=savings_rate, flows=[_flow(-80_000)])[YEAR]
    assert before.contributions_total < 80_000
    assert after.contributions_total == pytest.approx(0, abs=0.01)
    assert after.solvency_shortfall == pytest.approx(
        80_000 - before.contributions_total - LEFTOVER, abs=0.01)
    assert after.solvency_covered == pytest.approx(after.solvency_shortfall, abs=0.01)


@MODES
def test_a_bonus_and_an_expense_in_one_year_are_both_counted(household, mode):
    before = household(mode, savings_rate=0.0)[YEAR]
    after = household(mode, savings_rate=0.0,
                      flows=[_flow(20_000), _flow(-50_000)])[YEAR]
    assert (after.solvency_spending_outflow - before.solvency_spending_outflow
            == pytest.approx(50_000))
    assert after.solvency_shortfall == pytest.approx(30_000 - LEFTOVER, abs=0.01)


@MODES
def test_a_premium_is_spent_every_year_it_is_due(household, mode):
    """Up to the end of the term, retirement included, and not after."""
    common = dict(until_age=75, savings_rate=0.0)
    before = household(mode, **common)
    after = household(mode, policies=[_policy(1_200, f"{RETIRED_YEAR}-06-30")], **common)
    assert before[RETIRED_YEAR].any_retired
    for year, r in after.items():
        due = 1_200 if year <= RETIRED_YEAR else 0
        assert (r.solvency_spending_outflow - before[year].solvency_spending_outflow
                == pytest.approx(due, abs=0.01)), year


@MODES
def test_a_transaction_cost_is_spent_and_a_credit_received(household, mode):
    before = household(mode, savings_rate=0.0)[YEAR]
    cost = household(mode, savings_rate=0.0,
                     costs=[_cost(3_000, date=f"{YEAR}-02-01")])[YEAR]
    assert cost.solvency_shortfall == pytest.approx(3_000 - LEFTOVER, abs=0.01)
    credit = household(mode, savings_rate=0.0, costs=[
        _cost(3_000, date=f"{YEAR}-02-01", direction="credit")])[YEAR]
    assert credit.contributions_total - before.contributions_total == pytest.approx(3_000)
    assert credit.solvency_shortfall == pytest.approx(0, abs=0.01)


@MODES
def test_a_cost_paid_out_of_the_new_loan_is_not_spent_again(household, mode):
    """A first-year refinancing fee lowers the borrowed money that is invested."""
    before = household(mode, loan=50_000.0)[START]
    after = household(mode, loan=50_000.0, costs=[
        _cost(3_000, event="refinance_origination", anchor="year_0")])[START]
    assert before.contributions_total - after.contributions_total == pytest.approx(3_000)
    assert after.solvency_shortfall == pytest.approx(before.solvency_shortfall, abs=0.01)
    assert after.solvency_spending_outflow == pytest.approx(
        before.solvency_spending_outflow)


@MODES
def test_the_identity_is_verified_in_a_year_checked_for_a_bill_alone(household, mode):
    results = household(mode, tight=False, savings_rate=0.0, flows=[_flow(-200_000)])
    checked = results[YEAR]
    assert checked.living_costs == 0 and checked.solvency_covered > 0
    years, context = list(results.values()), {"start_year": START}
    assert check_cash_flow_solvency_identity(years, context) == []
    checked.solvency_shortfall += 5_000
    broken, = check_cash_flow_solvency_identity(years, context)
    assert broken.year == YEAR


@MODES
def test_an_expense_is_charged_without_a_declared_budget(household, mode):
    """Like a purchase (#195): the bill is owed whether or not there is a budget."""
    before = household(mode, tight=False)[YEAR]
    after = household(mode, tight=False, flows=[_flow(-250_000)])[YEAR]
    assert before.solvency_spending_outflow == 0.0
    assert after.solvency_spending_outflow == pytest.approx(250_000)
    assert after.solvency_shortfall == pytest.approx(
        250_000 + after.debt_service - after.after_tax_income, abs=0.01)
    received = household(mode, tight=False, flows=[_flow(15_000)])[YEAR]
    assert received.solvency_spending_outflow == 0.0


def _worth(r):
    return r.total_assets - r.total_debt - r.credit_facility_balance


@MODES
@pytest.mark.parametrize("savings_rate", [0.0, 0.15])
@pytest.mark.parametrize("year", [START, YEAR, RETIRED_YEAR])
def test_a_tax_free_amount_never_leaves_the_household_poorer(
        household, mode, savings_rate, year):
    common = dict(savings_rate=savings_rate, until_age=75)
    before = household(mode, **common)
    after = household(mode, flows=[_flow(15_000, year=year)], **common)
    assert _worth(after[year]) >= _worth(before[year]) + 15_000 - 0.01
    for y, r in after.items():
        assert _worth(r) >= _worth(before[y]) - 0.01, y
