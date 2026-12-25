"""Issue #691: an emergency sale costs the same tax and OAS as a planned withdrawal.

When a year is short of cash, the engine sells savings to pay for it. That sale
used one flat rate, the first adult's bracket on work income, whatever the
amount and whoever owned the money, and it never took back any OAS. A dated
expense makes an emergency sale here, and a higher spending target makes a
planned withdrawal of the same cash. Every amount is invented.
"""

from types import SimpleNamespace

import pytest

from rule_registry import RULES, YearWorkingState
from countries.canada.withdrawal_tax import Income
from rules_solvency import income_so_far as income_before_a_sale, sell_for_cash
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from tax_calculator import tax_on_income
from tax_data import default_tax_provider
from trajectory_invariants import run_invariant

BRACKETS = default_tax_provider().get_combined_brackets(2026, 'quebec')
OAS, OAS_THRESHOLD = 8_908.0, 95_323.0
MODES = pytest.mark.parametrize('mode', ['yearly', 'monthly'])


def tax(start, added):
    """The tax that ``added`` costs on top of an income of ``start``."""
    return tax_on_income(start + added, BRACKETS) - tax_on_income(start, BRACKETS)


def retired(role, pension, **accounts):
    """67 years old, with 6,000 of QPP, 8,908 of OAS and this pension."""
    return {'role': role, 'id': role, 'gross_income': 0, 'birth_year': 1959, 'retirement_age': 65,
            'cpp_monthly_estimated': 500, 'pension_income_annual': pension, 'rrsp_room_accumulated': 0,
            'tfsa_room_accumulated': 0, **accounts}


def working(role, pay, **accounts):
    return {'role': role, 'id': role, 'gross_income': pay, 'birth_year': 1980, 'retirement_age': 65,
            'cpp_monthly_estimated': 0, 'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0, **accounts}


def first_year(mode, members, *, spending=0, expense=0, pot=(0, 0), order=('tfsa', 'non_reg', 'rrsp'), living_costs=None,
               **config):
    balance, cost = pot
    portfolio = {'accounts': {'non_reg': {'balance': balance, 'cost_basis': cost}}}
    config = {'savings_rate': 0.0, **config}
    return FamilySimulation(SimulationConfig(
        projection_years=1, start_year=2026, investment_return=0.0, non_reg_yield_rate=0.0, inflation=0.0,
        salary_growth=0.0, house_value=0, mortgage_balance=0, mortgage_rate=0.05, amortization_years=25,
        margin_available=0, children=[], time_step=mode, living_costs=living_costs, family_members=members,
        portfolio_data=portfolio, cash_flows=[{'year': 2026, 'amount': -expense}] if expense else [],
        retirement_data={'spending_target': spending, 'oas_annual_max': OAS, 'oas_clawback_threshold': OAS_THRESHOLD,
                         'drawdown_order': list(order)}, **config)).run()[0]


def couple(first=None, second=None, pensions=(10_000, 75_000)):
    """The couple of the issue: 16,000 and 81,000 of pension and QPP."""
    return [retired('primary', pensions[0], **(first or {})), retired('spouse', pensions[1], **(second or {}))]


# What the couple receives, so that spending it leaves nothing to sell for.
INCOME = 16_000 + 81_000 + 2 * OAS


def sale(year, source='registered'):
    return next(event for event in year.forced_liquidation_events if event['source'] == source)


def left(year):
    return year.total_rrsp + year.non_reg_balance + year.total_tfsa


# --- the tax of the issue's table, worked out there by hand ---


@MODES
@pytest.mark.parametrize('owner, cash, income_tax, oas_back', [
    ('first', 34_532.07, 12_909.73, 0.0),
    ('second', 22_490.60, 18_647.18, 6_304.02)])
def test_a_sale_is_taxed_on_its_owners_income(mode, owner, cash, income_tax, oas_back):
    year = first_year(mode, couple(**{owner: {'rrsp_balance': 500_000}}), spending=INCOME, expense=cash)
    assert sale(year)['gross_drawn'] == pytest.approx(47_441.80, abs=0.02)
    assert year.forced_liquidation_tax == pytest.approx(income_tax, abs=0.02)
    assert year.forced_liquidation_oas_taken_back == pytest.approx(oas_back, abs=0.02)
    assert year.oas_income == pytest.approx(2 * OAS - oas_back, abs=0.02)
    assert not year.ruined


# --- planned or in an emergency, the same cash costs the same ---


@MODES
@pytest.mark.parametrize('accounts', [
    dict(first={'rrsp_balance': 500_000}), dict(second={'rrsp_balance': 500_000}),
    dict(second={'spousal_rrsp_balance': 500_000}),
    dict(first={'rrsp_balance': 30_000}, second={'rrsp_balance': 500_000}),
    dict(second={'rrsp_balance': 500_000}, pensions=(10_000, 94_000))])
@pytest.mark.parametrize('planned, emergency', [(0, 40_000), (0, 90_000), (20_000, 10_000), (2_000, 3_000)])
def test_an_emergency_costs_the_same_as_a_plan(mode, accounts, planned, emergency):
    """Including the planned order: the first adult's RRSP, the spousal one, then the second adult's own."""
    income = sum(accounts.get('pensions', (10_000, 75_000))) + 12_000 + 2 * OAS
    both = first_year(mode, couple(**accounts), spending=income + planned, expense=emergency)
    one = first_year(mode, couple(**accounts), spending=income + planned + emergency)
    assert both.solvency_shortfall == pytest.approx(emergency, abs=0.01)
    assert not one.forced_liquidation_events
    for account in ('primary_rrsp', 'spousal_rrsp', 'spouse_rrsp', 'oas_income'):
        assert getattr(both, account) == pytest.approx(getattr(one, account), abs=0.02), account


# --- where each adult's income starts ---


@MODES
@pytest.mark.parametrize('worker_sells', [True, False])
def test_each_rrsp_is_taxed_on_its_own_owner(mode, worker_sells):
    """The first adult still works for 120,000. The second is retired with 16,000."""
    rrsp = {'rrsp_balance': 500_000}
    year = first_year(mode, [working('primary', 120_000, **(rrsp if worker_sells else {})),
                             retired('spouse', 10_000, **({} if worker_sells else rrsp))],
                      spending=150_000, order=['non_reg'])
    sold = sale(year)['gross_drawn']
    assert sold > 40_000
    assert year.forced_liquidation_tax == pytest.approx(tax(120_000 if worker_sells else 16_000, sold), abs=0.02)


@MODES
def test_a_workers_sale_starts_after_the_deductions(mode):
    """What went into the RRSP this year is deducted, so the income that the sale is added to is lower."""
    year = first_year(mode, [working('primary', 120_000, rrsp_balance=500_000, rrsp_room_accumulated=20_000)],
                      living_costs=120_000, savings_rate=0.2)
    deducted = sum(claim['amount'] for claim in year.deduction_claims)
    sold = sale(year)['gross_drawn']
    assert deducted > 4_000 and sold > 30_000
    assert year.forced_liquidation_tax == pytest.approx(tax(120_000 - deducted, sold), abs=0.02)


@MODES
def test_an_rrsp_starts_above_the_gain_sold_before_it(mode):
    """Investments of 50,000 that cost nothing add 25,000 to the first adult's income."""
    year = first_year(mode, couple(first={'rrsp_balance': 500_000}), spending=INCOME, expense=80_000, pot=(50_000, 0))
    assert sale(year, 'non_reg')['tax'] == pytest.approx(tax(16_000, 25_000), abs=0.02)
    assert sale(year)['tax'] == pytest.approx(tax(41_000, sale(year)['gross_drawn']), abs=0.02)


@MODES
def test_a_forced_minimum_counts_in_the_income(mode):
    """At 72, the first adult's RRIF minimum of 5.40% comes out before the sale."""
    first = {'rrsp_balance': 500_000, 'birth_year': 1954}
    year = first_year(mode, couple(first=first), spending=INCOME, expense=80_000)
    minimum = 500_000 - year.primary_rrsp - sale(year)['gross_drawn']
    assert minimum == pytest.approx(27_000, abs=0.02)
    assert year.forced_liquidation_tax == pytest.approx(tax(16_000 + minimum, sale(year)['gross_drawn']), abs=0.02)


@MODES
def test_a_sold_cottages_gain_counts_in_the_income(mode):
    """Its taxable half is income of its owner before the emergency sale. The cottage's own tax starts at 0, not
    above the pension: that is how property sales work today, and this test doesn't say that it's right."""
    cottage = {'id': 'cottage', 'value_share': 200_000, 'acb_share': 100_000, 'secured_share': 0.0, 'net_equity': 200_000,
               'sale': {'year': 2026, 'selling_costs': 0.0, 'owner_roles': {'primary': 1.0},
                        'designated_principal_residence_years': []}}
    year = first_year(mode, couple(first={'rrsp_balance': 500_000}), spending=INCOME, expense=300_000, properties=[cottage])
    assert year.sale_disposition_tax == pytest.approx(tax(0, 50_000), abs=0.02)
    assert year.forced_liquidation_tax == pytest.approx(tax(16_000 + 50_000, sale(year)['gross_drawn']), abs=0.02)


# --- the other accounts ---


@MODES
def test_a_sale_at_a_loss_reports_the_loss(mode):
    year = first_year(mode, couple(first={'rrsp_balance': 500_000}), spending=INCOME, expense=80_000, pot=(50_000, 100_000))
    assert year.forced_liquidation_realized_loss == sale(year, 'non_reg')['realized_gain'] == pytest.approx(-50_000)
    assert sale(year, 'non_reg')['tax'] == 0
    assert sale(year)['tax'] == pytest.approx(tax(16_000, sale(year)['gross_drawn']), abs=0.02)


@MODES
@pytest.mark.parametrize('owner, pay', [('primary', 60_000), ('spouse', 100_000)])
def test_an_fhsa_is_taxed_on_its_owner(mode, owner, pay):
    fhsa = {'fhsa_balance': 40_000, 'fhsa_room_accumulated': 0}
    members = [working('primary', 60_000, **(fhsa if owner == 'primary' else {})),
               working('spouse', 100_000, **(fhsa if owner == 'spouse' else {}))]
    net_pay = first_year(mode, members, living_costs=1).after_tax_income
    year = first_year(mode, members, living_costs=net_pay + 10_000)
    assert year.solvency_covered == pytest.approx(10_000, abs=0.01)
    assert year.forced_liquidation_tax == pytest.approx(tax(pay, sale(year, 'fhsa')['gross_drawn']), abs=0.02)


@MODES
@pytest.mark.parametrize('owner, income', [('primary', 16_000), ('spouse', 81_000)])
def test_a_lif_is_taxed_on_its_owner(mode, owner, income):
    lira = {'balance': 300_000, 'birth_year': 1959, 'conversion_year': 2025, 'jurisdiction': 'quebec',
            'reference_rate': 0.06, 'owner': owner}
    year = first_year(mode, couple(), spending=INCOME, expense=60_000, lira_data=lira)
    sold = sale(year, 'lif')['gross_drawn']
    assert year.forced_liquidation_tax == pytest.approx(tax(income + year.lif_withdrawal, sold), abs=0.02)


@MODES
def test_the_second_owners_fhsa_means_that_savings_are_left(mode):
    """Issue #712. The plan leaves out the FHSA, so the check cashes it. The withdrawals didn't run out of money."""
    members = couple(first={'fhsa_balance': 0, 'fhsa_room_accumulated': 0},
                     second={'fhsa_balance': 100_000, 'fhsa_room_accumulated': 0})
    year = first_year(mode, members, spending=INCOME + 20_000)
    assert year.solvency_covered == pytest.approx(20_000, abs=0.01)
    assert year.drawdown_shortfall == 0
    assert not year.ruined


@MODES
@pytest.mark.parametrize('first', [{}, {'birth_year': 1951, 'rrsp_balance': 20_000}], ids=['no RRSP', 'a forced minimum'])
def test_an_fhsa_too_small_for_the_gap_does_not_hide_it(mode, first):
    """The withdrawals leave 50,000 unpaid, and an FHSA of 5,000 can't pay that.

    With an RRSP of 20,000, taxed at 25.69%, they bring 14,862 and leave 35,138. Of that, 864.97 was to come from the
    75-year-old's forced minimum (5.82%, taxed the same), and the FHSA pays that part."""
    members = couple(first={'fhsa_balance': 0, 'fhsa_room_accumulated': 0, **first},
                     second={'fhsa_balance': 5_000, 'fhsa_room_accumulated': 0})
    year = first_year(mode, members, spending=INCOME + 50_000)
    assert year.ruined and year.solvency_covered > 1_000
    if first:
        assert year.rrif_slice_unfunded == year.rrif_slice_covered == pytest.approx(864.97, abs=0.01)
        assert year.drawdown_shortfall == pytest.approx(34_273.03, abs=0.01)
    else:
        assert year.drawdown_shortfall == pytest.approx(50_000, abs=0.01)
    assert run_invariant('drawdown_shortfall_surfaced', [year], {}) == []


@MODES
def test_one_persons_locked_rrsp_does_not_hold_back_the_others(mode):
    locked = {'rrsp': [{'balance': 100_000, 'unlock_age': 70, 'owner_birth_year': 1959, 'owner': 'primary'}]}
    year = first_year(mode, couple(first={'rrsp_balance': 100_000}, second={'rrsp_balance': 100_000}), spending=INCOME,
                      expense=20_000, account_locked=locked)
    assert year.primary_rrsp == pytest.approx(100_000)
    assert year.spouse_rrsp == pytest.approx(100_000 - sale(year)['gross_drawn'])
    assert not year.ruined


# --- the income that a sale starts from ---


@pytest.mark.parametrize('retired, base', [(False, 100_000), (True, 16_000)])
@pytest.mark.parametrize('role, already, change', [
    ('primary', {'drawdown_income_by_owner': {'primary': Income(rrsp=7_000)}}, 7_000),
    ('primary', {'heloc_servicing_taxable': 7_000}, 7_000),
    ('primary', {'loan_prepayment_taxable': 7_000}, 7_000),
    ('primary', {'forced_taxable_by_owner': {'primary': 7_000, 'spouse': 900}}, 7_000),
    ('primary', {'sale_income_by_owner': {'primary': Income(taxable_gains=7_000), 'spouse': Income(other=900)}}, 7_000),
    ('primary', {'drawdown_income_by_owner': {'spouse': Income(rrsp=7_000)}}, 0),
    ('spouse', {'drawdown_income_by_owner': {'spouse': Income(rrsp=7_000)}}, 7_000),
    ('spouse', {'forced_taxable_by_owner': {'primary': 900, 'spouse': 7_000}}, 7_000),
    ('spouse', {'sale_income_by_owner': {'primary': Income(taxable_gains=900), 'spouse': Income(other=7_000)}}, 7_000),
    ('spouse', {'heloc_servicing_taxable': 7_000, 'loan_prepayment_taxable': 7_000}, 0)])
def test_what_the_year_already_took_out_comes_first(retired, base, role, already, change):
    assert income_so_far(retired, role, **already) == base + change


@pytest.mark.parametrize('role, already, change', [
    ('primary', {'rrsp_deducted_by_owner': {'primary': 7_000, 'spouse': 900}}, -7_000),
    ('spouse', {'rrsp_deducted_by_owner': {'primary': 900, 'spouse': 7_000}}, -7_000),
    ('primary', {'sm_interest_deduction': 7_000}, -7_000),
    ('spouse', {'sm_interest_deduction': 7_000}, 0)])
def test_a_workers_deductions_lower_the_income(role, already, change):
    assert income_so_far(False, role, **already) == 100_000 + change


def income_so_far(retired, role, **already):
    """For someone with 100,000 of pay or 16,000 of pension."""
    ctx = SimpleNamespace(primary_retired=retired, spouse_retired=retired, primary_taxable_income=100_000,
                          spouse_taxable_income=100_000)
    year = YearWorkingState(year=0, drawdown_other_taxable_income_primary=16_000,
                            drawdown_other_taxable_income_spouse=16_000, **already)
    return income_before_a_sale(year, ctx, role).besides_oas


# --- two sales in the same year ---


def second_sale(monkeypatch, cash):
    """Sell for this much more, right after the cash check. Returns the list that gets its steps."""
    check, steps = RULES['solvency'], []

    def both(ws, ctx):
        fired = check(ws, ctx)
        steps.extend(sell_for_cash(ws, ctx, cash)[1])
        return fired
    monkeypatch.setitem(RULES, 'solvency', both)
    return steps


def assert_same_cost(twice, once):
    for amount in ('gross_drawn', 'tax'):
        assert sum(e[amount] for e in twice.forced_liquidation_events) == pytest.approx(
            sum(e[amount] for e in once.forced_liquidation_events), abs=0.02), amount
    for left_over in ('forced_liquidation_tax', 'forced_liquidation_oas_taken_back', 'primary_rrsp', 'spouse_rrsp', 'lif_balance', 'total_assets', 'oas_income'):
        assert getattr(twice, left_over) == pytest.approx(getattr(once, left_over), abs=0.02), left_over


@MODES
@pytest.mark.parametrize('accounts', [
    dict(second={'rrsp_balance': 500_000}),
    dict(first={'rrsp_balance': 20_000}, second={'rrsp_balance': 500_000}, pensions=(94_000, 75_000))])
def test_two_sales_cost_the_same_as_one(mode, accounts, monkeypatch):
    """20,000 then 10,000, or 30,000 at once. The second sale starts from the balances, the income and the OAS
    that the first one left. Investments with a gain are left out: two sales cost more than one until #695."""
    def run(cash):
        spending = sum(accounts.get('pensions', (10_000, 75_000))) + 12_000 + 2 * OAS
        return first_year(mode, couple(**accounts), spending=spending, expense=cash)
    once = run(30_000)
    steps = second_sale(monkeypatch, 10_000)
    twice = run(20_000)
    assert steps and len(twice.forced_liquidation_events) > len(steps)
    assert_same_cost(twice, once)


@MODES
def test_two_sales_share_the_lifs_yearly_maximum(mode, monkeypatch):
    """The first adult's LIF opens this year. At 73 on December 31, 2025, it can give 7.6397% of 300,000, or
    22,919.10 (OSFI's table for 2026). The first sale takes part of that. The second takes the rest, then goes on
    to the FHSA. The amounts are worked out by hand."""
    members = couple(first={'birth_year': 1952},
                     second={'rrsp_balance': 15_000, 'fhsa_balance': 90_000, 'fhsa_room_accumulated': 0})
    lif = {'balance': 300_000, 'birth_year': 1952, 'conversion_year': 2025, 'jurisdiction': 'federal',
           'reference_rate': 0.06, 'owner': 'primary'}

    def sold(events):
        return [(e['source'], pytest.approx(e['gross_drawn'], abs=0.02), pytest.approx(e['tax'], abs=0.02))
                for e in events]
    once = first_year(mode, members, spending=INCOME, expense=30_000, lira_data=lif)
    steps = second_sale(monkeypatch, 10_000)
    twice = first_year(mode, members, spending=INCOME, expense=20_000, lira_data=lif)
    second = [('lif', 6_964.65, 1_789.22), ('fhsa', 9_870.23, 3_565.13)]
    assert sold(steps) == second
    assert sold(twice.forced_liquidation_events) == [
        ('registered', 15_000, 5_418.00), ('lif', 15_954.45, 4_098.70), *second]
    assert sold(once.forced_liquidation_events) == [
        ('registered', 15_000, 5_418.00), ('lif', 22_919.10, 5_887.92), ('fhsa', 9_870.23, 3_565.13)]
    assert once.oas_income == pytest.approx(2 * OAS - 2_918.28, abs=0.02)
    assert_same_cost(twice, once)


# --- when the savings run out ---


@MODES
def test_a_household_with_nothing_to_sell_gives_back_no_oas(mode):
    """What the pension alone makes them owe in a year without a withdrawal is #329's."""
    year = first_year(mode, couple(pensions=(10_000, 94_000)), spending=INCOME + 19_000, expense=1_000)
    assert year.ruined and year.solvency_covered == 0
    assert year.oas_income == 2 * OAS


@MODES
def test_the_oas_that_a_small_account_cannot_replace_is_unpaid(mode):
    """Selling the last 1,000 makes the year's OAS recovery due, and it is more than the sale brings in."""
    income = 16_000 + 100_000 + 2 * OAS
    year = first_year(mode, couple(second={'rrsp_balance': 1_000}, pensions=(10_000, 94_000)), spending=income, expense=500)
    given_back = 0.15 * (100_000 + OAS + 1_000 - OAS_THRESHOLD)
    assert year.ruined and year.total_rrsp == pytest.approx(0, abs=0.01)
    assert year.oas_income == pytest.approx(2 * OAS - given_back, abs=0.02)
    assert year.solvency_shortfall - year.solvency_covered == pytest.approx(
        500 + given_back - (1_000 - tax(100_000, 1_000)), abs=0.02)
