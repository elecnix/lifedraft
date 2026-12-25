"""Issue #648: what a household owes is charged with or without a budget.

The yearly cash check used to run only when something started it: a declared budget
or a dated bill. Debt payments and contributions that income did not cover were then
paid by nobody, and the household ended up too rich. The first bill of one dollar
started the check, and seemed to cost all of that money.
"""
import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from scenario_overlay import apply_ltv_overlay
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_golden_trajectory_581 import golden_household_config
from test_golden_trajectory_581 import _run as _run_golden
from test_issue_195_solvency_outflow_gate import _household, _run
from test_issue_591_sweep_same_plan import _household as _couple_near_retirement
from test_issue_625_dated_cash_in_solvency import (  # noqa: F401 (household is a fixture)
    MODES, START, _policy, _worth, household)
from liquidation_waterfall import summarize_solvency
from objective import MAX_PROBABILITY_SUCCESS
from trajectory_invariants import check_cash_flow_solvency_identity, run_invariant

UNTIL = dict(tight=False, until_age=75)


def _worth_after_borrowing(share):
    """What a retired couple is worth after 12 years, without the house, when it
    borrows this share of a paid-off house at 4% and invests the cash at 0%. Their
    spending is declared, and they never run out of money."""
    config = apply_ltv_overlay(SimulationConfig(
        projection_years=12, start_year=START, investment_return=0.0,
        non_reg_yield_rate=0.0, inflation=0.0, salary_growth=0.0, savings_rate=0.0,
        house_value=800_000, mortgage_balance=0, mortgage_rate=0.04,
        amortization_years=20, refinance_amortization_years=20, margin_available=0,
        children=[], portfolio_data={}, retirement_data={"spending_target": 50_000},
        family_members=[
            {"role": role, "id": role, "gross_income": 0, "birth_year": 1958,
             "retirement_age": 65, "cpp_monthly_estimated": cpp, "tfsa_balance": tfsa}
            for role, cpp, tfsa in (("primary", 1_200, 200_000), ("spouse", 900, 0))],
    ), share)
    results = FamilySimulation(
        config, use_readvanceable=False, line_draw=config.line_draw(0.0)).run()
    assert not any(r.ruined for r in results)
    return results[-1].total_assets - results[-1].total_debt


def test_a_loan_that_earns_nothing_costs_its_interest():
    """Nobody paid it back once they had retired, and it still shrank."""
    # 640,000 over 20 years, compounded monthly: 12 years of payments, and what is owed.
    growth = 1 + 0.04 / 12
    payment = 640_000 * (growth - 1) / (1 - growth ** -240)
    owed = 640_000 * growth ** 144 - payment * (growth ** 144 - 1) / (growth - 1)
    interest = 144 * payment + owed - 640_000
    assert interest == pytest.approx(236_642.49, abs=0.01)
    assert (_worth_after_borrowing(0) - _worth_after_borrowing(0.8)
            == pytest.approx(interest, abs=0.01))


@MODES
def test_a_bill_of_one_dollar_costs_about_one_dollar_a_year(household, mode):
    before = household(mode, **UNTIL)
    after = household(mode, policies=[_policy(1, "2090-01-01")], **UNTIL)
    last = max(before)
    years = last - START + 1
    cost = _worth(before[last]) - _worth(after[last])
    # One dollar a year, its lost growth and the tax to sell for it.
    assert 0 < cost < 10 * years


def test_a_management_fee_adds_only_itself_to_the_shortfall():
    """No debt, no budget, and savings of 80% of the pay. The fee used to start the
    check, so the first year with a fee also paid for the contributions."""
    first = {}
    for rate in (0.0, 0.01):
        cfg = _household()
        cfg["accounts"]["management_fee_rate"] = {"non_reg": {"management_fee_rate": rate}}
        first[rate] = _run(cfg)[0]
    fee = first[0.01].solvency_spending_outflow
    assert fee > 0
    assert first[0.01].solvency_shortfall - first[0.0].solvency_shortfall == pytest.approx(fee)


def test_contributions_above_the_net_income_were_paid_by_nobody():
    """No debt, no bill and no budget: only the contributions exceed the income."""
    first = _run(_household())[0]
    assert first.debt_service == 0 and first.solvency_spending_outflow == 0
    missing = first.contributions_total - first.after_tax_income
    assert missing > 0
    assert first.solvency_shortfall == pytest.approx(missing)
    assert first.solvency_covered == pytest.approx(missing)
    assert not first.living_costs_known


@MODES
def test_the_invariant_reads_the_years_without_living_costs(household, mode):
    results = list(household(mode, **UNTIL).values())
    short = next(r for r in results if r.solvency_shortfall > 0)
    assert short.living_costs == 0
    assert not check_cash_flow_solvency_identity(results, {"start_year": START})
    short.solvency_covered = short.solvency_shortfall + 1_000
    assert check_cash_flow_solvency_identity(results, {"start_year": START})


def test_the_growth_check_tells_a_forced_sale_from_missing_growth():
    """The golden household sells investments to pay its mortgage after retirement."""
    name, ctx = "non_reg_grows_with_positive_return", {"gross_return": 0.06, "start_year": 2026}
    results = _run_golden(golden_household_config())
    i, sold = next(
        (i, sold) for i, r in enumerate(results) if i and r.drawdown_taxable == 0
        for sold in [sum(e["gross_drawn"] for e in r.forced_liquidation_events
                         if e["source"] == "non_reg")]
        if sold > 0 and r.non_reg_balance < results[i - 1].non_reg_balance)
    assert not run_invariant(name, results, ctx)
    stuck = copy.deepcopy(results)
    stuck[i].non_reg_balance = (stuck[i - 1].non_reg_balance
                                + stuck[i].contributions.get("non_reg", 0) - sold)
    assert [v.year for v in run_invariant(name, stuck, ctx)][:1] == [2026 + i]


@pytest.mark.parametrize("target, budget, known", [
    (None, None, False), (0, None, True), (None, 0, True),
    # A retired year doesn't charge the working-life budget, so it leaves costs out.
    (None, 40_000, False)])
def test_a_retired_household_without_income_is_cleared_only_by_a_declared_cost(
        target, budget, known):
    couple = _couple_near_retirement()
    couple["property"].update(mortgage_balance=0, house_value=0, margin_available=0)
    for member in couple["family"]["members"]:
        member.update(gross_income=0, birth_year=1955)
    if target is not None:
        couple["retirement"]["spending_target"] = target
    if budget is not None:
        couple["household_budget"] = {"living_costs": budget}
    results = FamilySimulation(SimulationConfig.from_dict(couple)).run()
    assert not any(r.solvency_spending_outflow or r.debt_service for r in results)
    verdict = summarize_solvency(results)
    assert verdict["engaged"] is known
    if not known:
        reason = "living costs are not declared" if budget is None else (
            "the declared budget only covers working years")
        assert "in 12 of 12 projection years" in verdict["unchecked_reason"]
        assert reason in verdict["unchecked_reason"]


def test_the_reason_counts_the_years_without_living_costs():
    """The working years are unknown; the retired ones charge their target."""
    couple = _couple_near_retirement()
    couple["property"].update(mortgage_balance=0)
    couple["retirement"]["spending_target"] = 1_000
    results = FamilySimulation(SimulationConfig.from_dict(couple)).run()
    assert not any(r.ruined for r in results)
    assert "in 3 of 12 projection years" in summarize_solvency(results)["unchecked_reason"]


def _one_adult(*, birth_year, income=0, pension=0, **config):
    return FamilySimulation(SimulationConfig(**{
        'projection_years': 5, 'start_year': START, 'investment_return': 0.0,
        'non_reg_yield_rate': 0.0, 'inflation': 0.0, 'salary_growth': 0.0,
        'house_value': 500_000, 'mortgage_balance': 0, 'mortgage_rate': 0.0,
        'amortization_years': 25, 'margin_available': 0, 'children': [],
        'savings_rate': 0.0, 'portfolio_data': {},
        'family_members': [{'role': 'primary', 'id': 'primary', 'gross_income': income,
                            'birth_year': birth_year, 'retirement_age': 65,
                            'pension_income_annual': pension,
                            'cpp_monthly_estimated': 0}], **config})).run()


@pytest.mark.parametrize('birth_year, debt, pension, oas', [
    (1950, 1_000_000, 25_000, 8_908), (1990, 250_000, 0, 0)], ids=['retired', 'working'])
def test_a_debt_is_owed_without_a_budget_or_a_target(birth_year, debt, pension, oas):
    """A debt at 0% over 25 years costs a 25th of it a year. Only pensions can pay part
    of it. The workplace pension is large enough to leave no income supplement (#735)."""
    results = _one_adult(birth_year=birth_year, pension=pension, mortgage_balance=debt,
                         house_value=2 * debt)
    assert all(r.gis_income == 0 for r in results)
    assert [r.solvency_shortfall for r in results] == pytest.approx(
        [debt / 25 - pension - oas] * 5)
    assert [r.solvency_covered for r in results] == [0] * 5
    assert all(r.ruined for r in results)
    assert not any(r.living_costs_known for r in results)
    assert MAX_PROBABILITY_SUCCESS.evaluate(results) == 0.0


def test_a_lif_at_its_yearly_maximum_does_not_hide_a_missed_target():
    """Without living costs, nothing used to record what the LIF can't give.

    The first year misses the target of 60,000 less an old age pension of 8,908.
    The later amounts aren't pinned: they also depend on the forced minimum's table
    and on the GIS (#327)."""
    results = _one_adult(
        birth_year=1950, retirement_data={'spending_target': 60_000},
        lira_data={'balance': 300_000, 'birth_year': 1950, 'conversion_year': 2025,
                   'jurisdiction': 'federal', 'reference_rate': 0.06})
    assert all(r.lif_balance > 0 for r in results)
    assert results[0].drawdown_shortfall == pytest.approx(51_092)
    assert all(r.drawdown_shortfall > 0 for r in results)
    assert all(r.ruined for r in results)
    assert MAX_PROBABILITY_SUCCESS.evaluate(results) == 0.0
