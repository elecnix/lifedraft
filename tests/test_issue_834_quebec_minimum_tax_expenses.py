"""Issue #834: what Quebec's minimum tax deducts of a person's investment expenses.

The expected figures are worked out here from form TP-776.42-V (2026-10), Work Chart 6:
half of the year's expenses, up to the investment income (lines 201 to 215), then waiting
expenses, up to the income left and to a balance that the minimum tax keeps for itself
(line 235). One adult is paid 150,000 in Quebec and owes 20,000 a year on a private loan.
"""
import pytest

import model_fidelity
import test_issue_1035_qc_cap as home_loan
from simulation import FamilySimulation
from test_issue_796_one_quebec_limit_per_person import STEPS, _config, _loan, _member
from test_issue_834_retired_borrower import retired_years
from test_issue_834_sale_gains_limit import rental

BASIC_CREDIT = 18_952 * 0.14


def quebec_extra_tax(income, regular_deducts, minimum_deducts, gain):
    """The 2026 tables. ``income`` holds the taxed half of the gain."""
    taxed = income - regular_deducts
    assert taxed > 132_245
    regular = (54_345 * 0.14 + 54_335 * 0.19 + 23_565 * 0.24
               + (taxed - 132_245) * 0.2575 - BASIC_CREDIT)
    minimum = 0.19 * (income + gain / 2 - minimum_deducts - 183_680) - BASIC_CREDIT / 2
    return max(0.0, minimum - regular)


def run(time_step, *, years, gain, interest=20_000.0, received=5_000.0, **settings):
    """The rental is sold in the last year. The investment income is the interest received
    on money lent, so it's the same every year."""
    loans = [_loan(principal=interest / 0.05)] if interest else []
    if received:
        loans.append({**_loan('friend_b', 'primary', received / 0.05), 'id': 'lent'})
    settings.setdefault('properties', [rental(gain, year=2025 + years)] if gain else [])
    return FamilySimulation(_config(
        loans, projection_years=years, time_step=time_step, living_costs=20_000.0,
        family_members=[_member('primary', gross_income=150_000, birth_year=1990)],
        **settings)).run()


@STEPS
def test_ten_years_of_waiting_interest_then_a_sale(time_step):
    """150,000 waits for the regular tax. For the minimum tax, ten years of 10,000 - 5,000
    leave 50,000, and it also deducts half of the year's 20,000."""
    last = run(time_step, years=11, gain=400_000.0)[-1]
    assert last.sm_qc_carry_forward == pytest.approx(0.0)
    expected = quebec_extra_tax(355_000.0, 170_000.0, 60_000.0, 400_000.0)
    assert expected == pytest.approx(23_305.48)
    assert last.qc_imr_surcharge == pytest.approx(expected)


@STEPS
def test_half_of_the_expenses_comes_back_when_the_gain_covers_them(time_step):
    year = run(time_step, years=1, gain=1_000_000.0)[0]
    assert year.qc_imr_surcharge == pytest.approx(
        quebec_extra_tax(655_000.0, 20_000.0, 10_000.0, 1_000_000.0))


@STEPS
def test_nothing_waits_for_the_minimum_tax_when_the_income_covers_the_expenses(time_step):
    """25,000 of income covers the 20,000 every year, so ten years change nothing."""
    first = run(time_step, years=1, gain=1_000_000.0, received=25_000.0)[-1]
    last = run(time_step, years=11, gain=1_000_000.0, received=25_000.0)[-1]
    assert last.sm_qc_carry_forward == 0
    assert last.qc_imr_surcharge == pytest.approx(first.qc_imr_surcharge)
    assert last.qc_imr_surcharge == pytest.approx(
        quebec_extra_tax(675_000.0, 20_000.0, 10_000.0, 1_000_000.0))


@STEPS
def test_income_between_half_and_all_of_the_expenses(time_step):
    """12,000 of income covers half of the 20,000. So 8,000 a year waits for the regular
    tax and nothing for the minimum tax, which deducts only the year's own half."""
    last = run(time_step, years=11, gain=1_000_000.0, received=12_000.0)[-1]
    assert last.qc_imr_surcharge == pytest.approx(
        quebec_extra_tax(662_000.0, 100_000.0, 10_000.0, 1_000_000.0))


def balances(years, deducted=None, **settings):
    """The minimum tax's balance at the start of each year. ``deducted`` receives what the
    minimum tax deducts each year."""
    from rule_registry import RULES
    import simulation_rules  # noqa: F401 -- fills RULES
    seen, rule = [], RULES['quebec_minimum_tax_expenses']

    def spy(ws, ctx):
        seen.append(dict(ws.opening_qc_minimum_tax_carry))
        fired = rule(ws, ctx)
        if deducted is not None:
            deducted.append(ws.qc_minimum_tax_expenses.get('primary', 0.0))
        return fired
    RULES['quebec_minimum_tax_expenses'] = spy
    try:
        run(years=years, **settings)
    finally:
        RULES['quebec_minimum_tax_expenses'] = rule
    return seen


@STEPS
def test_a_small_sale_uses_nothing_of_the_balance(time_step):
    """Two years leave 10,000. A taxable gain of 11,000 with 5,000 of income leaves 6,000
    after the year's half of 10,000. But the regular tax can't use any waiting interest
    that year, because 16,000 doesn't even cover its 20,000: so nothing is used."""
    seen = balances(4, time_step=time_step, gain=0,
                    properties=[rental(22_000.0, year=2028)])
    assert [b.get('primary', 0.0) for b in seen] == pytest.approx([0, 5_000, 10_000, 10_000])


@STEPS
def test_a_medium_sale_uses_what_the_regular_tax_uses(time_step):
    """A taxable gain of 18,000 leaves 3,000 of room above the year's 20,000. The regular
    tax uses 3,000 of what waits, so the minimum tax uses 3,000 of its own 10,000."""
    seen = balances(4, time_step=time_step, gain=0,
                    properties=[rental(36_000.0, year=2028)])
    assert [b.get('primary', 0.0) for b in seen] == pytest.approx([0, 5_000, 10_000, 7_000])


@STEPS
def test_the_federal_minimum_tax_adds_back_half_of_private_loan_interest(time_step):
    """The federal minimum is 20.5% and a Quebec resident pays 83.5% of the difference. At
    this income the regular tax loses 33% of the interest."""
    with_loan = run(time_step, years=1, gain=1_000_000.0, received=0)[0]
    without = run(time_step, years=1, gain=1_000_000.0, received=0, interest=0)[0]
    assert with_loan.amt_surcharge - without.amt_surcharge == pytest.approx(
        0.835 * (20_000 * 0.33 - 10_000 * 0.205))


@STEPS
def test_outside_quebec_there_is_no_balance(time_step):
    seen = balances(3, time_step=time_step, gain=0, province='ontario')
    assert seen == [{}, {}, {}]


@STEPS
def test_a_retired_adult_sells_after_the_loan_is_gone(time_step):
    """30,000 waits for the regular tax and 10,000 for the minimum tax, from a loan repaid
    before retirement. A gain of 400,000 releases both. Without pay or a loan, the regular
    tax is on 200,000 - 30,000 and the minimum tax on 400,000 - 10,000."""
    cfg = _config([], projection_years=2, time_step=time_step, living_costs=20_000.0,
                  properties=[rental(400_000.0, year=2027)],
                  family_members=[_member('primary', gross_income=0, birth_year=1966,
                                          retirement_age=60)])
    cfg.retirement_data = {'spending_target': 0.0, 'oas_annual_max': 0.0,
                           'drawdown_order': ['tfsa', 'non_reg']}
    simulation = FamilySimulation(cfg)
    simulation._state.jurisdiction_state['canada'].update(
        qc_carry_forward=30_000.0, qc_minimum_tax_carry={'primary': 10_000.0})
    first, last = simulation.run()
    assert (first.sm_qc_carry_forward, last.sm_qc_carry_forward) == (30_000.0, 0.0)
    assert last.qc_imr_surcharge == pytest.approx(
        quebec_extra_tax(200_000.0, 30_000.0, 10_000.0, 400_000.0))


@STEPS
def test_the_whole_gain_is_income_for_the_minimum_tax(time_step):
    """Line 205 holds the taxable half of the gain and line 207 adds it again. So half of
    1,200,000 is deducted in full from a gain of 1,000,000, while the regular tax stops at
    500,000."""
    year = run(time_step, years=1, gain=1_000_000.0, interest=1_200_000.0, received=0)[0]
    assert year.qc_imr_surcharge == pytest.approx(
        quebec_extra_tax(650_000.0, 500_000.0, 600_000.0, 1_000_000.0))


@STEPS
def test_half_of_the_expenses_above_the_income_waits(time_step):
    """Half of 500,000, less a gain of 200,000 that is deducted, leaves 50,000 for later
    years."""
    deducted = []
    seen = balances(2, deducted, time_step=time_step, gain=0, interest=500_000.0, received=0,
                    properties=[rental(200_000.0, year=2026)])
    assert [b.get('primary', 0.0) for b in seen] == pytest.approx([0, 50_000])
    assert deducted[0] == pytest.approx(200_000)


@STEPS
def test_private_loan_interest_alone_can_cause_a_federal_minimum_tax(time_step):
    """Pay of 400,000 and no gain. 350,000 of interest leaves 50,000 taxed, and the minimum
    tax counts 175,000 more, above its exemption of 181,440."""
    cfg = _config([_loan(principal=7_000_000.0)], projection_years=1, time_step=time_step,
                  living_costs=20_000.0,
                  family_members=[_member('primary', gross_income=400_000, birth_year=1990)])
    assert FamilySimulation(cfg).run()[0].amt_surcharge > 0


@STEPS
def test_the_gains_that_a_fund_pays_out_count_whole_too(time_step):
    """100,000 invested, without growth, pays 4,000 of gains. Half of the 20,000 of interest
    less the whole 4,000 leaves 6,000."""
    seen = balances(2, time_step=time_step, gain=0, received=0, investment_return=0.0,
                    portfolio_data={'accounts': {
        'non_reg': {'balance': 100_000.0, 'cost_basis': 100_000.0,
                    'yield': {'capital_gains': 0.04}}}})
    assert [b.get('primary', 0.0) for b in seen] == pytest.approx([0, 6_000])


@STEPS
def test_a_retired_borrower_who_sells(time_step):
    """The withdrawal's interest lowered the tax above the limit, and the sale allows the
    rest. Both are deducted in the regular tax, and half of all of it in the minimum tax
    (lines 201 and 235). Nothing waits."""
    year = retired_years(time_step, years=1, sale=rental(1_000_000.0, year=2026))[0][0]
    interest = home_loan._traced_interest(year)
    income = 16_800 + year.drawdown_taxable + 500_000
    assert year.sm_qc_carry_forward == pytest.approx(0.0)
    extra = quebec_extra_tax(income, interest, interest / 2, 1_000_000.0)
    assert extra > 30_000
    assert year.qc_imr_surcharge == pytest.approx(extra)


def state_after(carried=None, **settings):
    """The first year's working state, once every rule has run."""
    from rule_registry import RULES
    seen, rule = [], RULES['amt']

    def spy(ws, ctx):
        seen.append(ws)
        return rule(ws, ctx)
    RULES['amt'] = spy
    try:
        simulation = FamilySimulation(
            _config(projection_years=1, living_costs=20_000.0, **settings))
        simulation._state.jurisdiction_state['canada'].update(carried or {})
        simulation.run()
    finally:
        RULES['amt'] = rule
    return seen[-1]


@STEPS
def test_the_losses_of_other_years_are_expenses_too(time_step):
    """Lines 181 and 199: 6,000 of past losses with half of 20,000 make 16,000 of expenses.
    A gain of 12,000 leaves 4,000 waiting for the minimum tax."""
    ws = state_after({'capital_loss_carryforward': 6_000.0}, loans=[_loan(principal=400_000.0)], time_step=time_step,
                     properties=[rental(12_000.0, year=2026)])
    assert ws.capital_loss_offset_applied == pytest.approx(6_000.0)
    assert ws.new_qc_minimum_tax_carry == pytest.approx({'primary': 4_000.0})
    assert ws.qc_minimum_tax_expenses['primary'] == pytest.approx(6_000.0)


@STEPS
def test_another_inclusion_rate_leaves_the_whole_gain(time_step):
    """Line 205 with line 207 is the whole gain. The account sells for 100,000 of gain to pay
    a bill, and three quarters of it are taxed. Half of the interest, less the gain, waits."""
    ws = state_after(
        loans=[_loan(principal=6_000_000.0)], time_step=time_step, investment_return=0.0,
        non_reg_yield_rate=0.0, capital_gains_inclusion=0.75,
        portfolio_data={'accounts': {'non_reg': {
            'balance': 1_000_000.0, 'cost_basis': 900_000.0, 'yield': {'interest': 0.0}}}})
    gain = ws.solvency_realized_gain
    assert 20_000 < gain < 100_000
    assert ws.new_qc_minimum_tax_carry['primary'] == pytest.approx(150_000 - gain)


@STEPS
def test_the_spouse_has_the_same_figures_as_the_first_adult(time_step):
    """Eleven years and a sale, once for each adult, with the other one without income. The
    account's own gains are shared, so none is invested."""
    results = {}
    for role, other in (('primary', 'spouse'), ('spouse', 'primary')):
        loans = [_loan(role, principal=400_000.0),
                 {**_loan('friend_b', role, 100_000.0), 'id': 'lent'}]
        members = [_member('primary', gross_income=0, birth_year=1990),
                   _member('spouse', gross_income=0, birth_year=1990)]
        members[0 if role == 'primary' else 1]['gross_income'] = 150_000
        year = FamilySimulation(_config(
            loans, projection_years=11, time_step=time_step, living_costs=20_000.0,
            family_members=members, properties=[rental(400_000.0, year=2036, owner=role)],
        )).run()[-1]
        results[role] = (year.qc_imr_surcharge, year.amt_surcharge, year.total_assets)
    assert results['spouse'] == pytest.approx(results['primary'])
    assert results['spouse'][0] == pytest.approx(23_305.48)


def test_the_report_names_the_interest_that_cant_be_declared():
    """Also for a single adult, and only in Quebec."""
    alone = {'family': {'members': [_member('primary')], 'private_loans': [_loan()]},
             'tax': {'province': 'quebec'}}
    note = {a.id: a for a in model_fidelity.all_approximations()}[
        'quebec_waiting_interest_starts_at_zero']

    def applies(cfg):
        return note.applies(model_fidelity.FidelityContext(cfg=cfg))
    assert applies(alone)
    assert not applies({**alone, 'tax': {'province': 'ontario'}})
    assert not applies({**alone, 'family': {'members': [_member('primary')]}})
