"""Issue #140: every purchase of the year can deny a loss, and cash is never one.

A RRIF minimum that isn't spent, a tax refund and RESP money all buy investments after the
year's contributions. Cash in the account is neither sold at a loss nor bought back. Every
amount is invented."""
from dataclasses import replace

import pytest

from countries.canada.adapter import CanadaAdapter
from countries.canada.amt import AMTCredit
from rule_registry import YearWorkingState
from rules_retirement_income import record_sale_loss
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy
from test_issue_141_partial_denial import run as run_couple
from test_issue_568_aip_rrsp_transfer import _config as collapsed_resp
from test_issue_576_resp_study_reinvestment import _config as studying_child
from test_issue_828_losses_at_year_end import adult, run

MODES = pytest.mark.parametrize('mode', ['yearly', 'monthly'])
HELD = {'owner': 'primary', 'amount': 40_000.0, 'sold': 200_000.0, 'account': 'non_reg'}


def first_year(config, *, rrsp=0.0, held=HELD):
    """The first year of a household that sold for 200,000 last year, 40,000 below cost."""
    strategy = AllocationStrategy(
        name='one account', rrsp_pct=rrsp, spousal_rrsp_pct=0.0, tfsa_pct=1.0 - rrsp, fhsa_pct=0.0,
        resp_pct=0.0, non_reg_pct=0.0, spousal_splitting=False)
    simulation = FamilySimulation(config, adapter=CanadaAdapter(config), strategy=strategy,
                                  use_readvanceable=False, deduct_later=False)
    simulation._state.jurisdiction_state['canada']['superficial_loss_pending'] = [{'year': 2025, **held}]
    return simulation.run()[0]


def flat(document):
    """Without a return or a payout, so the price of the investments doesn't change."""
    document['assumptions']['investment_return'] = 0.0
    return replace(SimulationConfig.from_dict(document), non_reg_yield_rate=0.0)


def assert_bought_back(year, bought):
    """A fifth of each dollar bought back is denied, and it raises the cost of the account."""
    assert bought > 1_000
    assert year.superficial_loss_denied == pytest.approx(bought / 5, abs=0.01)
    assert year.superficial_loss_released == pytest.approx(40_000 - bought / 5, abs=0.01)


@MODES
def test_a_rrif_minimum_that_is_invested_denies_a_loss(mode):
    members = [adult('primary', pension=40_000, birth_year=1950, rrsp_balance=1_000_000.0), adult('spouse', 60_000)]
    year = run(mode, members=members, held=[HELD])[0]
    assert_bought_back(year, year.forced_withdrawal_reinvested)
    assert year.non_reg_acb == pytest.approx(year.non_reg_balance + year.superficial_loss_denied, abs=0.01)


@MODES
def test_a_rrif_minimum_that_pays_the_bills_denies_nothing(mode):
    members = [adult('primary', pension=40_000, birth_year=1950, rrsp_balance=1_000_000.0), adult('spouse', 0)]
    year = run(mode, members=members, held=[HELD], bills=[400_000.0])[0]
    assert (year.forced_withdrawal_reinvested, year.superficial_loss_denied) == (0, 0)


@MODES
def test_the_rrsp_refund_that_is_invested_denies_a_loss(mode):
    config = SimulationConfig(
        projection_years=1, start_year=2026, investment_return=0.0, inflation=0.0, salary_growth=0.0,
        non_reg_yield_rate=0.0, province='quebec', house_value=0, mortgage_balance=0, margin_available=0,
        savings_rate=0.10, children=[], time_step=mode, living_costs=1.0,
        family_members=[{**adult(role, 100_000), 'rrsp_room_accumulated': 50_000} for role in ('primary', 'spouse')],
        portfolio_data={'accounts': {'non_reg': {'balance': 0.0, 'cost_basis': 0.0}}})
    year = first_year(config, rrsp=1.0)
    assert year.contributions['non_reg'] == 0
    assert_bought_back(year, year.rrsp_tax_savings)


def test_resp_money_for_studies_that_is_invested_denies_a_loss():
    year = first_year(flat(studying_child(tfsa_room=0.0)))
    assert_bought_back(year, year.resp_eap_paid + year.resp_pse_paid)


def test_a_closed_resp_that_is_invested_denies_a_loss():
    year = first_year(flat(collapsed_resp()))
    assert_bought_back(year, year.non_reg_balance)


@MODES
@pytest.mark.parametrize('cash', [0.0, 250_000.0])
def test_a_minimum_tax_credit_that_is_invested_denies_a_loss_of_the_year(mode, cash):
    """A bill sells investments at a fifth below cost. The credit comes back after the loss was held.
    With half of the account in cash, half as much is bought back, out of half as much sold."""
    sold = dict(investments=(500_000.0, 625_000.0), bills=[300_000.0])
    if cash:
        sold['account_non_reg_cash'] = {'rate': 0.0, 'balance': cash}
    without, year = run(mode, **sold)[0], run(mode, **sold, credit=AMTCredit(year=2025, amount=8_000.0))[0]
    recovered = year.amt_credit_recovered
    assert recovered > 1_000
    assert year.superficial_loss_denied - without.superficial_loss_denied == pytest.approx(recovered / 4, abs=0.01)


# ---- cash isn't a security ----

@MODES
def test_an_account_that_is_all_cash_never_buys_back(mode):
    row = run_couple(mode, sale=[0], cost=400_000.0, account_non_reg_cash={'rate': 0.03, 'balance': 400_000.0}, held=[HELD])[0]
    assert (row.superficial_loss_denied, row.superficial_loss_released) == (0, 40_000)


@MODES
def test_only_the_invested_part_of_a_purchase_and_of_a_sale_counts(mode):
    """Half of the account is cash, so 12,000 of savings buys 6,000 of investments. The bill of the
    first year sells the account at half its cost, and the savings of the second year buy back."""
    cash = {'rate': 0.0, 'balance': 200_000.0}
    row = run_couple(mode, sale=[0], account_non_reg_cash=cash, held=[HELD])[0]
    assert row.superficial_loss_denied == pytest.approx(6_000 / 5)
    all_invested = run_couple(mode, sale=[100_000], years=2)[1]
    half_cash = run_couple(mode, sale=[100_000], years=2, account_non_reg_cash=cash)[1]
    # Half as much bought, out of half as much sold: the same part of the loss.
    assert half_cash.superficial_loss_denied == pytest.approx(all_invested.superficial_loss_denied)
    assert all_invested.superficial_loss_denied > 1_000


@MODES
def test_cash_does_not_soften_the_price_of_the_investments(mode):
    """The investments double and the other half of the account stays cash. What sold for 200,000
    last year would sell for 400,000 now. Half of the RRIF minimum buys investments."""
    members = [adult('primary', pension=40_000, birth_year=1950, rrsp_balance=1_000_000.0), adult('spouse', 60_000)]
    year = run(mode, members=members, held=[HELD], investments=(400_000.0, 400_000.0), investment_return=1.0,
               account_non_reg_cash={'rate': 0.0, 'balance': 200_000.0})[0]
    bought = year.forced_withdrawal_reinvested / 2
    assert bought > 1_000
    assert year.superficial_loss_denied == pytest.approx(40_000 * bought / 400_000, abs=0.01)


def test_the_borrowed_portfolio_holds_no_cash():
    ws = YearWorkingState(year=0)
    ws.non_reg_cash_share = 0.25
    record_sale_loss(ws, 'primary', 10_000.0, 40_000.0, 'non_reg')
    record_sale_loss(ws, 'primary', 10_000.0, 40_000.0, 'borrowed')
    assert [loss['sold'] for loss in ws.sale_losses] == [30_000, 40_000]
    assert [loss['amount'] for loss in ws.sale_losses] == [10_000, 10_000]
