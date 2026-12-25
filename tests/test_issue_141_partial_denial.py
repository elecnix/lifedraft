"""Issue #141: a loss is denied only for the part that was bought back.

The part is the smallest of what was sold at a loss, what was bought and what is still held,
over what was sold (CRA IT-456R; T4037 for "still held"). Every amount is invented."""
import re
from types import SimpleNamespace

import pytest

from countries.canada.adapter import CanadaAdapter
from rules_growth import _price_factor
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from superficial_loss import classify_window
from trajectory_invariants import run_invariant

MODES = pytest.mark.parametrize('mode', ['yearly', 'monthly'])
SOLD = {'owner': 'primary', 'amount': 20_000.0, 'sold': 50_000.0, 'account': 'non_reg'}


def window(losses, bought, *, held=(), borrowed=0.0, substitutes=False):
    accounts = {'non_reg': bought, 'borrowed': borrowed}
    return classify_window(losses, held, accounts, dict.fromkeys(accounts, 0.0), accounts, substitutes, 2027)


def test_one_fifth_bought_back_denies_one_fifth():
    result = window([SOLD], 10_000)
    assert result.denied == {'primary': 4_000}
    assert result.held == [{'year': 2027, 'owner': 'primary', 'amount': 16_000, 'sold': 40_000, 'account': 'non_reg'}]


def test_nothing_bought_denies_nothing():
    result = window([SOLD], 0)
    assert (result.denied, result.released) == ({}, {})
    assert result.held == [{'year': 2027, **SOLD}]


def test_more_bought_than_sold_denies_the_whole_loss_once():
    result = window([SOLD], 80_000)
    assert (result.denied, result.held) == ({'primary': 20_000}, [])


def test_the_oldest_loss_is_served_first_and_a_purchase_denies_only_one():
    """60,000 bought: 50,000 of it matches last year's sale, and 10,000 matches this year's."""
    last_year = {'year': 2026, 'owner': 'spouse', 'amount': 30_000.0, 'sold': 50_000.0, 'account': 'non_reg'}
    result = window([SOLD], 60_000, held=[last_year])
    assert result.denied == {'spouse': 30_000, 'primary': 4_000}
    # 45,000 bought denies nine tenths of last year's loss, and the rest is allowed.
    result = window([SOLD], 45_000, held=[last_year])
    assert (result.denied, result.released) == ({'spouse': 27_000}, {'spouse': 3_000})
    assert result.held == [{'year': 2027, **SOLD}]


def test_the_denied_part_raises_the_cost_of_the_account_that_bought():
    result = window([SOLD], 10_000, borrowed=25_000)
    assert result.denied == {'primary': 14_000}
    assert result.cost_added == {'non_reg': 4_000, 'borrowed': 10_000}


def test_a_declared_substitute_denies_nothing():
    result = window([SOLD], 50_000, substitutes=True, held=[{'year': 2026, **SOLD}])
    assert (result.denied, result.held) == ({}, [])
    assert result.released == {'primary': 20_000}


def run(mode, *, sale, savings_rate=0.1, years=1, annual_return=0.0, cost=800_000.0, held=(), interest=0.0,
        use_readvanceable=False, mortgage=0.0, born=1985, **config):
    """A working Quebec couple with 400,000 of investments. ``sale`` is a bill paid from them.
    ``savings_rate`` of their pay buys more investments, at the start of each year. ``interest``
    is the part of ``annual_return`` that is paid as interest, taxed and reinvested."""
    built = SimulationConfig(
        projection_years=years, start_year=2026, investment_return=annual_return, inflation=0.0,
        salary_growth=0.0, non_reg_yield_rate=interest, house_value=900_000.0 if mortgage else 0, mortgage_balance=mortgage,
        mortgage_rate=0.05, heloc_rate=0.05, margin_available=0,
        savings_rate=savings_rate, children=[], time_step=mode, living_costs=1.0,
        family_members=[{'role': role, 'id': role, 'gross_income': 60_000, 'birth_year': born,
                         'retirement_age': 65, 'cpp_monthly_estimated': 0, 'rrsp_room_accumulated': 0,
                         'tfsa_room_accumulated': 0} for role in ('primary', 'spouse')],
        portfolio_data={'accounts': {'non_reg': {
            'balance': 400_000.0, 'cost_basis': cost, 'yield': {'interest': interest}}}},
        cash_flows=[{'year': 2026 + year, 'amount': -bill} for year, bill in enumerate(sale) if bill],
        **config)
    simulation = FamilySimulation(built, adapter=CanadaAdapter(built), use_readvanceable=use_readvanceable)
    simulation._state.jurisdiction_state['canada']['superficial_loss_pending'] = [
        {'year': 2025, 'owner': 'primary', 'account': 'non_reg', **entry} for entry in held]
    return simulation.run()


@MODES
def test_a_projection_denies_the_part_that_was_bought(mode):
    """The investments are worth half of their cost, so each dollar sold loses a dollar.
    The household sells in the first year and buys less in the second."""
    sale, purchase = run(mode, sale=[200_000, 0], years=2)
    sold, bought = sale.realized_capital_loss, purchase.non_reg_balance - sale.non_reg_balance
    assert 1_000 < bought < sold / 5
    assert (sale.superficial_loss_denied, sale.superficial_loss_pended) == (0, pytest.approx(sold))
    assert purchase.superficial_loss_denied == pytest.approx(bought)
    assert purchase.superficial_loss_released == pytest.approx(sold - bought)
    # What was bought and what was denied both join the cost.
    assert purchase.non_reg_acb - sale.non_reg_acb == pytest.approx(2 * bought)


@MODES
def test_only_what_is_still_held_denies_a_loss(mode):
    """12,000 is invested, then most of the account is sold to repay a loan. The purchase was
    larger than what is left, so only what is left counts."""
    loan = {'id': 'loan', 'kind': 'personal_loan', 'balance': 500_000.0, 'rate': 0.0, 'payment_monthly': 0.0,
            'amortization_years': 10}
    repay = {'id': 'repay', 'target': 'loan', 'target_kind': 'consumer_loan', 'amount': 407_000.0,
             'on': '2026-06-01', 'source': 'non_reg', 'penalty': None}
    year = run(mode, sale=[0], consumer_loans=[loan], loan_prepayments=[repay])[0]
    denied = year.superficial_loss_denied
    assert year.non_reg_balance == pytest.approx(5_000)
    assert denied == pytest.approx(year.realized_capital_loss * 5_000 / 407_000) and denied > 1_000


@MODES
def test_a_held_loss_is_compared_at_this_years_price(mode):
    """50,000 sold last year would sell for 100,000 now, and the year's purchase doubled too."""
    held = [{'amount': 20_000.0, 'sold': 50_000.0}]
    flat, doubled = (run(mode, sale=[0], annual_return=price, held=held)[0] for price in (0.0, 1.0))
    assert 1_000 < flat.superficial_loss_denied < 10_000
    assert doubled.superficial_loss_denied == pytest.approx(flat.superficial_loss_denied)


@MODES
@pytest.mark.parametrize('annual_return, interest', [(0.05, 0.05), (0.30, 0.10), (-0.20, 0.05)])
def test_interest_that_is_reinvested_does_not_raise_the_price(mode, annual_return, interest):
    """The price moves by the return without the interest. The tax on the interest, 36.12%, leaves
    the account. What is left of it buys new units, at the price of the end of the year, and
    those of the first 30 days deny a part of last year's loss (#140)."""
    held = [{'amount': 20_000.0, 'sold': 50_000.0}]
    flat = run(mode, sale=[0], held=held)[0]
    year = run(mode, sale=[0], held=held, annual_return=annual_return, interest=interest)[0]
    assert year.non_reg_acb - year.superficial_loss_denied > flat.non_reg_acb - flat.superficial_loss_denied + 5_000
    bought, price = 412_000 * interest * (1 - 0.3612) * 30 / 365, 1 + annual_return - interest
    assert flat.superficial_loss_denied == pytest.approx(4_800)
    assert year.superficial_loss_denied == pytest.approx(4_800 + 20_000 * bought / (50_000 * price))


@MODES
@pytest.mark.parametrize('annual_return, interest', [(0.0, 0.0), (1.0, 0.0), (0.30, 0.10)])
def test_a_loan_that_buys_investments_again_denies_a_loss(mode, annual_return, interest):
    """The couple owns a home, and borrows back each dollar of mortgage that they repay, to invest
    it. 20,000 was lost on 100,000 sold last year. The interest of the ordinary account buys more
    of it (#140). The interest of the borrowed portfolio isn't counted yet (#437)."""
    held = [{'amount': 20_000.0, 'sold': 100_000.0}]
    house = dict(sale=[0], savings_rate=0.0, use_readvanceable=True, mortgage=200_000.0,
                 annual_return=annual_return, interest=interest)
    without, year = run(mode, **house)[0], run(mode, **house, held=held)[0]
    borrowed = year.sm_readvanced
    assert 1_000 < borrowed < 10_000
    ordinary = 400_000 * interest * (1 - 0.3612) * 30 / 365 / (1 + annual_return - interest) / 5
    assert year.superficial_loss_denied == pytest.approx(borrowed / 5 + ordinary)
    assert year.superficial_loss_released == pytest.approx(20_000 - borrowed / 5 - ordinary)
    assert year.non_reg_acb == pytest.approx(without.non_reg_acb + ordinary)
    assert year.sm_investment_cost_basis == pytest.approx(without.sm_investment_cost_basis + borrowed / 5)


@MODES
@pytest.mark.parametrize('account, price', [('non_reg', 0.90), ('borrowed', 1.0)])
def test_a_held_loss_follows_the_price_of_the_account_that_sold(mode, account, price):
    """The ordinary account pays a fee of 10%, so its price falls. The borrowed portfolio has no fee."""
    year = run(mode, sale=[0], held=[{'amount': 20_000.0, 'sold': 100_000.0, 'account': account}],
               account_mer_drag={'non_reg': {'mer_rate': 0.10}})[0]
    bought = year.non_reg_balance - 400_000 * 0.90
    assert bought == pytest.approx(10_800)
    assert year.superficial_loss_denied == pytest.approx(20_000 * bought / (100_000 * price))


@MODES
def test_interest_on_cash_does_not_raise_the_price(mode):
    """The whole account is cash that pays 3%. 12,000 is added, and the borrowed portfolio lost
    20,000 on 50,000 sold last year. A deposit isn't a purchase of investments (#140)."""
    row = run(mode, sale=[0], account_non_reg_cash={'rate': 0.03, 'balance': 400_000.0},
              held=[{'amount': 20_000.0, 'sold': 50_000.0, 'account': 'borrowed'}])[0]
    assert row.superficial_loss_denied == 0


@pytest.mark.parametrize('declared, message', [
    (dict(annual_return=-0.98), 'the non-registered account returns -98.0% and pays out 3.2% after tax'),
    (dict(annual_return=-0.90, account_mer_drag={'non_reg': {'mer_rate': 0.10}}),
     'the non-registered account returns -90.0%, pays a fee of 10.0% and pays out 3.2% after tax'),
])
def test_a_price_below_zero_is_refused(declared, message):
    with pytest.raises(ValueError, match=re.escape('In 2026, ' + message)):
        run('yearly', sale=[0], interest=0.05, **declared)


def test_a_rounding_error_is_not_a_price_below_zero():
    context = SimpleNamespace(calendar_year=2026)
    assert _price_factor(context, 'the account', -0.95, 0.05 + 1e-12, -0.95, None) == 0
    with pytest.raises(ValueError, match='below zero'):
        _price_factor(context, 'the account', -0.95, 0.05 + 1e-6, -0.95, None)


def test_investments_can_lose_everything():
    row = run('yearly', sale=[0], annual_return=-1.0, held=[{'amount': 20_000.0, 'sold': 50_000.0}])[0]
    assert (row.superficial_loss_denied, row.superficial_loss_released) == (0, 20_000)


@MODES
def test_a_loss_denied_by_the_borrowed_portfolio_comes_back_when_it_is_sold(mode):
    """A loan buys back a part of what was sold last year. That part of the loss joins the
    borrowed portfolio's cost. The couple retires the next year and sells the portfolio (#110)."""
    rows = run(mode, sale=[0], savings_rate=0.0, use_readvanceable=True, mortgage=200_000.0, years=2, born=1962,
               cost=400_000.0, held=[{'amount': 20_000.0, 'sold': 5_000.0}],
               retirement_data={'spending_target': 600_000, 'oas_annual_max': 0, 'liquidate_to_target': True})
    denied = rows[0].superficial_loss_denied
    assert denied == pytest.approx(4 * rows[0].sm_readvanced) and denied > 10_000
    assert rows[1].sm_investment_balance == 0 < rows[1].sm_unwind_proceeds
    assert rows[1].realized_capital_loss == pytest.approx(denied)


@MODES
def test_a_home_sold_for_less_than_it_owes_does_not_hide_a_purchase(mode):
    """The home costs 5,000 to leave, out of the same account. The year's savings still bought
    back a part of what was sold last year (#645)."""
    held = [{'amount': 20_000.0, 'sold': 50_000.0}]
    without = run(mode, sale=[0], held=held)[0]
    year = run(mode, sale=[0], held=held, principal_sale={
        'year': 2026, 'value_share': 100_000.0, 'acb_share': 100_000.0, 'selling_costs': 105_000.0,
        'owner_roles': {'primary': 1.0}, 'designated_principal_residence_years': []})[0]
    assert year.principal_sale_proceeds_invested < -1_000
    assert year.superficial_loss_denied == pytest.approx(without.superficial_loss_denied) != 0


@MODES
def test_no_loss_goes_missing_when_a_part_is_denied(mode):
    rows = run(mode, sale=[100_000, 0, 60_000, 0], years=4)
    assert any(r.superficial_loss_denied and r.superficial_loss_released for r in rows)
    assert run_invariant('capital_losses_accounted', rows) == []
    assert run_invariant('capital_loss_pool_conserved', rows) == []
