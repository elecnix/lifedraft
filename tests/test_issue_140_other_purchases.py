"""Issue #140: every purchase of the year can deny a loss, and cash is never one.

A RRIF minimum that isn't spent, a tax refund and RESP money all buy investments after the
year's contributions. Cash in the account is neither sold at a loss nor bought back. Every
amount is invented."""
import re
from dataclasses import replace

import pytest

from countries.canada.adapter import CanadaAdapter
from countries.canada.amt import AMTCredit
from rule_registry import YearWorkingState
from rules_retirement_income import record_sale_loss
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy
from superficial_loss import classify_window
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


@MODES
@pytest.mark.parametrize('rate, denied', [(0.0, 0.0), (0.02, 84.01)])
def test_a_distribution_that_is_reinvested_denies_a_loss(mode, rate, denied):
    """400,000 pays 2%, so 8,000 a year. Tax takes 36.12%, and the other 5,110.40 buys more of the
    same investments. The first 30 days of the year buy 420.03 of it. Last year's 200,000 sold
    lost 40,000, a fifth of each dollar: 84.01. What was paid before the projection isn't known."""
    row = run_couple(mode, sale=[0], savings_rate=0.0, annual_return=rate, interest=rate, held=[HELD])[0]
    assert row.superficial_loss_denied == pytest.approx(denied, abs=0.01)
    assert row.superficial_loss_released == pytest.approx(40_000 - denied, abs=0.01)


@MODES
def test_the_interest_of_the_cash_buys_no_investments(mode):
    """Half of the account is cash that pays 3%. The other half pays 2%: 2,555.20 after tax."""
    row = run_couple(mode, sale=[0], savings_rate=0.0, annual_return=0.02, interest=0.02, held=[HELD],
                     account_non_reg_cash={'rate': 0.03, 'balance': 200_000.0})[0]
    assert row.superficial_loss_denied == pytest.approx(2_555.20 * 30 / 365 / 5, abs=0.01)


@MODES
@pytest.mark.parametrize('bill, sold', [(4_000.0, 4_001.0), (8_000.0, 8_001.0)])
def test_a_sale_each_year_meets_the_distributions_of_thirty_days_before_and_after(mode, bill, sold):
    """400,000 of investments cost 800,000 and pay 2%. Tax takes 25.69%. The bill and 1 of living
    costs are paid from them at the end of the year. The last 30 days of a year deny a part of
    its own loss, and the first 30 days of the next year deny a part of what is still held."""
    years = run(mode, members=[adult('primary'), adult('spouse')], bills=[bill] * 2, years=2, investment_return=0.02,
                portfolio_data={'accounts': {'non_reg': {
                    'balance': 400_000.0, 'cost_basis': 800_000.0, 'yield': {'interest': 0.02}}}})
    paid = 400_000 * 0.02 * (1 - 0.2569)
    value, cost = 400_000 + paid, 800_000 + paid
    lost = cost / value - 1  # by each dollar sold
    denied = paid * 30 / 365 * lost
    assert years[0].superficial_loss_denied == pytest.approx(denied, abs=0.05)
    assert years[0].superficial_loss_pended == pytest.approx(sold * lost - denied, abs=0.05)

    value, cost = value - sold, cost - sold * (1 + lost) + denied
    paid = value * 0.02 * (1 - 0.2569)
    value, cost = value + paid, cost + paid
    lost_now = cost / value - 1
    after, before = paid * 30 / 365 * lost, paid * 30 / 365 * lost_now
    assert years[1].superficial_loss_denied == pytest.approx(after + before, abs=0.05)
    assert years[1].superficial_loss_released == pytest.approx(sold * lost - denied - after, abs=0.05)
    # The last year: what is still held stays held.
    assert years[1].superficial_loss_pended == pytest.approx(sold * lost_now - before, abs=0.05)


def window(*, bought, evenly, still_held=1e9, held=True, now=True):
    loss = {'owner': 'primary', 'amount': 5_000.0, 'sold': 10_000.0, 'account': 'non_reg'}
    return classify_window([loss] if now else [], [{'year': 2025, **loss}] if held else [], {'non_reg': bought},
                           {'non_reg': evenly}, {'non_reg': still_held}, False, 2026)


@pytest.mark.parametrize('case, denied, released, kept', [
    # 1,000 before the year's sale and 1,000 after last year's. Half of each dollar was lost.
    (dict(bought=0.0, evenly=1_000.0), 1_000, 4_500, 4_500),
    # Last year's loss meets 1,000 and 9,000 of the 12,000. This year's meets 1,000 and the last 3,000.
    (dict(bought=12_000.0, evenly=1_000.0), 7_000, 0, 3_000),
    # The account holds 11,000: 10,000 for last year's loss, and 1,000 for this year's.
    (dict(bought=12_000.0, evenly=1_000.0, still_held=11_000.0), 5_500, 0, 4_500),
    (dict(bought=0.0, evenly=1_000.0, still_held=1_500.0), 750, 4_500, 4_750),
    # Only one of the two sales.
    (dict(bought=0.0, evenly=1_000.0, held=False), 500, 0, 4_500),
    (dict(bought=0.0, evenly=1_000.0, now=False), 500, 4_500, 0),
])
def test_no_dollar_denies_two_losses(case, denied, released, kept):
    result = window(**case)
    assert sum(result.denied.values()) == pytest.approx(denied) == sum(result.cost_added.values())
    assert sum(result.released.values()) == pytest.approx(released)
    assert sum(loss['amount'] for loss in result.held) == pytest.approx(kept)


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
@pytest.mark.parametrize('growth', [0.0, 1.0])
def test_the_rrsp_refund_that_is_invested_denies_a_loss(mode, growth):
    """The refund buys at the price of the end of the year. When the investments double, what sold
    for 200,000 last year would sell for 400,000 now, so half as much is denied."""
    config = SimulationConfig(
        projection_years=1, start_year=2026, investment_return=growth, inflation=0.0, salary_growth=0.0,
        non_reg_yield_rate=0.0, province='quebec', house_value=0, mortgage_balance=0, margin_available=0,
        savings_rate=0.10, children=[], time_step=mode, living_costs=1.0,
        family_members=[{**adult(role, 100_000), 'rrsp_room_accumulated': 50_000} for role in ('primary', 'spouse')],
        portfolio_data={'accounts': {'non_reg': {'balance': 100_000.0, 'cost_basis': 100_000.0}}})
    year = first_year(config, rrsp=1.0)
    assert year.contributions['non_reg'] == 0
    assert_bought_back(year, year.rrsp_tax_savings / (1 + growth))


def test_resp_money_for_studies_that_is_invested_denies_a_loss():
    year = first_year(flat(studying_child(tfsa_room=0.0)))
    assert_bought_back(year, year.resp_eap_paid + year.resp_pse_paid)


def test_resp_money_that_fills_the_tfsa_first_denies_only_for_the_rest():
    year = first_year(replace(flat(studying_child(tfsa_room=5_000.0)), portfolio_data={
        'accounts': {'non_reg': {'balance': 100_000.0, 'cost_basis': 100_000.0}}}))
    assert year.contributions['primary_tfsa'] == 5_000
    assert_bought_back(year, year.resp_eap_paid + year.resp_pse_paid - 5_000)


def test_two_closed_resps_both_count():
    children = [{'name': name, 'birth_year': 2008} for name in ('child_a', 'child_b')]
    year = first_year(flat(collapsed_resp(children=children)))
    alone = first_year(flat(collapsed_resp()))
    assert_bought_back(year, year.non_reg_balance)
    assert year.non_reg_balance == pytest.approx(alone.non_reg_balance)


@MODES
def test_what_is_bought_at_the_end_of_the_year_isnt_repriced(mode):
    """The investments double. The RRIF minimum buys after that, and the loss sold for half as much."""
    members = [adult('primary', pension=40_000, birth_year=1950, rrsp_balance=1_000_000.0), adult('spouse', 60_000)]
    year = run(mode, members=members, held=[HELD], investment_return=1.0)[0]
    assert year.superficial_loss_denied == pytest.approx(year.forced_withdrawal_reinvested / 10, abs=0.01)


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


def test_only_what_the_account_still_holds_counts_beside_cash():
    """A closed RESP brings 67,552 to an account of 100,000. A bill leaves less than that, half of it cash."""
    year = first_year(replace(
        flat(collapsed_resp()), living_costs=1.0, cash_flows=[{'year': 2026, 'amount': -220_000.0}],
        portfolio_data={'accounts': {'non_reg': {'balance': 100_000.0, 'cost_basis': 100_000.0}}},
        account_non_reg_cash={'rate': 0.0, 'balance': 50_000.0}))
    assert 1_000 < year.non_reg_balance < 67_000
    assert year.superficial_loss_denied == pytest.approx(year.non_reg_balance / 2 / 5, abs=0.01)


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


@MODES
def test_a_contribution_buys_at_the_price_of_the_start_of_the_year(mode):
    """The investments double, so 6,000 of the 12,000 of savings is worth 12,000 at the end."""
    row = run_couple(mode, sale=[0], annual_return=1.0, account_non_reg_cash={'rate': 0.0, 'balance': 200_000.0},
                     held=[HELD])[0]
    assert row.superficial_loss_denied == pytest.approx(40_000 * 12_000 / 400_000)
    cash_earns = run_couple(mode, sale=[0], annual_return=1.0, account_non_reg_cash={'rate': 0.10, 'balance': 200_000.0},
                            held=[HELD])[0]
    assert cash_earns.superficial_loss_denied == pytest.approx(row.superficial_loss_denied)


@MODES
@pytest.mark.parametrize('cash, fee, ends', [(100_000.0, 0.10, 'at zero'), (140_000.0, 0.10, 'at zero'), (200_000.0, 0.11, 'refused'),
                                             (320_000.0, 0.11, 'refused')])
def test_the_investments_beside_cash_cant_fall_below_zero(mode, cash, fee, ends):
    """The investments lose 90 %, and the rest goes in fees. The fee is declared for the whole account."""
    declared = dict(sale=[0], annual_return=-0.90, savings_rate=0.0, held=[HELD],
                    account_non_reg_cash={'rate': 0.0, 'balance': cash},
                    account_mer_drag={'non_reg': {'mer_rate': fee * (1 - cash / 400_000)}})
    if ends == 'refused':
        with pytest.raises(ValueError, match=re.escape(
                'In 2026, the invested part of the non-registered account returns -90.0%, pays a fee of 11.0% and '
                'pays out 0.0% after tax, so the price of its investments would fall below zero.')):
            run_couple(mode, **declared)
    else:
        assert run_couple(mode, **declared)[0].superficial_loss_released == 40_000


@MODES
def test_a_crash_beside_cash_finishes(mode):
    """Four fifths of the account is cash. The rest falls by 30%, and so does what it sold for last
    year, so a fifth of the 12,000 of savings denies 2,400 out of 200,000 of the loss."""
    row = run_couple(mode, sale=[0], annual_return=-0.30, held=[HELD],
                     account_non_reg_cash={'rate': 0.03, 'balance': 320_000.0})[0]
    assert row.superficial_loss_denied == pytest.approx(480)


def test_the_refusal_gives_the_return_that_was_declared_for_the_investments():
    """The other half of the account is cash, so the whole account returns only -45%."""
    with pytest.raises(ValueError, match=re.escape('the invested part of the non-registered account returns -90.0%, pays a fee of 11.0%')):
        run_couple('yearly', sale=[0], savings_rate=0.0, account_non_reg_cash={'rate': 0.0, 'balance': 200_000.0},
                   account_return_overrides={'non_reg': {'override_balance': 200_000.0, 'weighted_rate_sum': -180_000.0}},
                   account_mer_drag={'non_reg': {'mer_rate': 0.055}})


@MODES
@pytest.mark.parametrize('declared, price', [
    (dict(account_return_overrides={'non_reg': {'override_balance': 400_000.0, 'weighted_rate_sum': -120_000.0}}), 0.70),
    (dict(account_mer_drag={'non_reg': {'mer_rate': 0.10}}), 0.95),
    ({}, 1.05),
])
@pytest.mark.parametrize('opening', [0.0, 1.0])
def test_an_empty_account_keeps_the_return_and_the_fee_that_it_declares(mode, declared, price, opening):
    """The other investments gain 5%. What sold for 200,000 last year follows the price of this
    account, which declares a return of -30%, a fee of 10%, or neither."""
    members = [adult('primary', pension=40_000, birth_year=1950, rrsp_balance=1_000_000.0), adult('spouse', 60_000)]
    year = run(mode, members=members, held=[HELD], investments=(opening, opening), investment_return=0.05, **declared)[0]
    bought = year.forced_withdrawal_reinvested
    assert bought > 1_000
    assert year.superficial_loss_denied == pytest.approx(40_000 * bought / (200_000 * price), abs=0.01)


@MODES
def test_an_account_that_a_bill_emptied_buys_back_at_its_own_price(mode):
    """Half of the account is cash, and the rest declares a return of -30%. 100,000 falls to 85,000
    in the first year, and a bill sells all of it. What is bought the next year is compared with
    those 85,000 after another fall of 30%, though the other investments gain 5%."""
    members = [adult('primary', pension=40_000, birth_year=1950, rrsp_balance=1_500_000.0), adult('spouse', 60_000)]
    sale, after = run(
        mode, members=members, years=2, bills=[400_000.0], investments=(100_000.0, 200_000.0), investment_return=0.05,
        account_non_reg_cash={'rate': 0.0, 'balance': 50_000.0},
        account_return_overrides={'non_reg': {'override_balance': 50_000.0, 'weighted_rate_sum': -15_000.0}})
    bought = after.forced_withdrawal_reinvested
    assert sale.non_reg_balance == 0 and sale.superficial_loss_pended > 100_000 and bought > 1_000
    assert after.superficial_loss_denied == pytest.approx(sale.superficial_loss_pended * bought / (85_000 * 0.70), abs=0.01)


def test_the_refusal_gives_the_return_that_an_empty_account_declares():
    with pytest.raises(ValueError, match=re.escape('the non-registered account returns -95.0%, pays a fee of 10.0%')):
        run('yearly', investments=(0.0, 0.0), investment_return=0.05,
            account_return_overrides={'non_reg': {'override_balance': 1_000.0, 'weighted_rate_sum': -950.0}},
            account_mer_drag={'non_reg': {'mer_rate': 0.10}})


@MODES
@pytest.mark.parametrize('rate, kept', [(0.0, 1.0), (0.02, 1.012776)])
def test_an_account_below_zero_buys_nothing(mode, rate, kept):
    """The home sells for 420,000 less than it owes and costs, and the account of 400,000 pays it
    (#645). What it "distributes" below zero isn't a purchase, and the projection finishes. The
    rate is 2%, less the tax of 36.12%."""
    home = {'year': 2026, 'value_share': 100_000.0, 'acb_share': 100_000.0, 'selling_costs': 520_000.0,
            'owner_roles': {'primary': 1.0}, 'designated_principal_residence_years': []}
    years = run_couple(mode, sale=[0], savings_rate=0.0, cost=400_000.0, years=3, annual_return=rate, interest=rate,
                       principal_sale=home)
    first = 400_000 * kept - 420_000
    assert first < 0
    assert [year.non_reg_balance for year in years] == pytest.approx([first, first * kept, first * kept ** 2])
    assert sum(year.superficial_loss_denied + year.realized_capital_loss for year in years) == 0


@pytest.mark.parametrize('case', [dict(bought=-1.0, evenly=0.0), dict(bought=0.0, evenly=-1.0),
                                  dict(bought=0.0, evenly=0.0, still_held=-1.0)])
def test_a_negative_amount_is_refused(case):
    with pytest.raises(ValueError, match='a purchase must be 0 or more'):
        window(**case)
