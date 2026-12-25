"""Issue #813: someone who works past 71 must still take their RRIF minimum.

The RRIF rule returned a rate of zero for anyone not retired. An RRSP becomes a
RRIF by the end of the year its owner turns 71, and the minimum is due every year
after that, whether or not they work. Every test runs the engine. The factors are
the CRA's, typed in ``test_issue_811_rrif_minimums``.
"""

import pytest

from simulation import FamilySimulation
from simulation_config import SimulationConfig
from tax_calculator import tax_on_income
from tax_data import TaxDataProvider
from test_issue_811_rrif_minimums import CRA_FACTORS
from trajectory_invariants import run_invariant

START = 2026
SALARY = 60_000


def _member(role, age_reached, rrsp, *, works=True):
    return {'role': role, 'gross_income': SALARY if works else 0,
            'birth_year': START - age_reached, 'retirement_age': 75 if works else 60,
            'cpp_monthly_estimated': 0, 'pension_income_annual': 0,
            'rrsp_balance': rrsp}


def _run(*members, years=3, time_step='yearly', **overrides):
    """No return, no saving and no Old Age Security, so only the minimum moves money."""
    cfg = SimulationConfig(
        projection_years=years, start_year=START, investment_return=0.0,
        non_reg_yield_rate=0.0, inflation=0.0, salary_growth=0.0, savings_rate=0.0,
        house_value=0, mortgage_balance=0, margin_available=0, children=[],
        family_members=list(members), time_step=time_step,
        retirement_data={'spending_target': 0, 'oas_annual_max': 0}, **overrides)
    return FamilySimulation(cfg).run()


def _tax_on_top(income, extra, year):
    provider = TaxDataProvider()
    provider.indexation_rate = 0.0
    brackets = provider.get_combined_brackets(year, 'quebec')
    return tax_on_income(income + extra, brackets) - tax_on_income(income, brackets)


@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
def test_the_minimum_is_due_while_its_owner_works(time_step):
    """By hand: 1,000,000 x 5.28%, then 947,200 x 5.40%, 896,051.20 x 5.53% and,
    in the year of retirement, 846,499.57 x 5.67%."""
    forced = [r.forced_rrif_withdrawal for r in _run(
        _member('primary', 72, 1_000_000), years=4, time_step=time_step)]
    assert forced == pytest.approx([52_800, 51_148.80, 49_551.63, 47_996.53], abs=0.01)


def test_nothing_is_due_until_the_year_after_71():
    forced = [r.forced_rrif_withdrawal
              for r in _run(_member('primary', 70, 100_000), years=3)]
    assert forced == pytest.approx([0, 0, 5_280], abs=0.01)


@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
@pytest.mark.parametrize("primary_works, spouse_works", [
    (True, True), (True, False), (False, True)])
def test_each_spouse_owes_their_own_minimum(primary_works, spouse_works, time_step):
    first = _run(_member('primary', 74, 100_000, works=primary_works),
                 _member('spouse', 73, 200_000, works=spouse_works),
                 years=1, time_step=time_step)[0]
    assert first.primary_rrsp == pytest.approx(100_000 * (1 - CRA_FACTORS[73]), abs=0.01)
    assert first.spouse_rrsp == pytest.approx(200_000 * (1 - CRA_FACTORS[72]), abs=0.01)


@pytest.mark.parametrize("role", ["primary", "spouse"])
@pytest.mark.parametrize("other_works", [True, False])
def test_it_is_taxed_on_top_of_its_owners_salary(role, other_works):
    """The owner earns 60,000. The other adult is 50, or retired with no income."""
    other = {'primary': 'spouse', 'spouse': 'primary'}[role]
    members = [_member(role, 72, 1_000_000),
               _member(other, 50 if other_works else 65, 0, works=other_works)]
    members.sort(key=lambda m: m['role'] != 'primary')
    first = _run(*members, years=1)[0]
    tax = _tax_on_top(SALARY, 52_800, START)
    assert tax > _tax_on_top(0, 52_800, START) + 1_000
    assert first.forced_withdrawal_tax == pytest.approx(tax, abs=0.01)
    assert first.non_reg_balance == pytest.approx(52_800 - tax, abs=0.01)


@pytest.mark.parametrize("time_step", ["yearly", "monthly"])
def test_it_pays_the_bills_before_it_is_invested(time_step):
    common = dict(years=1, time_step=time_step, living_costs=60_000,
                  credit_facility_limit=300_000.0, credit_facility_rate=0.0)
    gap = _run(_member('primary', 72, 0), **common)[0].solvency_shortfall
    after_tax = 52_800 - _tax_on_top(SALARY, 52_800, START)
    assert 0 < gap < after_tax
    first = _run(_member('primary', 72, 1_000_000), **common)[0]
    assert first.credit_facility_balance == pytest.approx(0, abs=0.01)
    assert first.forced_withdrawal_to_spending == pytest.approx(gap, abs=0.01)
    assert first.non_reg_balance == pytest.approx(after_tax - gap, abs=0.01)


def test_the_yearly_check_covers_people_who_work():
    results = _run(_member('primary', 72, 1_000_000))
    ctx = {'start_year': START, 'primary_birth_year': START - 72}
    assert run_invariant('rrif_minimum_fires_from_71', results, ctx) == []
    results[1].drawdown_taxable = 0.0
    found = run_invariant('rrif_minimum_fires_from_71', results, ctx)
    assert [v.year for v in found] == [START + 1]
