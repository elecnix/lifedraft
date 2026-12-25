"""A property sold during the projection is taxed like every other sale of the year (#787)."""
import pytest

from countries.canada.adapter import CanadaAdapter
from countries.canada.retirement_transition import price_sm_unwind
from countries.canada.withdrawal_tax import BracketTax, Income
from rule_registry import RULES
from rules_disposition import _taxes_on_a_property
from rules_drawdown import income_so_far
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_691_emergency_sale_tax import (
    BRACKETS, MODES, OAS, OAS_THRESHOLD, first_year, retired, tax, working,
)


def rental(price, cost, *, building=150_000, undepreciated=110_000):
    """The first adult's rental, sold in 2026. It earns no rent, so no depreciation is claimed that year."""
    owners = {'primary': 1.0}
    return {'id': 'rental', 'value_share': price, 'acb_share': cost, 'secured_share': 0.0, 'net_equity': price,
            'rental': {'gross_rent_annual': 0, 'expenses_annual': 0, 'mortgage_interest_annual': 0, 'owner_roles': owners,
                       'cca': {'class': 1, 'rate': .04, 'capital_cost': building, 'opening_ucc': undepreciated}},
            'sale': {'year': 2026, 'selling_costs': 0.0, 'owner_roles': owners,
                     'designated_principal_residence_years': []}}


@MODES
@pytest.mark.parametrize('price, cost, gain, depreciation', [
    (300_000, 200_000, 50_000, 40_000),
    (90_000, 90_000, 0, -20_000),
])
def test_depreciation_taken_back_is_ordinary_income(monkeypatch, mode, price, cost, gain, depreciation):
    """An emergency sale of everything asks for the tax last, so it sees all the income of the year."""
    asked = []
    real = BracketTax.__call__

    def listen(self, incomes):
        asked.append(incomes)
        return real(self, incomes)
    monkeypatch.setattr(BracketTax, '__call__', listen)
    first_year(mode, [retired('primary', 10_000, rrsp_balance=50_000)], properties=[rental(price, cost)], expense=900_000)
    income = asked[-1]['primary']
    assert income.rrsp == pytest.approx(50_000)
    assert (income.taxable_gains, income.other) == pytest.approx((gain, depreciation))


# --- the tax of one sale, by hand ---

OAS_LOST = 0.15


def tax_and_oas(start, added, oas=OAS):
    """What ``added`` costs on top of ``start``, by hand: the tax, and the OAS taken back."""
    def taken_back(income):
        return min(oas, OAS_LOST * max(0.0, income + oas - OAS_THRESHOLD))
    return tax(start, added), taken_back(start + added) - taken_back(start)


def plain_rental(price, cost):
    """A rental on which no depreciation was ever claimed."""
    home = rental(price, cost)
    del home['rental']
    return home


@MODES
@pytest.mark.parametrize('home, income_tax, oas_back', [
    (plain_rental(300_000, 200_000), 19_720.63, 6_537.75),
    (rental(300_000, 200_000), 38_665.35, 8_908.00)])
def test_a_rental_is_taxed_on_top_of_its_owners_pension(mode, home, income_tax, oas_back):
    """80,000 of pension and QPP, a taxable gain of 50,000, and 40,000 of depreciation or none."""
    year = first_year(mode, [retired('primary', 74_000)], properties=[home], spending=80_000 + OAS)
    assert year.sale_disposition_tax == pytest.approx(income_tax, abs=0.01)
    assert OAS - year.oas_income == pytest.approx(oas_back, abs=0.01)
    # Both leave the savings once: the pension still pays for the same spending.
    assert not year.forced_liquidation_events
    assert year.total_assets == pytest.approx(300_000 - income_tax - oas_back, abs=0.02)


@MODES
def test_a_workers_rental_is_taxed_on_top_of_the_pay(mode):
    year = first_year(mode, [working('primary', 80_000)], properties=[rental(300_000, 200_000)])
    assert year.sale_disposition_tax == pytest.approx(tax(80_000, 90_000), abs=0.01)


@MODES
def test_two_rentals_sold_in_a_year_cost_the_same_as_one(mode):
    """The second gain is taxed above the first (#815)."""
    two = first_year(mode, [retired('primary', 74_000)], spending=80_000 + OAS,
                     properties=[plain_rental(300_000, 200_000), {**plain_rental(300_000, 200_000), 'id': 'second'}])
    income_tax, oas_back = tax_and_oas(80_000, 100_000)
    assert two.sale_disposition_tax == pytest.approx(income_tax, abs=0.01)
    assert OAS - two.oas_income == pytest.approx(oas_back, abs=0.01)


@MODES
def test_a_loss_on_the_building_lowers_the_tax_and_not_more(mode):
    """20,000 of depreciation still to claim. The year took no OAS back, so none comes back."""
    year = first_year(mode, [retired('primary', 94_000)], properties=[rental(90_000, 90_000)])
    assert year.sale_disposition_tax == pytest.approx(-tax(80_000, 20_000), abs=0.01)
    assert year.oas_income == pytest.approx(OAS)


@MODES
def test_a_loss_gives_back_the_oas_that_a_withdrawal_took(mode):
    member = [retired('primary', 94_000, rrsp_balance=100_000)]
    need = 100_000 + OAS + 5_000
    held = first_year(mode, member, spending=need)
    sold = first_year(mode, member, spending=need, properties=[rental(90_000, 90_000)])
    assert held.primary_rrsp == pytest.approx(sold.primary_rrsp)
    start = 100_000 + (100_000 - held.primary_rrsp)
    income_tax, oas_back = tax_and_oas(start - 20_000, 20_000)
    assert sold.sale_disposition_tax == pytest.approx(-income_tax, abs=0.01)
    assert sold.oas_income - held.oas_income == pytest.approx(oas_back, abs=0.01)


@MODES
def test_a_retired_owners_rent_comes_first(mode):
    """The rent is already taxed when the year starts, so the sale only starts higher."""
    member = [retired('primary', 74_000)]
    letting = {**rental(300_000, 200_000), 'id': 'kept', 'sale': None}
    letting['rental'] = {**letting['rental'], 'gross_rent_annual': 20_000, 'cca': None}
    kept = first_year(mode, member, properties=[letting])
    sold = first_year(mode, member, properties=[letting, plain_rental(300_000, 200_000)])
    income_tax, oas_back = tax_and_oas(100_000, 50_000)
    assert sold.sale_disposition_tax == pytest.approx(income_tax, abs=0.01)
    assert kept.oas_income - sold.oas_income == pytest.approx(oas_back, abs=0.01)


@pytest.fixture
def seen(monkeypatch):
    """The year's own record once the last sale is made, and the tax of the planned withdrawal:
    what it sold, less what it left."""
    kept = {}
    withdraw, check = RULES['retirement_drawdown'], RULES['solvency']

    def planned(ws, ctx):
        before = ws.drawdown_total  # the forced minimum
        fired = withdraw(ws, ctx)
        kept['planned'] = ws.drawdown_total - before
        kept['planned_tax'] = kept['planned'] - ws.drawdown_net_delivered
        return fired

    def last(ws, ctx):
        fired = check(ws, ctx)
        kept['ws'], kept['ctx'] = ws, ctx
        return fired
    monkeypatch.setitem(RULES, 'retirement_drawdown', planned)
    monkeypatch.setitem(RULES, 'solvency', last)
    return kept


# --- a home sold before the planned withdrawal ---


def home_sale(value, cost):
    return {'year': 2026, 'selling_costs': 0.0, 'owner_roles': {'primary': 1.0}, 'value_share': value, 'acb_share': cost,
            'designated_principal_residence_years': []}


@MODES
def test_a_planned_withdrawal_starts_above_the_gain_of_a_home_sold(mode):
    member = [retired('primary', 74_000, rrsp_balance=100_000)]
    year = first_year(mode, member, spending=80_000 + OAS + 10_000, order=['rrsp'], house_value=300_000,
                      principal_sale=home_sale(300_000, 200_000))
    home_tax, home_oas = tax_and_oas(80_000, 50_000)
    assert year.principal_sale_disposition_tax == pytest.approx(home_tax, abs=0.01)
    taken = 100_000 - year.primary_rrsp
    income_tax, oas_back = tax_and_oas(130_000, taken)
    assert taken - income_tax - oas_back == pytest.approx(10_000, abs=0.01)
    assert OAS - year.oas_income == pytest.approx(home_oas + oas_back, abs=0.01)
    assert not year.forced_liquidation_events


def with_a_minimum(mode, pension, need, home_cost=None, **accounts):
    """76 years old, with a minimum of 23,920 to take from 400,000, and ``need`` to withdraw in all."""
    member = [retired('primary', pension, rrsp_balance=400_000, birth_year=1950, **accounts)]
    sale = {} if home_cost is None else {'principal_sale': home_sale(300_000, home_cost)}
    return first_year(mode, member, spending=pension + 6_000 + OAS + need, house_value=300_000, **sale)


@MODES
@pytest.mark.parametrize('pension, home_cost, oas_back', [
    (30_000, None, 0), (30_000, 300_000, 0), (30_000, 200_000, 3_525.75),
    (74_000, None, 2_625.75), (74_000, 200_000, 2_370.25), (74_000, 100_000, 0)])
def test_the_cost_of_the_minimum_after_a_home_sale_is_planned_for(seen, mode, pension, home_cost, oas_back):
    """The gain raises the tax on the minimum, and the minimum takes OAS back. The planned withdrawal covers
    both (#508), so no emergency sale follows."""
    year = with_a_minimum(mode, pension, 60_000, home_cost, tfsa_balance=500_000)
    gain = 0 if home_cost is None else (300_000 - home_cost) / 2
    minimum_tax = tax(pension + 6_000 + gain, 23_920)
    assert year.forced_withdrawal_tax == pytest.approx(minimum_tax, abs=0.01)
    assert seen['planned'] == pytest.approx(60_000 - (23_920 - minimum_tax - oas_back), abs=0.01)
    assert year.solvency_shortfall == pytest.approx(0, abs=0.01)
    assert year.drawdown_shortfall == 0


@MODES
def test_a_minimum_larger_than_the_need_plans_no_withdrawal(mode):
    year = with_a_minimum(mode, 30_000, 5_000, 200_000, tfsa_balance=500_000)
    assert year.total_tfsa == pytest.approx(500_000)
    assert year.primary_rrsp == pytest.approx(400_000 - 23_920)


@MODES
def test_a_taxable_withdrawal_after_a_home_sale_delivers_no_more_than_the_need(seen, mode):
    """The minimum and the withdrawal each pay for the OAS that they take back, once."""
    year = with_a_minimum(mode, 30_000, 45_000, 200_000)
    ws = seen['ws']
    assert ws.rrif_after_tax_to_spending + seen['planned'] - seen['planned_tax'] <= 45_000 + (OAS - year.oas_income) + 0.01


# --- the year's total doesn't depend on the order of the sales ---


@MODES
@pytest.mark.parametrize('first, start', [
    (retired('primary', 30_000, rrsp_balance=400_000, birth_year=1950), 36_000),
    (working('primary', 90_000, rrsp_balance=400_000), 90_000)])
def test_every_sale_of_the_year_adds_up_to_one_return(seen, mode, first, start):
    """A rental sold, a planned withdrawal, a forced minimum and an emergency sale. Together they
    cost the tax on all the income, less the tax on the income without them."""
    second = retired('spouse', 60_000, rrsp_balance=300_000, birth_year=1950)
    year = first_year(mode, [first, second], properties=[rental(300_000, 200_000)], spending=190_000, expense=330_000,
                      order=['rrsp'])
    ws = seen['ws']
    emergency = sum(event['gross_drawn'] for event in year.forced_liquidation_events)
    assert emergency > 0 and seen['planned'] > 0 and ws.forced_withdrawal_tax > 0
    booked = (year.sale_disposition_tax + seen['planned_tax'] + ws.forced_withdrawal_tax + year.forced_liquidation_tax)
    starts = {'primary': start, 'spouse': 66_000}
    added = {role: income_so_far(ws, seen['ctx'], role).besides_oas - starts[role] for role in starts}
    # Counted from the accounts, not from the engine's record of the income.
    drawn = 700_000 - year.primary_rrsp - year.spouse_rrsp
    assert sum(added.values()) == pytest.approx(90_000 + drawn, abs=0.02)
    by_hand = {role: tax_and_oas(starts[role], added[role], OAS if role == 'spouse' or start == 36_000 else 0.0)
               for role in starts}
    assert booked == pytest.approx(sum(t for t, _ in by_hand.values()), abs=0.05)
    oas = OAS * (2 if start == 36_000 else 1)
    assert oas - year.oas_income == pytest.approx(sum(o for _, o in by_hand.values()), abs=0.05)


# --- investments sold for a line's interest, for a loan, and with the loan that bought them ---


@MODES
@pytest.mark.parametrize('members, start, oas', [
    ([retired('primary', 74_000), retired('spouse', 74_000)], 80_000, OAS),
    ([working('primary', 60_000), working('spouse', 60_000)], 60_000, 0.0)])
def test_investments_sold_for_a_lines_interest(mode, members, start, oas):
    """30,000 of interest to pay in cash. The gain is the first adult's alone."""
    year = first_year(mode, members, pot=(400_000, 80_000), house_value=1_000_000, heloc_opening_balance=600_000,
                      heloc_opening_investment_portion=0.0, heloc_rate=0.05, capitalize_interest=False)
    sold = year.heloc_servicing_realized_gain / 0.8
    income_tax, oas_back = tax_and_oas(start, year.heloc_servicing_realized_gain / 2, oas)
    assert year.heloc_servicing_tax == pytest.approx(income_tax, abs=0.01)
    assert sold - income_tax - oas_back == pytest.approx(30_000, abs=0.01)
    assert len(members) * oas - year.oas_income == pytest.approx(oas_back, abs=0.01)


@MODES
@pytest.mark.parametrize('member, oas', [(retired('primary', 74_000), OAS), (working('primary', 80_000), 0.0)])
def test_investments_sold_to_repay_a_loan(mode, member, oas):
    loan = {'id': 'loan', 'kind': 'personal_loan', 'balance': 100_000, 'rate': 0.0, 'payment_monthly': 0.0,
            'amortization_years': 10}
    repay = {'id': 'repay', 'target': 'loan', 'target_kind': 'consumer_loan', 'amount': 100_000, 'on': '2026-06-01',
             'source': 'non_reg', 'penalty': None}
    year = first_year(mode, [member], pot=(400_000, 80_000), consumer_loans=[loan], loan_prepayments=[repay])
    sold = 400_000 - year.non_reg_balance
    income_tax, oas_back = tax_and_oas(80_000, sold * 0.8 / 2, oas)
    assert year.loan_prepayment_tax == pytest.approx(income_tax, abs=0.01)
    assert sold - income_tax - oas_back == pytest.approx(100_000, abs=0.01)
    assert year.consumer_loan_balance == 0
    assert oas - year.oas_income == pytest.approx(oas_back, abs=0.01)
    assert not year.forced_liquidation_events


def with_borrowed_portfolio(mode, members, spending, loan=0.0):
    """1,000,000 of investments that cost 200,000, bought with the home's line of credit."""
    config = SimulationConfig(
        projection_years=1, start_year=2026, investment_return=0.0, non_reg_yield_rate=0.0, inflation=0.0,
        salary_growth=0.0, house_value=1_000_000, mortgage_balance=0, mortgage_rate=0.05, amortization_years=25,
        margin_available=0, children=[], time_step=mode, savings_rate=0.0, family_members=members, heloc_rate=0.0,
        retirement_data={'spending_target': spending, 'oas_annual_max': OAS, 'oas_clawback_threshold': OAS_THRESHOLD,
                         'liquidate_to_target': True})
    household = FamilySimulation(config, adapter=CanadaAdapter(config), use_readvanceable=True, deduct_later=False)
    household._state.jurisdiction_state['canada'].update(
        sm_investment_balance=1_000_000.0, sm_investment_cost_basis=200_000.0, readvance_heloc_balance=loan)
    return household.run()[0]


@MODES
@pytest.mark.parametrize('second_pension', [74_000, 4_000])
@pytest.mark.parametrize('loan', [0.0, 300_000.0])
def test_the_borrowed_portfolio_is_the_first_adults(mode, second_pension, loan):
    """They deduct the loan's interest, so the gain is theirs, whatever the second adult receives."""
    spending = 86_000 + second_pension + 2 * OAS + 50_000
    year = with_borrowed_portfolio(mode, [retired('primary', 74_000), retired('spouse', second_pension)], spending, loan)
    income_tax, oas_back = tax_and_oas(80_000, year.sm_unwind_proceeds * 0.8 / 2)
    assert year.sm_unwind_tax == pytest.approx(income_tax, abs=0.01)
    assert 2 * OAS - year.oas_income == pytest.approx(oas_back, abs=0.01)
    assert year.sm_unwind_net_delivered == pytest.approx(50_000, abs=0.01)
    assert year.sm_unwind_heloc_repaid == pytest.approx(loan * year.sm_unwind_proceeds / 1_000_000, abs=0.01)
    assert year.sm_unwind_proceeds == pytest.approx(
        50_000 + income_tax + oas_back + year.sm_unwind_heloc_repaid, abs=0.02)


@MODES
def test_the_worker_pays_when_only_the_second_adult_is_retired(mode):
    """The first adult still works for 100,000, and is the one who deducts the loan's interest."""
    year = with_borrowed_portfolio(mode, [working('primary', 100_000), retired('spouse', 10_000)], 250_000)
    assert year.sm_unwind_proceeds > 0
    assert year.sm_unwind_tax == pytest.approx(tax(100_000, year.sm_unwind_proceeds * 0.8 / 2), abs=0.01)
    assert year.oas_income == pytest.approx(OAS)


# --- the interest that the seller deducts ---


@MODES
@pytest.mark.parametrize('member, start', [
    (working('primary', 80_000), 80_000), (retired('primary', 74_000), 80_000), (retired('primary', 4_000), 10_000)])
def test_the_deducted_interest_comes_off_the_sellers_income_once(seen, mode, member, start):
    """600,000 borrowed at 5% to invest. The home is sold before the planned withdrawal, and the rental after it."""
    borrowed = dict(house_value=2_000_000, heloc_opening_balance=600_000, heloc_opening_investment_portion=1.0,
                    heloc_rate=0.05, non_reg_yield_rate=0.02)
    rental_sold = first_year(mode, [member], properties=[plain_rental(300_000, 200_000)], **borrowed)
    interest = seen['ws'].sm_interest_deduction
    assert interest == pytest.approx(30_000, abs=1)
    left_after_it = max(0.0, start - interest)
    assert rental_sold.sale_disposition_tax == pytest.approx(tax(left_after_it, 50_000), abs=0.01)
    home_sold = first_year(mode, [member], principal_sale=home_sale(700_000, 600_000), **borrowed)
    assert home_sold.principal_sale_disposition_tax == pytest.approx(tax(left_after_it, 50_000), abs=0.01)


@MODES
def test_rent_takes_the_interest_that_the_pension_could_not(mode):
    """16,000 of pension and QPP, 20,000 of rent and 30,000 of interest: the sale starts from 6,000."""
    letting = {**rental(300_000, 200_000), 'id': 'kept', 'sale': None}
    letting['rental'] = {**letting['rental'], 'gross_rent_annual': 20_000, 'cca': None}
    year = first_year(mode, [retired('primary', 10_000)], properties=[letting, plain_rental(300_000, 200_000)],
                      house_value=2_000_000, heloc_opening_balance=600_000, heloc_opening_investment_portion=1.0,
                      heloc_rate=0.05, non_reg_yield_rate=0.02)
    assert year.sale_disposition_tax == pytest.approx(tax(6_000, 50_000), abs=0.5)


# --- the limits of a sale ---


@pytest.mark.parametrize('worth, need', [(1_000_000, 5), (1_000_000, 20), (5_000_000, 90), (5_000_000, 500)])
def test_a_portfolio_that_its_loan_and_tax_use_up_is_all_sold(worth, need):
    """The loan is 80% of it and the gain is taxed above 300,000 of income, so more sold never leaves more."""
    sale = price_sm_unwind(need, worth, 0.2 * worth, 0.8 * worth, BracketTax(2026, BRACKETS),
                           {'primary': Income(other=300_000)})
    assert sale.gross_sold == worth
    assert sale.net_delivered == 0
    assert sale.heloc_repaid == pytest.approx(worth - tax(300_000, 0.4 * worth), abs=0.01)


def test_a_loan_repayment_that_falls_short_by_cents_is_refused():
    """50,000 of savings with no gain, for 50,000.80."""
    loan = {'id': 'loan', 'kind': 'personal_loan', 'balance': 60_000, 'rate': 0.0, 'payment_monthly': 0.0,
            'amortization_years': 10}
    repay = {'id': 'repay', 'target': 'loan', 'target_kind': 'consumer_loan', 'amount': 50_000.80, 'on': '2026-06-01',
             'source': 'non_reg', 'penalty': None}
    with pytest.raises(ValueError, match='refused, not clamped'):
        first_year('yearly', [working('primary', 80_000)], pot=(50_000, 50_000), consumer_loans=[loan],
                   loan_prepayments=[repay])


def test_a_gain_of_someone_the_couple_tax_does_not_know_is_an_error():
    with pytest.raises(KeyError, match='child_a'):
        _taxes_on_a_property(BracketTax(2026, BRACKETS), {'primary': Income()}, {'child_a': 1_000.0}, {}, {})
