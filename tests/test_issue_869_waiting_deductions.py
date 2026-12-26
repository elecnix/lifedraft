"""An RRSP contribution whose deduction still waits at retirement lowers the tax that the program charges, and no other (#869).

The engine doesn't tax pensions yet (#329). It used to pay a refund for a deduction claimed against
them, so a dollar of tax that nobody had paid came back. A deduction now lowers the tax of what is
taxed: rent and loan interest first, then every withdrawal and sale of the year. Every amount is
invented, and worked out here from the brackets.
"""
import random

import pytest

from countries.canada.withdrawal_tax import BracketTax, Income, added_tax
from deduction_schedule import _as_declared, best_deduction_schedule
from rule_registry import RULES
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from tax_calculator import tax_on_income
from test_issue_691_emergency_sale_tax import BRACKETS, MODES, OAS, OAS_THRESHOLD, first_year, retired, tax
from test_issue_787_property_sale_price import (  # noqa: F401 (seen is a fixture)
    home_sale, plain_rental, rental, seen, tax_and_oas, with_borrowed_portfolio,
)


def waits(amount, pension=74_000, role='primary', **more):
    """Retired with ``pension`` and 6,000 of QPP, and this much contributed and never deducted."""
    return retired(role, pension, rrsp_undeducted_contributions=amount, **more)


def let(rent):
    """A rental that is kept, and earns this much after its costs."""
    home = {**rental(300_000, 200_000), 'id': 'kept', 'sale': None}
    home['rental'] = {**home['rental'], 'gross_rent_annual': rent, 'cca': None}
    return home


def claimed(year):
    return sum(claim['amount'] for claim in year.deduction_claims)


# --- rent and a property sale in one year ---


@MODES
def test_rent_and_a_property_sale_share_one_deduction(mode):
    """40,000 of rent, a taxable gain of 50,000, and 60,000 waiting. The rent uses 40,000 and gives a refund.
    The sale has 20,000 left, so 30,000 of the gain is taxed, on top of 80,000 of pension and QPP."""
    year = first_year(mode, [waits(60_000)], properties=[let(40_000), plain_rental(300_000, 200_000)],
                      spending=80_000 + OAS)
    income_tax, oas_back = tax_and_oas(80_000, 30_000)
    assert year.sale_disposition_tax == pytest.approx(income_tax, abs=0.01)
    assert OAS - year.oas_income == pytest.approx(oas_back, abs=0.01)
    refund = tax(0, 40_000)
    assert year.total_assets == pytest.approx(2 * 300_000 - income_tax - oas_back + refund, abs=0.02)
    assert claimed(year) == pytest.approx(60_000)
    assert year.rrsp_deduction_carried_forward == 0


@MODES
def test_a_deduction_smaller_than_the_rent_leaves_nothing_for_the_sale(mode):
    """15,000 waiting against 40,000 of rent: the sale starts above the 25,000 left."""
    year = first_year(mode, [waits(15_000)], properties=[let(40_000), plain_rental(300_000, 200_000)],
                      spending=80_000 + OAS)
    income_tax, oas_back = tax_and_oas(105_000, 50_000)
    assert year.sale_disposition_tax == pytest.approx(income_tax, abs=0.01)
    assert year.rrsp_tax_savings == pytest.approx(tax(25_000, 15_000), abs=0.01)
    assert claimed(year) == pytest.approx(15_000)


def test_rent_never_uses_the_deduction_of_a_sale():
    """The rent has its own claim. Counted here too, it would use part of the deduction before the sale."""
    couple_tax = BracketTax(2026, BRACKETS, OAS_THRESHOLD, waiting={'primary': 20_000})
    before = {'primary': Income(employer_pension=80_000, rent=15_000)}
    after = {'primary': before['primary'].plus('taxable_gains', 50_000)}
    assert couple_tax.deducted('primary', before['primary']) == 0
    assert added_tax(couple_tax, before, after)['primary'].income_tax == pytest.approx(tax(95_000, 30_000))


@MODES
@pytest.mark.parametrize('waiting, used', [(5_000, 5_000), (50_000, 12_000)])
def test_loan_interest_received_uses_the_deduction(mode, waiting, used):
    """200,000 lent at 6% pays 12,000 of interest a year, and nothing is sold."""
    loan = {'id': 'loan', 'lender': 'primary', 'borrower': 'spouse', 'principal': 200_000, 'rate': 0.06,
            'use': 'personal', 'repayment': 'amortizing', 'interest': 'paid'}
    year = first_year(mode, [waits(waiting), retired('spouse', 0)], private_loans=[loan], spending=80_000 + OAS)
    assert year.rrsp_tax_savings == pytest.approx(tax(12_000 - used, used), abs=0.01)
    assert claimed(year) == pytest.approx(used)
    assert year.rrsp_deduction_carried_forward == pytest.approx(waiting - used)


# --- nothing taxed, nothing refunded ---


@MODES
@pytest.mark.parametrize('role', ['primary', 'spouse'])
def test_pensions_alone_give_no_refund(mode, role):
    other = 'spouse' if role == 'primary' else 'primary'
    year = first_year(mode, [waits(50_000, role=role), retired(other, 20_000)], spending=0)
    assert year.rrsp_tax_savings == 0
    assert year.total_assets == 0
    assert year.rrsp_deduction_carried_forward == pytest.approx(50_000)


# --- each kind of withdrawal and sale ---


@MODES
@pytest.mark.parametrize('waiting', [0, 10_000, 23_920, 60_000])
def test_a_forced_minimum_is_taxed_less(mode, waiting):
    """A minimum of 23,920 at 76, from 38,000 of pension and QPP up. It crosses 54,345 and 58,523."""
    year = first_year(mode, [waits(waiting, 32_000, rrsp_balance=400_000, birth_year=1950)])
    used = min(waiting, 23_920)
    assert year.forced_withdrawal_tax == pytest.approx(tax(38_000, 23_920 - used), abs=0.01)
    assert year.rrsp_tax_savings == pytest.approx(tax(38_000 + 23_920 - used, used), abs=0.01)
    assert year.rrsp_deduction_carried_forward == pytest.approx(waiting - used)
    assert year.total_assets == pytest.approx(400_000 - tax(38_000, 23_920 - used), abs=0.01)


@MODES
@pytest.mark.parametrize('waiting', [0, 5_000, 100_000])
def test_a_planned_withdrawal_sells_less(mode, waiting):
    """10,000 needed from an RRSP before 71. A deduction as large as the withdrawal leaves no tax."""
    year = first_year(mode, [waits(waiting, rrsp_balance=300_000)], spending=80_000 + OAS + 10_000, order=['rrsp'])
    sold = 300_000 - year.primary_rrsp
    used = min(waiting, sold)
    income_tax, oas_back = tax_and_oas(80_000, sold - used)
    assert sold - income_tax - oas_back == pytest.approx(10_000, abs=0.01)
    assert claimed(year) == pytest.approx(used, abs=0.01)


@MODES
@pytest.mark.parametrize('waiting', [0, 3_000, 5_000])
def test_an_emergency_sale_sells_less(mode, waiting):
    """10,000 needed from investments that cost nothing, so half of the sale is taxed."""
    year = first_year(mode, [waits(waiting)], pot=(100_000, 0), spending=80_000 + OAS, expense=10_000)
    sold = 100_000 - year.non_reg_balance
    income_tax, oas_back = tax_and_oas(80_000, sold / 2 - min(waiting, sold / 2))
    assert sold - income_tax - oas_back == pytest.approx(10_000, abs=0.01)
    if waiting == 5_000:
        assert sold == pytest.approx(10_000, abs=0.01)


@MODES
@pytest.mark.parametrize('waiting', [0, 20_000, 60_000, 200_000])
def test_a_year_with_every_kind_of_sale_is_one_return(seen, mode, waiting):  # noqa: F811
    """A rental sold, a planned withdrawal, a forced minimum and an emergency sale. The deduction is used once."""
    year = first_year(mode, [waits(waiting, 30_000, rrsp_balance=400_000, birth_year=1950)], spending=90_000,
                      properties=[rental(300_000, 200_000)], expense=250_000, order=['rrsp'])
    booked = (year.sale_disposition_tax + seen['planned_tax'] + year.forced_withdrawal_tax + year.forced_liquidation_tax)
    taxed = 90_000 + 400_000 - year.primary_rrsp
    used = min(waiting, taxed)
    income_tax, oas_back = tax_and_oas(36_000, taxed - used)
    assert booked == pytest.approx(income_tax, abs=0.05)
    assert OAS - year.oas_income == pytest.approx(oas_back, abs=0.05)
    assert claimed(year) == pytest.approx(used, abs=0.02)


# --- investments that cost a fifth of their value, so that two fifths of a sale are taxed ---


@MODES
def test_a_sale_before_the_rent_has_used_its_part(mode):
    """30,000 of investments pay a line's interest, before anything else, and use 12,000 of the 30,000 waiting.
    The 40,000 of rent then has 18,000 left, not 30,000."""
    year = first_year(mode, [waits(30_000)], pot=(400_000, 80_000), properties=[let(40_000)], house_value=1_000_000,
                      heloc_opening_balance=600_000, heloc_opening_investment_portion=0.0, heloc_rate=0.05,
                      capitalize_interest=False)
    assert year.heloc_servicing_realized_gain == pytest.approx(24_000, abs=0.01)
    assert year.heloc_servicing_tax == pytest.approx(0, abs=0.01)
    assert year.rrsp_tax_savings == pytest.approx(tax(22_000, 18_000) + tax(80_000, 12_000)
                                                  + tax_and_oas(80_000, 12_000)[1], abs=0.01)
    assert claimed(year) == pytest.approx(30_000)


@MODES
def test_investments_sold_to_repay_a_loan(mode):
    loan = {'id': 'loan', 'kind': 'personal_loan', 'balance': 100_000, 'rate': 0.0, 'payment_monthly': 0.0,
            'amortization_years': 10}
    repay = {'id': 'repay', 'target': 'loan', 'target_kind': 'consumer_loan', 'amount': 100_000, 'on': '2026-06-01',
             'source': 'non_reg', 'penalty': None}
    year = first_year(mode, [waits(40_000)], pot=(400_000, 80_000), consumer_loans=[loan], loan_prepayments=[repay])
    assert year.loan_prepayment_tax == pytest.approx(0, abs=0.01)
    assert year.non_reg_balance == pytest.approx(300_000, abs=0.01)
    assert claimed(year) == pytest.approx(40_000, abs=0.01)


@MODES
def test_a_borrowed_portfolio_sold_for_spending(mode):
    year = with_borrowed_portfolio(mode, [waits(20_000), retired('spouse', 4_000)], 90_000 + 2 * OAS + 50_000)
    assert year.sm_unwind_proceeds == pytest.approx(50_000, abs=0.01)
    assert year.sm_unwind_tax == pytest.approx(0, abs=0.01)
    assert claimed(year) == pytest.approx(20_000, abs=0.01)


# --- the interest of a borrowed portfolio comes off first ---


@MODES
@pytest.mark.parametrize('pension, rent, start, rent_left', [(74_000, 0, 50_000, 0), (10_000, 20_000, 0, 6_000)])
def test_deductible_interest_comes_off_before_the_deduction(mode, pension, rent, start, rent_left):
    """30,000 of interest to deduct. The first pension absorbs it. The second leaves 14,000 of it to the rent, which keeps 6,000
    for the deduction. What is left of 30,000 then lowers the tax on a minimum of 23,920."""
    member = waits(30_000, pension, rrsp_balance=400_000, birth_year=1950)
    year = first_year(mode, [member], properties=[let(rent)], house_value=2_000_000, heloc_opening_balance=600_000,
                      heloc_opening_investment_portion=1.0, heloc_rate=0.05, non_reg_yield_rate=0.02)
    taxed = 23_920 - min(23_920, 30_000 - rent_left)
    assert taxed == 0
    assert year.forced_withdrawal_tax == pytest.approx(0, abs=0.01)
    assert year.rrsp_tax_savings == pytest.approx(tax(0, rent_left) + tax(start, 23_920), abs=0.5)
    assert claimed(year) == pytest.approx(rent_left + 23_920, abs=1)


@MODES
def test_an_older_loss_comes_off_the_rent_first(monkeypatch, mode):
    """A federal loss of 5,000 from 2020 leaves 15,000 of 20,000 of rent to deduct from."""
    settle = RULES['sm_interest']

    def with_a_loss(ws, ctx):
        ws.opening_federal_non_capital_losses = [{'year': 2020, 'amount': 5_000.0}]  # as sm_interest leaves it
        return settle(ws, ctx)
    monkeypatch.setitem(RULES, 'sm_interest', with_a_loss)
    year = first_year(mode, [waits(50_000)], properties=[let(20_000)], spending=80_000 + OAS)
    assert year.federal_non_capital_loss_deducted == 5_000
    assert claimed(year) == pytest.approx(15_000)
    assert year.rrsp_tax_savings == pytest.approx(tax(0, 15_000), abs=0.01)


# --- two adults, each with their own return ---


@MODES
@pytest.mark.parametrize('seller', ['primary', 'spouse'])
@pytest.mark.parametrize('waiter', ['primary', 'spouse'])
def test_a_deduction_lowers_only_its_owners_tax(mode, seller, waiter):
    """Both are retired. One has 50,000 waiting, and one has a minimum of 23,920 to take."""
    members = [retired(role, 60_000, birth_year=1950, rrsp_balance=400_000 if role == seller else 0,
                       **({'rrsp_undeducted_contributions': 50_000} if role == waiter else {}))
               for role in ('primary', 'spouse')]
    year = first_year(mode, members)
    own = seller == waiter
    assert year.forced_withdrawal_tax == pytest.approx(0 if own else tax(66_000, 23_920), abs=0.01)
    # With OAS, the minimum goes 3,505 above the threshold, so 525.75 would go back too.
    assert year.rrsp_tax_savings == pytest.approx(sum(tax_and_oas(66_000, 23_920)) if own else 0, abs=0.01)
    assert year.rrsp_deduction_carried_forward == pytest.approx(50_000 - (23_920 if own else 0))


@MODES
def test_what_went_into_the_spousal_rrsp_is_the_contributors_deduction(mode):
    """The second adult takes the minimum out of the spousal RRSP, and it's theirs. The first has the deduction."""
    members = [waits(50_000, 60_000, birth_year=1950),
               retired('spouse', 60_000, birth_year=1950, spousal_rrsp_balance=400_000)]
    year = first_year(mode, members)
    assert year.forced_withdrawal_tax == pytest.approx(tax(66_000, 23_920), abs=0.01)
    assert year.rrsp_tax_savings == 0


# --- old age security ---


@MODES
def test_the_deduction_also_protects_old_age_security(mode):
    """80,000 of pension and QPP, and a minimum of 23,920. With OAS that's 17,505 above the threshold, so 2,625.75 goes back.
    A deduction of 10,000 leaves 7,505 above it, and 1,125.75 goes back."""
    def year(waiting):
        return first_year(mode, [waits(waiting, rrsp_balance=400_000, birth_year=1950)], spending=80_000 + OAS)
    assert OAS - year(0).oas_income == pytest.approx(2_625.75, abs=0.01)
    helped = year(10_000)
    assert OAS - helped.oas_income == pytest.approx(1_125.75, abs=0.01)
    assert helped.rrsp_tax_savings == pytest.approx(tax(93_920, 10_000) + 1_500, abs=0.01)


# --- a claim that the household fixed for a year of retirement (#495) ---


@MODES
def test_a_fixed_claim_is_used_up_in_its_year(mode):
    """40,000 fixed for this year against a minimum of 23,920. The household chose the amount, so the rest is lost."""
    member = waits(40_000, rrsp_balance=400_000, birth_year=1950, rrsp_undeducted_claims=[{'year': 2026, 'amount': 40_000}])
    year = first_year(mode, [member])
    assert year.forced_withdrawal_tax == pytest.approx(0, abs=0.01)
    assert claimed(year) == pytest.approx(40_000)
    assert year.rrsp_tax_savings == pytest.approx(sum(tax_and_oas(80_000, 23_920)), abs=0.01)


@MODES
def test_the_schedule_report_counts_no_claim_against_a_pension(mode):
    """10,000 of rent and a minimum of 23,920 are taxed, above 80,000 that isn't. The best schedule for 100,000 claims
    33,920. A claim of 40,000 that the household fixed is worth what 33,920 saves."""
    member = waits(40_000, rrsp_balance=400_000, birth_year=1950, rrsp_undeducted_claims=[{'year': 2026, 'amount': 40_000}])
    base = first_year(mode, [member], properties=[let(10_000)]).rrsp_deduction_base
    assert (base['primary'], base['not_taxed']['primary']) == pytest.approx((113_920, 80_000))
    path = [{'income': base['primary'], 'not_taxed': base['not_taxed']['primary'], 'brackets': base['brackets']}]
    best = best_deduction_schedule([{'amount': 100_000, 'available_from': 0}], path, 0.0, 0.0)
    assert (best['claimed'], best['tax_saved']) == pytest.approx((33_920, tax(80_000, 33_920)))
    assert _as_declared([], [40_000], path, 0.0, 0.0)['tax_saved'] == pytest.approx(tax(80_000, 33_920))


# --- the figure that compares waiting with claiming everything in the first claim year ---


@MODES
@pytest.mark.parametrize('waiting, rent', [(60_000, 40_000), (20_000, 0)])
def test_nobody_gains_by_waiting_in_a_single_year(mode, waiting, rent):
    """A rental sold with a taxable gain of 50,000, with and without rent from another. Everything is claimed in
    the first claim year, so waiting gained nothing."""
    kept = [let(rent)] if rent else []
    year = first_year(mode, [waits(waiting)], properties=[*kept, plain_rental(300_000, 200_000)],
                      spending=80_000 + OAS, deduct_later_bracket_target=100_000)
    assert claimed(year) == pytest.approx(waiting)
    assert year.deduction_advantage_vs_now == pytest.approx(0, abs=0.01)


@MODES
def test_what_a_later_year_saves_is_the_gain_from_waiting(mode):
    """10,000 needed from an RRSP in each of two years, and 100,000 waiting. The first year has only 10,000 to
    deduct from, so what the second year saves in tax is the whole gain."""
    first, second = FamilySimulation(SimulationConfig(
        projection_years=2, start_year=2026, investment_return=0.0, inflation=0.0, salary_growth=0.0,
        frozen_brackets=True, house_value=0, mortgage_balance=0, mortgage_rate=0.05, amortization_years=25,
        margin_available=0, children=[], time_step=mode, savings_rate=0.0, deduct_later_bracket_target=100_000,
        family_members=[waits(100_000, rrsp_balance=300_000)],
        retirement_data={'spending_target': 90_000, 'oas_annual_max': 0, 'drawdown_order': ['rrsp']})).run()
    assert (claimed(first), claimed(second)) == pytest.approx((10_000, 10_000), abs=0.01)
    assert first.deduction_advantage_vs_now == pytest.approx(0, abs=0.01)
    assert second.deduction_advantage_vs_now == pytest.approx(tax(80_000, 10_000), abs=0.01)


# --- a first bracket that is free of tax ---


@MODES
def test_a_free_first_bracket_stops_with_an_error(monkeypatch, mode):
    """An invented province taxes nothing below 16,000. No province in the tables does. 20,000 of rent claims 4,000,
    and 16,000 of rent stays. A sale priced above it would use 5,000 that the year's record, which leaves rent
    out, would keep for the next year."""
    free = [{'min': 0, 'max': 16_000, 'rate': 0.0}, {'min': 16_000, 'max': float('inf'), 'rate': 0.30}]
    monkeypatch.setattr('simulation._year_brackets_for', lambda *args, **kwargs: free)
    with pytest.raises(NotImplementedError, match='below 16,000.00'):
        year = first_year(mode, [waits(50_000, 0)], properties=[let(20_000), plain_rental(210_000, 200_000)],
                          spending=6_000 + OAS)
        used = 9_000 - year.sale_disposition_tax / 0.30
        assert claimed(year) == pytest.approx(used), f'{used:,.0f} used, {claimed(year):,.0f} recorded'


# --- invented households, each checked against a return worked out from its accounts ---

ROLES = ('primary', 'spouse')


def one_return(household, watched):
    """The tax and the OAS taken back in the year, from what left each account. Sales are priced in the engine's
    order. A property starts above the owner's rent, and the other sales don't (#691's limit). A planned withdrawal and
    an emergency sale also book what the pensions alone take back, which a year without one leaves out (#329)."""
    income_tax = oas_back = refund = 0.0
    for role in ROLES:
        interest = watched['interest'] if role == 'primary' else 0.0
        pension = household['pension'][role] + 6_000
        absorbed = min(interest, pension)
        start = pension - absorbed
        rent = max(0.0, household['rent'][role] - (interest - absorbed))
        waiting = household['waiting'][role]
        on_rent = min(waiting, rent)
        refund += tax_on_income(rent, BRACKETS) - tax_on_income(rent - on_rent, BRACKETS)
        rent, waiting = rent - on_rent, waiting - on_rent
        sold = booked = 0.0
        for taxed, above, whole in ((household['home_gain'][role], rent, False), (watched['rrif_minimum'][role], 0.0, False),
                             (watched['retirement_drawdown'][role], 0.0, 'retirement_drawdown' in watched['sold']),
                                    (household['rental_gain'][role], rent, False),
                             (watched['solvency'][role], 0.0, 'solvency' in watched['sold'])):
            def level(amount):
                return start + above + amount - min(waiting, amount)
            before, after = level(sold), level(sold + taxed)
            on_the_sale, back = tax_and_oas(before, after - before)
            if whole:
                back = max(0.0, tax_and_oas(0.0, after)[1] - booked)
            income_tax, booked, sold = income_tax + on_the_sale, booked + back, sold + taxed
        oas_back += booked
        watched['used'][role] = on_rent + min(waiting, sold)
    return income_tax, oas_back, refund


def random_household(rng):
    """A retired couple. Any of them can have rent, loan interest, a waiting deduction, a property sold, a RRIF or an RRSP."""
    def some(most):
        return rng.choice([0, rng.randrange(1_000, most, 500)])
    let_for = {role: some(60_000) for role in ROLES}
    lent = rng.choice([None, 'primary', 'spouse'])
    received = {role: 12_000 if role == lent else 0 for role in ROLES}
    return {
        'mode': rng.choice(['yearly', 'monthly']), 'pension': {role: rng.randrange(0, 120_000, 500) for role in ROLES},
        'waiting': {role: some(150_000) for role in ROLES}, 'let': let_for, 'lent': lent,
        'rent': {role: let_for[role] + received[role] for role in ROLES},
        'home_gain': {'primary': some(150_000), 'spouse': 0.0}, 'rental_gain': {role: some(150_000) for role in ROLES},
        'rrsp': {role: rng.randrange(200_000, 900_000, 1_000) for role in ROLES},
        'born': {role: rng.choice([1959, 1950]) for role in ROLES},
        'planned': some(80_000), 'expense': some(300_000), 'borrowed': rng.random() < 0.4}


def gaps(monkeypatch, household):
    """How far the engine is from ``one_return``, for each figure of the year."""
    watched = {'used': {}, 'sold': set()}

    def balances(ws):
        return {'primary': ws.new_rrsp_bal, 'spouse': ws.new_spouse_rrsp_bal}
    for name in ('rrif_minimum', 'retirement_drawdown', 'solvency'):
        def rule(ws, ctx, name=name, real=RULES[name]):
            held, drawn, given = balances(ws), ws.drawdown_total, ws.drawdown_net_delivered
            fired = real(ws, ctx)
            watched[name] = {role: held[role] - left for role, left in balances(ws).items()}
            if name == 'retirement_drawdown':
                if ws.drawdown_total > drawn:
                    watched['sold'].add(name)
                watched['planned_tax'] = ws.drawdown_total - drawn - (ws.drawdown_net_delivered - given)
            watched['interest'], watched['refund'] = ws.sm_interest_deduction, ws.rrsp_refund_on_rent
            return fired
        monkeypatch.setitem(RULES, name, rule)
    owned = []
    for role in ROLES:
        only = {'owner_roles': {role: 1.0}}
        if household['let'][role]:
            kept = let(household['let'][role])
            owned.append({**kept, 'id': f'kept_{role}', 'rental': {**kept['rental'], **only}})
        if household['rental_gain'][role]:
            home = plain_rental(400_000, 400_000 - 2 * household['rental_gain'][role])
            owned.append({**home, 'id': f'sold_{role}', 'sale': {**home['sale'], **only}})
    config = {'properties': owned}
    if household['lent']:
        config['private_loans'] = [{
            'id': 'loan', 'lender': household['lent'], 'borrower': 'spouse' if household['lent'] == 'primary' else 'primary',
            'principal': 200_000, 'rate': 0.06, 'use': 'personal', 'repayment': 'amortizing', 'interest': 'paid'}]
    if household['home_gain']['primary']:
        config.update(house_value=2_000_000, principal_sale=home_sale(2_000_000, 2_000_000 - 2 * household['home_gain']['primary']))
    if household['borrowed']:
        config.update(house_value=2_000_000, heloc_opening_balance=600_000, heloc_opening_investment_portion=1.0,
                      heloc_rate=0.05, non_reg_yield_rate=0.02)
    members = [retired(role, household['pension'][role], rrsp_balance=household['rrsp'][role], birth_year=household['born'][role],
                       rrsp_undeducted_contributions=household['waiting'][role]) for role in ROLES]
    income = sum(household['pension'].values()) + 12_000 + 2 * OAS
    year = first_year(household['mode'], members, spending=income + household['planned'], expense=household['expense'],
                      order=['rrsp'], **config)
    if year.forced_liquidation_events:
        watched['sold'].add('solvency')
    income_tax, oas_back, refund = one_return(household, watched)
    booked = (year.principal_sale_disposition_tax + year.forced_withdrawal_tax + watched['planned_tax']
              + year.sale_disposition_tax + year.forced_liquidation_tax)
    return {'tax': booked - income_tax, 'oas': 2 * OAS - year.oas_income - oas_back, 'refund': watched['refund'] - refund,
            'claimed': claimed(year) - sum(watched['used'].values())}


@pytest.mark.parametrize('seed', range(60))
def test_an_invented_year_costs_what_its_return_says(monkeypatch, seed):
    found = gaps(monkeypatch, random_household(random.Random(seed)))
    assert found == pytest.approx(dict.fromkeys(found, 0.0), abs=0.05)
