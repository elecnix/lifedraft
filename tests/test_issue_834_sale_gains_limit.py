"""Issue #834: a sale's taxable gain is investment income for Quebec's limit on expenses.

Schedule N of the Quebec return (TP-1.D.N-V, 2025-12), line 34, adds the year's taxable
gains to the investment income, and line 52 counts the capital losses of other years as an
expense. In these tests, 5,000 of private loan interest is owed every year and there is no
other investment income, so all of it waits until a sale. The brackets are Quebec's of 2026.
"""
import copy

import pytest

import simulation_rules  # noqa: F401 -- fills RULES
import test_issue_1035_qc_cap as home_loan
from countries.canada.adapter import CanadaAdapter
from rule_registry import RULES, YearWorkingState
from rules_quebec_limit import _quebec_tax_charged
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from tax_schedule import TaxSchedule
from test_issue_710_wire_amt import _amt_ctx
from test_issue_796_one_quebec_limit_per_person import (
    STEPS, _config, _loan, _member, _years)
from test_issue_834_retired_borrower import retired_years

TOP = 0.2575  # above 132,245


def rental(gain, year=2028, owner='primary'):
    return {'id': 'rental', 'kind': 'rental', 'net_equity': gain + 100_000.0,
            'value_share': gain + 100_000.0, 'acb_share': 100_000.0, 'secured_share': 0.0,
            'sale': {'year': year, 'selling_costs': 0.0, 'owner_roles': {owner: 1.0},
                     'designated_principal_residence_years': []}}


def third_year(gain, *, loans=None, owner='primary', **settings):
    """10,000 waits from 2026 and 2027, and 5,000 more is owed in 2028."""
    return _years([_loan()] if loans is None else loans, projection_years=3,
                  properties=[rental(gain, owner=owner)] if gain else [], **settings)[2]


def quebec_tax(income):
    """On the brackets of 2026, before credits, as the program charges it."""
    bottoms = [(0, 0.14), (54_345, 0.19), (108_680, 0.24), (132_245, 0.2575)]
    tops = [bottom for bottom, _ in bottoms[1:]] + [float('inf')]
    return sum(rate * max(0.0, min(income, top) - bottom)
               for (bottom, rate), top in zip(bottoms, tops))


def charged(start, refused, taxable_gain):
    """Quebec's tax before the release. The year's pay is taxed with all of the private
    loan interest off, then what the limit refuses, then the sale on top of the pay."""
    return quebec_tax(start + refused) + quebec_tax(start + taxable_gain) - quebec_tax(start)


# 60,000 of pay less 5,000 of interest, which waits. 10,000 waited from the first two years.
RELEASE_15_000 = charged(55_000, 5_000, 100_000) - quebec_tax(160_000 - 15_000)


@STEPS
def test_a_large_gain_releases_everything_that_waits(time_step):
    """The year ends with the tax on 60,000 + 100,000 - 15,000, and no less."""
    year = third_year(200_000.0, time_step=time_step)
    assert year.sm_qc_carry_forward == pytest.approx(0.0)
    assert 0 < RELEASE_15_000 < 15_000 * TOP
    assert year.qc_gains_limit_tax_saved == pytest.approx(RELEASE_15_000)


@STEPS
@pytest.mark.parametrize('owner', ['primary', 'spouse'])
@pytest.mark.parametrize('pay', [0, 12_000, 30_000, 60_000, 110_000, 150_000, 250_000])
@pytest.mark.parametrize('interest, received', [
    (5_000, 0), (20_000, 3_000), (60_000, 12_000), (150_000, 0)])
def test_no_more_is_refunded_than_was_charged(time_step, owner, pay, interest, received):
    """Quebec's tax after the refund is never below the tax on the final income, and the
    refund is never above what was charged. Above the basic amount the two are equal."""
    members = [_member('primary', gross_income=pay if owner == 'primary' else 0),
               _member('spouse', gross_income=pay if owner == 'spouse' else 0)]
    loans = [_loan(owner, principal=interest / 0.05)]
    if received:
        loans.append({**_loan('friend_b', owner, received / 0.05), 'id': 'lent'})
    for gain in (5_000.0, 60_000.0, 300_000.0):
        year = _years(loans, family_members=members, living_costs=20_000.0,
                      investment_return=0.0, time_step=time_step,
                      properties=[rental(gain, year=2026, owner=owner)])[0]
        start, half = pay + received - interest, gain / 2
        refused = max(0, interest - received)
        before = charged(start, refused, half)
        final = start + half + max(0, refused - half)
        refund = year.qc_gains_limit_tax_saved
        assert 0 <= refund <= before + 0.01
        if refund:
            assert before - refund >= quebec_tax(final) - 0.01
        # What the release saves on the return, where the basic amount cancels 2,653.28.
        value = (max(0, quebec_tax(start + half + refused) - 2_653.28)
                 - max(0, quebec_tax(final) - 2_653.28))
        assert refund <= value + 0.01
        if final > 18_952:
            assert before - refund == pytest.approx(quebec_tax(final), abs=0.01)


@STEPS
def test_a_small_gain_releases_only_its_taxable_half(time_step):
    year = third_year(8_000.0, time_step=time_step)
    assert year.sm_qc_carry_forward == pytest.approx(15_000 - 4_000)
    assert year.qc_gains_limit_tax_saved == pytest.approx(4_000 * 0.19)


@STEPS
def test_the_saving_reaches_the_taxable_account(time_step, monkeypatch):
    with_rule = third_year(200_000.0, time_step=time_step)
    monkeypatch.setitem(RULES, 'quebec_gains_limit', lambda ws, ctx: False)
    without = third_year(200_000.0, time_step=time_step)
    more = with_rule.non_reg_balance - without.non_reg_balance
    assert more == pytest.approx(with_rule.qc_gains_limit_tax_saved)
    # Federal tax doesn't have this limit, so nothing federal moves.
    assert with_rule.amt_surcharge == without.amt_surcharge
    assert with_rule.after_tax_income == without.after_tax_income


@STEPS
def test_each_adult_has_their_own_gains(time_step):
    both = [_loan('primary'), _loan('spouse')]
    year = third_year(200_000.0, loans=both, owner='spouse', couple=True, time_step=time_step)
    assert year.sm_qc_carry_forward == pytest.approx(15_000)
    assert year.spouse_qc_carry_forward == pytest.approx(0.0)
    assert year.qc_gains_limit_tax_saved == pytest.approx(RELEASE_15_000)


def home_loan_with_dividends(time_step):
    """``(interest, allowed, refund)`` of a worker with 60,000 of pay and 200,000 of taxable
    gain. Quebec allows the interest up to the dividends before the sale is known."""
    kept, year = (retired_years(time_step, age=50, dividends=0.02, years=1, sale=sale)[0][0]
                  for sale in (None, rental(400_000.0, year=2026)))
    assert year.sm_qc_carry_forward == pytest.approx(0.0)
    return (home_loan._traced_interest(year), kept.sm_qc_deductible,
            year.qc_gains_limit_tax_saved)


@STEPS
def test_only_the_released_interest_is_refunded(time_step):
    interest, allowed, refund = home_loan_with_dividends(time_step)
    assert 0 < allowed < interest
    assert refund == pytest.approx((interest - allowed) * TOP)


@pytest.mark.xfail(strict=True, reason=(
    '#329: a sale is taxed on top of the whole pay, before the home loan interest that '
    'Quebec already allowed is taken off, so the year ends above the tax of the return'))
@STEPS
def test_a_sale_year_ends_at_the_tax_of_the_return(time_step):
    interest, allowed, refund = home_loan_with_dividends(time_step)
    pay, half = 60_000, 200_000
    charged = quebec_tax(pay - allowed) + quebec_tax(pay + half) - quebec_tax(pay)
    assert charged - refund == pytest.approx(quebec_tax(pay + half - interest))


@STEPS
def test_a_retiree_with_rent_ends_the_year_at_the_tax_of_the_return(time_step):
    """The interest is taken off the rent, 30,000 waited before, and a rental is sold. Each
    dollar of both is deducted once, so the tax is the one on what is left."""
    rent = 60_000
    year = retired_years(time_step, cpp=0, spending=0, rent=rent, waiting=30_000.0, years=1,
                         sale=rental(300_000.0, year=2026))[0][0]
    interest = home_loan._traced_interest(year)
    assert year.sm_qc_carry_forward == pytest.approx(0.0)
    charged_so_far = (quebec_tax(rent - interest)
                      + quebec_tax(rent + 150_000) - quebec_tax(rent))
    assert year.qc_gains_limit_tax_saved == pytest.approx(
        charged_so_far - quebec_tax(rent + 150_000 - interest - 30_000))


@STEPS
def test_a_private_loan_and_a_home_loan_wait_together(time_step):
    """Both kinds of interest wait for the first adult, and a gain that covers half of the
    total releases the same share of each."""
    first = both_kinds(time_step, gain=0.0)
    waits, private = first.new_qc_carry_forward, first.new_qc_loan_carry_forward['primary']
    assert 0 < private < waits
    after = both_kinds(time_step, gain=waits)
    assert after.new_qc_carry_forward == pytest.approx(waits / 2)
    assert after.new_qc_loan_carry_forward['primary'] == pytest.approx(private / 2)
    assert after.qc_deductible - first.qc_deductible == pytest.approx((waits - private) / 2)
    # The pay is taxed without the 5,000 that waits, and the sale without either interest.
    pay, half = home_loan.GROSS_INCOME, waits / 2
    assert after.qc_gains_limit_tax_saved == pytest.approx(
        quebec_tax(pay) + quebec_tax(pay - 5_000 + half) - quebec_tax(pay - 5_000)
        - quebec_tax(pay))


@STEPS
@pytest.mark.parametrize('household', [
    dict(age=68), dict(age=68, rent=5_000), dict(age=68, rent=60_000, cpp=0),
    dict(age=74), dict(age=80, rent=20_000), dict(age=74, spending=0),
    dict(age=68, first=('tfsa',), spending=600_000, living_costs=600_000),
    dict(age=74, first=('tfsa',), spending=600_000, living_costs=600_000),
    dict(age=50), dict(age=50, rent=30_000, living_costs=560_000),
    dict(age=50, dividends=0.02), dict(age=68, spouse={'birth_year': 1950}),
    dict(age=50, spouse={'birth_year': 1950, 'gross_income': 0}, dividends=0.02),
    dict(age=50, into_rrsp=True), dict(age=66, rent=60_000, cpp=4_000, into_rrsp=True),
])
@pytest.mark.parametrize('gain', [30_000.0, 300_000.0])
def test_what_the_year_charged_is_what_the_program_booked(time_step, household, gain):
    """The refund is limited by what each rule charged. With Quebec's brackets alone, the
    taxes that those rules book must add up to the same total. So this fails when one of
    them changes how it taxes an income and ``_quebec_tax_charged`` doesn't follow."""
    booked, computed = [], []
    split, brackets = TaxSchedule.split, TaxSchedule.brackets
    rule, drawdown = RULES['quebec_gains_limit'], RULES['retirement_drawdown']

    def quebec_only(self, year):
        federal, quebec = split(self, year)
        return [{**bracket, 'rate': 0.0} for bracket in federal], quebec

    def after_drawdown(ws, ctx):
        fired = drawdown(ws, ctx)
        booked.append(ws.drawdown_taxable_primary + ws.drawdown_taxable_spouse
                      - ws.drawdown_net_delivered if fired else 0.0)
        return fired

    def before_the_refund(ws, ctx):
        booked[-1] += (
            quebec_tax(ctx.primary_taxable_income) + quebec_tax(ctx.spouse_taxable_income)
            + ws.qc_expense_limit_tax_primary + ws.qc_expense_limit_tax_spouse
            + ws.forced_withdrawal_tax + ws.solvency_tax_paid + ws.heloc_servicing_tax
            + ws.loan_prepayment_tax + ws.sale_disposition_tax + ws.sm_unwind_tax
            - ws.sm_interest_nondrawdown_tax_saving - ws.traced_borrowing_tax_savings
            - ws.readvance_tax_savings - ws.rrsp_refund)
        computed.append(sum(_quebec_tax_charged(ws, ctx, role)
                            for role in ('primary', 'spouse')))
        return rule(ws, ctx)

    TaxSchedule.split = quebec_only
    TaxSchedule.brackets = lambda self, year: split(self, year)[1]
    RULES.update(quebec_gains_limit=before_the_refund, retirement_drawdown=after_drawdown)
    try:
        retired_years(time_step, years=2, sale=rental(gain, year=2026), **household)
    finally:
        TaxSchedule.split, TaxSchedule.brackets = split, brackets
        RULES.update(quebec_gains_limit=rule, retirement_drawdown=drawdown)
    assert computed == pytest.approx(booked, abs=0.01)
    assert max(booked) > 0


def both_kinds(time_step, gain):
    """The state after a first year with 5,000 of private loan interest, and interest on
    money borrowed on the home."""
    seen, rule = [], RULES['amt']

    def spy(ws, ctx):
        seen.append(ws)
        return rule(ws, ctx)
    doc = copy.deepcopy(home_loan._cfg(
        projection_years=1, yield_dict={'eligible_dividends': 0.0}))
    doc['assumptions']['investment_return'] = 0.0
    cfg = SimulationConfig.from_dict(doc)
    cfg.time_step, cfg.private_loans = time_step, [_loan()]
    cfg.properties = [rental(gain, year=cfg.start_year)] if gain else []
    RULES['amt'] = spy
    try:
        FamilySimulation(cfg, adapter=CanadaAdapter(cfg), use_readvanceable=False,
                         deduct_later=False, lump_sum=home_loan.LUMP_SUM).run()
    finally:
        RULES['amt'] = rule
    return seen[-1]


def home_sale(gain, exempt_from=None):
    periods = [] if exempt_from is None else [{'from': exempt_from, 'to': None}]
    return {'year': 2028, 'value_share': gain + 100_000.0, 'acb_share': 100_000.0,
            'selling_costs': 0.0, 'owner_roles': {'primary': 1.0},
            'designated_principal_residence_years': periods}


def test_an_exempt_home_releases_nothing():
    year = third_year(0, house_value=300_000, principal_sale=home_sale(200_000.0, '2000-01-01'))
    assert year.sm_qc_carry_forward == pytest.approx(15_000)
    assert year.qc_gains_limit_tax_saved == 0


def test_a_home_that_was_never_designated_releases_its_taxable_half():
    year = third_year(0, house_value=300_000, principal_sale=home_sale(8_000.0))
    assert year.sm_qc_carry_forward == pytest.approx(11_000)


def test_a_year_with_more_losses_than_gains_adds_nothing():
    """Only the gain left after the year's losses counts, and it stops at zero. The loss is
    written as the cash check writes it: a negative amount, in the whole gain too."""
    for loss, left in ((-3_000.0, 5_000.0), (-9_000.0, 0.0)):
        ws = YearWorkingState(year=0)
        ws.drawdown_realized_capital_gain = 8_000.0
        ws.solvency_realized_gain = ws.solvency_realized_loss = loss
        ws.new_qc_carry_forward = 15_000.0
        RULES['quebec_gains_limit'](ws, _amt_ctx(primary_income_pre=60_000.0))
        assert ws.new_qc_carry_forward == pytest.approx(15_000.0 - left / 2)


def years_that_start_with(carried, time_step='yearly', **settings):
    """The years of a household whose state already holds ``carried``."""
    sim = FamilySimulation(_config([], time_step=time_step, **settings))
    sim._state.jurisdiction_state['canada'].update(carried)
    return sim.run()


@STEPS
def test_the_losses_of_other_years_come_first(time_step):
    """Line 52: 30,000 of past losses against 50,000 of taxable gain leave 20,000."""
    year = years_that_start_with(
        {'qc_carry_forward': 45_000.0, 'capital_loss_carryforward': 30_000.0}, time_step,
        properties=[rental(100_000.0, year=2026)])[0]
    assert year.capital_loss_offset_applied == pytest.approx(30_000)
    assert year.sm_qc_carry_forward == pytest.approx(25_000)


@STEPS
def test_interest_waits_without_a_loan_until_a_sale(time_step):
    """No loan is left. The account earns nothing, so the interest waits for the sale."""
    years = years_that_start_with(
        {'qc_carry_forward': 45_000.0}, time_step, projection_years=3,
        properties=[rental(60_000.0)])
    assert [y.sm_qc_carry_forward for y in years] == pytest.approx([45_000, 45_000, 15_000])
    # 60,000 of pay and 30,000 of gain: what is released is taxed at 19%, then at 14%.
    assert years[2].qc_gains_limit_tax_saved == pytest.approx(30_000 * 0.19)


@STEPS
def test_without_a_loan_the_investment_income_uses_what_waits(time_step):
    first, second = years_that_start_with(
        {'qc_carry_forward': 45_000.0}, time_step, projection_years=2, invested=100_000.0)
    # The account pays 4% on its balance at the end of the year.
    assert first.sm_qc_deductible == pytest.approx(0.04 * first.non_reg_balance)
    assert first.readvance_tax_savings == pytest.approx(0.19 * first.sm_qc_deductible)
    assert second.sm_qc_carry_forward == pytest.approx(
        45_000 - first.sm_qc_deductible - second.sm_qc_deductible)


def test_outside_quebec_nothing_changes():
    year = third_year(200_000.0, province='ontario')
    assert year.sm_qc_carry_forward == 0
    assert year.qc_gains_limit_tax_saved == 0
