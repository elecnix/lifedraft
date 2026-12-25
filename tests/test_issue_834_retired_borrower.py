"""Issue #834: a dollar of a retired borrower's interest lowers Quebec's tax at most once,
and one that lowered nothing still waits.

The planned withdrawal takes the year's interest off CPP, pension and rent on the combined
brackets, so Quebec's tax can fall without the limit of Schedule N (#329). The pension's own
tax isn't charged yet, so taking the interest off only moves the withdrawal to lower
brackets. The expected figures are worked out here from Quebec's brackets of 2026.
"""
import copy

import pytest

import test_issue_1035_qc_cap as home_loan
from countries.canada.adapter import CanadaAdapter
from objective import compute_after_tax_estate
from rules_quebec_limit import _interest_worth
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy

STEPS = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])

ALL_RRSP = AllocationStrategy(name='RRSP', rrsp_pct=1.0, spousal_rrsp_pct=0.0, tfsa_pct=0.0,
                              resp_pct=0.0, non_reg_pct=0.0)


def retired_years(time_step='yearly', cpp=1_400, province='qc', age=68, dividends=0.0,
                  waiting=0.0, spending=90_000, borrowed=home_loan.LUMP_SUM, rent=0,
                  first=('rrsp', 'tfsa', 'non_reg'), living_costs=None, sale=None, years=3,
                  into_rrsp=False, invested=0, spouse=None):
    """Borrowed 480,000 to invest, with no return, so Quebec allows no interest at all."""
    doc = copy.deepcopy(home_loan._cfg(
        province, projection_years=years, yield_dict={'eligible_dividends': dividends}))
    doc['assumptions']['investment_return'] = 0.0
    doc['family']['members'][0].update(
        birth_year=2026 - age, rrsp_balance=900_000, gross_income=0 if age > 65 else 60_000,
        cpp_monthly_estimated=cpp)
    doc['portfolio']['accounts']['non_reg'].update(balance=invested, cost_basis=invested)
    if spouse:
        doc['family']['members'].append({**doc['family']['members'][0], 'role': 'spouse', **spouse})
    if into_rrsp:
        doc['family']['members'][0]['rrsp_room_accumulated'] = 100_000
        doc['accounts']['rrsp_annual_max'] = 30_000
    cfg = SimulationConfig.from_dict(doc)
    cfg.savings_rate = 0.2 if into_rrsp else cfg.savings_rate
    cfg.time_step = time_step
    cfg.retirement_data = {'spending_target': spending, 'oas_annual_max': 0.0,
                           'drawdown_order': list(first)}
    cfg.living_costs = living_costs or cfg.living_costs
    cfg.properties = [sale] if sale else []
    if rent:
        cfg.properties.append({'id': 'let', 'kind': 'rental', 'net_equity': 500_000, 'rental': {
            'gross_rent_annual': rent, 'expenses_annual': 0, 'mortgage_interest_annual': 0.0,
            'owner_roles': {'primary': 1.0, 'spouse': 0.0}}})
    simulation = FamilySimulation(cfg, adapter=CanadaAdapter(cfg), use_readvanceable=False,
                                  deduct_later=False, lump_sum=borrowed,
                                  strategy=ALL_RRSP if into_rrsp else None)
    simulation._state.jurisdiction_state['canada']['qc_carry_forward'] = waiting
    return simulation.run(), doc


BRACKETS = [(0, 0.14), (54_345, 0.19), (108_680, 0.24), (132_245, 0.2575)]


def quebec_tax(income):
    tops = [bottom for bottom, _ in BRACKETS[1:]] + [float('inf')]
    return sum(rate * max(0.0, min(income, top) - bottom)
               for (bottom, rate), top in zip(BRACKETS, tops))


@STEPS
@pytest.mark.parametrize('spending', [0, 12_000, 17_000, 40_000])
def test_interest_that_lowers_no_tax_still_waits(time_step, spending):
    """With 16,800 of CPP, these withdrawals stay in the first bracket, 14%, with or without
    the interest. So Quebec's tax is the same, and all of the interest waits."""
    years, _ = retired_years(time_step, spending=spending)
    assert years[-1].sm_qc_carry_forward == pytest.approx(
        sum(home_loan._traced_interest(year) for year in years))


@STEPS
@pytest.mark.parametrize('spending', [60_000, 75_000, 90_000, 150_000])
@pytest.mark.parametrize('cpp', [1_400, 2_500])
def test_what_stops_waiting_is_worth_the_tax_saved(time_step, spending, cpp):
    """The interest that no longer waits, at the top of the year's income, is worth exactly
    what the withdrawal's lower brackets saved."""
    first = retired_years(time_step, spending=spending, cpp=cpp)[0][0]
    interest, pension, drawn = (home_loan._traced_interest(first), 12 * cpp,
                                first.drawdown_taxable)
    off = min(interest, pension)
    saved = (quebec_tax(pension + drawn) - quebec_tax(pension)
             - quebec_tax(pension - off + drawn) + quebec_tax(pension - off))
    used = interest - first.sm_qc_carry_forward
    assert saved > 0 and 0 < used < off
    assert quebec_tax(pension + drawn) - quebec_tax(pension + drawn - used) == (
        pytest.approx(saved, abs=0.01))


@pytest.mark.parametrize('saved, income, interest, expected', [
    # 1,000 at 24%, the rate of the top of an income of 120,000.
    (1_000.0, 120_000.0, 10_000.0, 1_000 / 0.24),
    # 6,320 of the 115,000 are taxed at 24%, for 1,516.80. The other 1,299.20 is at 19%.
    (2_816.0, 115_000.0, 50_000.0, 6_320 + 1_299.20 / 0.19),
    # Income just above a bracket: a saving of 25 cents.
    (0.25, 54_350.0, 20_000.0, 0.25 / 0.19),
    (0.0, 54_350.0, 20_000.0, 0.0),
    # Never more than was deducted, and no error on an income without tax.
    (9_999.0, 120_000.0, 10_000.0, 10_000.0),
    (0.0, 0.0, 10_000.0, 10_000.0),
])
def test_the_interest_that_a_saving_is_worth(saved, income, interest, expected):
    assert _interest_worth(saved, income, interest, quebec_tax) == (
        pytest.approx(expected, abs=0.01))


@STEPS
@pytest.mark.parametrize('age', [66, 68, 72, 80])
@pytest.mark.parametrize('cpp', [0, 800, 1_400, 4_000])
@pytest.mark.parametrize('spending', [0, 17_000, 60_000, 90_000, 150_000])
def test_over_a_life_the_interest_is_deducted_once(time_step, age, cpp, spending):
    """The tax saved in the pension years plus the tax saved at death is what one deduction
    of each dollar would save: in the year that used it, or at death for what still waits.
    So it's never above the interest at the highest rate."""
    years, doc = retired_years(time_step, age=age, cpp=cpp, spending=spending)
    interest = saved = once = waited = 0.0
    for year in years:
        owed, pension = home_loan._traced_interest(year), 12 * cpp
        drawn = year.drawdown_taxable  # with the forced minimum
        off = min(owed, pension)
        this_year = (quebec_tax(pension + drawn) - quebec_tax(pension)
                     - quebec_tax(pension - off + drawn) + quebec_tax(pension - off))
        used = owed + waited - year.sm_qc_carry_forward
        assert -0.01 <= used <= off + 0.01
        once += quebec_tax(pension + drawn) - quebec_tax(pension + drawn - used)
        interest, saved, waited = interest + owed, saved + this_year, year.sm_qc_carry_forward
    years[-1].non_reg_acb = 0.0
    at_death = compute_after_tax_estate(years, doc).qc_carryforward_relief
    assert saved == pytest.approx(once, abs=0.05)
    assert at_death <= 0.2575 * waited + 0.01
    assert saved + at_death <= 0.2575 * interest + 0.05


@STEPS
@pytest.mark.parametrize('rent', [5_000, 15_000])
def test_a_small_rent_is_taxed_from_its_first_dollar(time_step, rent):
    """The program charges Quebec's 14% on a retiree's rent without the basic amount (#325),
    so the interest taken off the rent really lowers that tax. On the return, the credits
    would already cancel it. What was used doesn't wait: the household had its tax back."""
    year = retired_years(time_step, cpp=0, spending=0, rent=rent, years=1)[0][0]
    interest = home_loan._traced_interest(year)
    assert interest > rent
    assert year.sm_qc_carry_forward == pytest.approx(interest - rent)


@STEPS
def test_a_small_pension_and_withdrawal_save_nothing(time_step):
    """The credits would cancel the tax on such an income. The interest lowers no tax in the
    program either, because both places are taxed at 14%, so all of it waits."""
    for cpp in (0, 400, 800):
        year = retired_years(time_step, cpp=cpp, spending=15_000, years=1)[0][0]
        assert year.sm_qc_carry_forward == pytest.approx(home_loan._traced_interest(year))


@STEPS
def test_an_emergency_sale_counts_among_the_withdrawals(time_step):
    """No withdrawal is planned, because the TFSA is empty. The yearly check sells the
    investments without a gain, then RRSP money, on top of the pension that the interest
    lowered."""
    year = retired_years(time_step, first=('tfsa',), years=1, spending=600_000,
                         living_costs=600_000)[0][0]
    drawn = sum(event['gross_drawn'] for event in year.forced_liquidation_events
                if event['source'] == 'registered')
    assert year.drawdown_taxable == 0 and drawn > 60_000
    off = min(home_loan._traced_interest(year), 16_800)
    saved = (quebec_tax(16_800 + drawn) - quebec_tax(16_800)
             - quebec_tax(16_800 - off + drawn) + quebec_tax(16_800 - off))
    used = home_loan._traced_interest(year) - year.sm_qc_carry_forward
    assert quebec_tax(16_800 + drawn) - quebec_tax(16_800 + drawn - used) == (
        pytest.approx(saved, abs=0.01))
    assert used > 0


@STEPS
def test_what_waits_without_a_loan_stays_for_a_retiree(time_step):
    """Nothing gives a retiree the saving against dividends yet (#329), so what waits isn't
    used up for nothing."""
    years, _ = retired_years(time_step, borrowed=0, invested=500_000, waiting=30_000.0,
                             dividends=0.02)
    assert [year.sm_qc_carry_forward for year in years] == [30_000.0] * 3


@STEPS
def test_without_a_pension_all_of_it_waits(time_step):
    years, _ = retired_years(time_step, cpp=0)
    assert years[-1].sm_qc_carry_forward == pytest.approx(
        sum(home_loan._traced_interest(year) for year in years))


@STEPS
def test_a_borrower_who_works_is_not_affected(time_step):
    years, _ = retired_years(time_step, age=50)
    assert years[-1].sm_qc_carry_forward == pytest.approx(
        sum(home_loan._traced_interest(year) for year in years))


def test_the_estate_deducts_only_what_still_waits():
    """A gain at death larger than all the interest releases what waits, and no more."""
    relief = {}
    for spending in (12_000, 90_000):
        years, doc = retired_years(spending=spending)
        years[-1].non_reg_acb = 0.0
        relief[spending] = compute_after_tax_estate(years, doc).qc_carryforward_relief
        assert relief[spending] == pytest.approx(0.2575 * years[-1].sm_qc_carry_forward)
    assert 0 < relief[90_000] < relief[12_000]


@STEPS
def test_what_quebec_allowed_is_not_counted_twice(time_step):
    """Dividends let Quebec allow a part of the interest. That part never waited, so it
    comes first in what lowered the tax, and the same interest waits as without dividends."""
    with_dividends, without = (retired_years(time_step, dividends=d)[0][0]
                               for d in (0.001, 0.0))
    assert with_dividends.sm_qc_carry_forward == pytest.approx(without.sm_qc_carry_forward)


@STEPS
def test_outside_quebec_what_waits_is_left_alone(time_step):
    years, _ = retired_years(time_step, province='on', waiting=5_000.0)
    assert [year.sm_qc_carry_forward for year in years] == [5_000.0] * 3
