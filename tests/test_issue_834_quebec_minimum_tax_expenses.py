"""Issue #834: what Quebec's minimum tax deducts of a person's investment expenses.

The expected figures are worked out here from form TP-776.42-V (2026-10), Work Chart 6:
half of the year's expenses, up to the investment income (lines 201 to 215), then waiting
expenses, up to the income left and to a balance that the minimum tax keeps for itself
(line 235). It uses waiting expenses only in a year when the regular tax does, and the
regular tax leaves out the gains of the year's sales for now (#329). One adult is paid
150,000 in Quebec and owes 20,000 a year on a private loan.
"""
import pytest

import model_fidelity
from simulation import FamilySimulation
from test_issue_796_one_quebec_limit_per_person import STEPS, _config, _loan, _member

BASIC_CREDIT = 18_952 * 0.14


def rental(gain, year=2028, owner='primary'):
    return {'id': 'rental', 'kind': 'rental', 'net_equity': gain + 100_000.0,
            'value_share': gain + 100_000.0, 'acb_share': 100_000.0, 'secured_share': 0.0,
            'sale': {'year': year, 'selling_costs': 0.0, 'owner_roles': {owner: 1.0},
                     'designated_principal_residence_years': []}}


def quebec_extra_tax(income, regular_deducts, minimum_deducts, gain):
    """The 2026 tables. ``income`` holds the taxed half of the gain."""
    taxed = income - regular_deducts
    assert taxed > 132_245
    regular = (54_345 * 0.14 + 54_335 * 0.19 + 23_565 * 0.24
               + (taxed - 132_245) * 0.2575 - BASIC_CREDIT)
    minimum = 0.19 * (income + gain / 2 - minimum_deducts - 183_680) - BASIC_CREDIT / 2
    return max(0.0, minimum - regular)


def run(time_step, *, years, gain, interest=20_000.0, received=5_000.0, carried=None,
        **settings):
    """The rental is sold in the last year. The investment income is the interest received
    on money lent, so it's the same every year."""
    loans = [_loan(principal=interest / 0.05)] if interest else []
    if received:
        loans.append({**_loan('friend_b', 'primary', received / 0.05), 'id': 'lent'})
    settings.setdefault('properties', [rental(gain, year=2025 + years)] if gain else [])
    simulation = FamilySimulation(_config(
        loans, projection_years=years, time_step=time_step, living_costs=20_000.0,
        family_members=[_member('primary', gross_income=150_000, birth_year=1990)],
        **settings))
    simulation._state.jurisdiction_state['canada'].update(carried or {})
    return simulation.run()


@STEPS
def test_half_of_the_expenses_is_deducted_when_the_gain_covers_them(time_step):
    """The regular tax deducts 5,000, the investment income without the sale."""
    year = run(time_step, years=1, gain=1_000_000.0)[0]
    assert year.qc_imr_surcharge == pytest.approx(
        quebec_extra_tax(655_000.0, 5_000.0, 10_000.0, 1_000_000.0))


@STEPS
def test_the_sale_uses_nothing_of_the_balance(time_step):
    """Ten years leave 50,000 in the minimum tax's balance. The regular tax uses no waiting
    interest in the sale year, so the minimum tax can't either (lines 230 and 235)."""
    deducted = []
    seen = balances(12, deducted, time_step=time_step, gain=0,
                    properties=[rental(1_000_000.0, year=2036)])
    assert [seen[10], seen[11]] == [pytest.approx({'primary': 50_000.0})] * 2
    assert deducted[10] == pytest.approx(10_000)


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
    """12,000 of income covers half of the 20,000, not all of it. So 8,000 a year waits for
    the regular tax and nothing for the minimum tax."""
    last = run(time_step, years=11, gain=1_000_000.0, received=12_000.0)[-1]
    assert last.qc_imr_surcharge == pytest.approx(
        quebec_extra_tax(662_000.0, 12_000.0, 10_000.0, 1_000_000.0))


def balances(years, deducted=None, carried=None, **settings):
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
        run(years=years, carried=carried, **settings)
    finally:
        RULES['quebec_minimum_tax_expenses'] = rule
    return seen


@STEPS
@pytest.mark.parametrize('balance, used', [(10_000.0, 5_000.0), (3_000.0, 3_000.0)])
def test_later_investment_income_uses_the_balance(time_step, balance, used):
    """25,000 of income covers the year's 20,000 and 5,000 of what waits in the regular tax.
    The minimum tax deducts its half, 10,000, and as much of its own balance as the regular
    tax used, if there is enough (line 235)."""
    deducted = []
    seen = balances(2, deducted, time_step=time_step, gain=0, received=25_000.0,
                    carried={'qc_carry_forward': 30_000.0,
                             'qc_loan_carry_forward': {'primary': 30_000.0},
                             'qc_minimum_tax_carry': {'primary': balance}})
    assert seen[1]['primary'] == pytest.approx(balance - used)
    assert deducted[0] == pytest.approx(10_000 + used)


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
def test_the_whole_gain_is_income_for_the_minimum_tax(time_step):
    """Line 205 holds the taxable half of the gain and line 207 adds it again. So half of
    1,200,000 is deducted in full from a gain of 1,000,000, and nothing waits."""
    deducted = []
    seen = balances(2, deducted, time_step=time_step, gain=0, interest=1_200_000.0,
                    received=0, properties=[rental(1_000_000.0, year=2026)])
    assert deducted[0] == pytest.approx(600_000)
    assert seen[1]['primary'] == pytest.approx(0.0)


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
def test_private_loan_interest_above_the_income_isnt_added_back(time_step):
    """Pay of 150,000 and a taxable gain of 500,000 make 650,000. The federal tax falls to 0
    with 650,000 of interest, so 1,000,000 can't add more back."""
    enough, more, less = (run(time_step, years=1, gain=1_000_000.0, received=0, interest=i)[0]
                          for i in (650_000.0, 1_000_000.0, 600_000.0))
    assert enough.amt_surcharge > 0
    assert more.amt_surcharge == pytest.approx(enough.amt_surcharge)
    assert less.amt_surcharge != pytest.approx(enough.amt_surcharge)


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
def test_the_spouses_share_of_a_funds_gains_counts_whole(time_step):
    """200,000 invested, without growth, pays 8,000 of gains. Half belongs to the spouse, so
    half of their 20,000 of interest less 4,000 leaves 6,000."""
    ws = state_after(
        time_step=time_step, loans=[_loan('spouse', principal=400_000.0)],
        investment_return=0.0, estate_data={'non_reg_primary_share': 0.5},
        family_members=[_member('primary', gross_income=60_000, birth_year=1990),
                        _member('spouse', gross_income=60_000, birth_year=1990)],
        portfolio_data={'accounts': {'non_reg': {
            'balance': 200_000.0, 'cost_basis': 200_000.0, 'yield': {'capital_gains': 0.04}}}})
    assert ws.new_qc_minimum_tax_carry['spouse'] == pytest.approx(6_000.0)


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
    ws = state_after({'capital_loss_carryforward': 6_000.0}, time_step=time_step,
                     loans=[_loan(principal=400_000.0)],
                     properties=[rental(12_000.0, year=2026)])
    assert ws.capital_loss_offset_applied == pytest.approx(6_000.0)
    assert ws.new_qc_minimum_tax_carry == pytest.approx({'primary': 4_000.0})
    assert ws.qc_minimum_tax_expenses['primary'] == pytest.approx(6_000.0)


@STEPS
@pytest.mark.parametrize('role', ['primary', 'spouse'])
def test_each_adult_has_their_own_investment_income(time_step, role):
    """Half of 20,000, less 5,000 of interest received, leaves 5,000 for this adult only."""
    ws = state_after(
        time_step=time_step,
        loans=[_loan(role, principal=400_000.0),
               {**_loan('friend_b', role, 100_000.0), 'id': 'lent'}],
        family_members=[_member('primary', gross_income=60_000, birth_year=1990),
                        _member('spouse', gross_income=60_000, birth_year=1990)])
    assert {r: c for r, c in ws.new_qc_minimum_tax_carry.items() if c} == pytest.approx(
        {role: 5_000.0})


@STEPS
def test_the_losses_of_other_years_are_shared_between_the_adults(time_step):
    """Each adult sells a rental. The first has three quarters of the gains, so three
    quarters of the 40,000 of losses: 10,000 + 30,000 of expenses less 30,000 of gain. The
    spouse has 10,000 + 10,000 less 10,000."""
    sold = [{**rental(30_000.0, year=2026), 'id': 'first'},
            {**rental(10_000.0, year=2026, owner='spouse'), 'id': 'second'}]
    ws = state_after(
        {'capital_loss_carryforward': 40_000.0}, time_step=time_step, properties=sold,
        loans=[_loan(role, principal=400_000.0) for role in ('primary', 'spouse')],
        family_members=[_member('primary', gross_income=60_000, birth_year=1990),
                        _member('spouse', gross_income=60_000, birth_year=1990)])
    assert ws.capital_loss_offset_applied == pytest.approx(20_000.0)
    assert ws.new_qc_minimum_tax_carry == pytest.approx({'primary': 0.0, 'spouse': 5_000.0})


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
    for role in ('primary', 'spouse'):
        loans = [_loan(role, principal=400_000.0),
                 {**_loan('friend_b', role, 100_000.0), 'id': 'lent'}]
        members = [_member('primary', gross_income=0, birth_year=1990),
                   _member('spouse', gross_income=0, birth_year=1990)]
        members[0 if role == 'primary' else 1]['gross_income'] = 150_000
        year = FamilySimulation(_config(
            loans, projection_years=11, time_step=time_step, living_costs=20_000.0,
            family_members=members, properties=[rental(1_000_000.0, year=2036, owner=role)],
        )).run()[-1]
        results[role] = (year.qc_imr_surcharge, year.amt_surcharge, year.total_assets)
    assert results['spouse'] == pytest.approx(results['primary'])
    assert results['spouse'][0] == pytest.approx(
        quebec_extra_tax(655_000.0, 5_000.0, 10_000.0, 1_000_000.0))


@pytest.mark.parametrize('name', [
    'quebec_waiting_interest_starts_at_zero', 'quebec_limit_leaves_out_sales'])
def test_the_report_names_these_limits(name):
    """Also for a single adult, and only in Quebec."""
    alone = {'family': {'members': [_member('primary')], 'private_loans': [_loan()]},
             'tax': {'province': 'quebec'}}
    note = {a.id: a for a in model_fidelity.all_approximations()}[name]

    def applies(cfg):
        return note.applies(model_fidelity.FidelityContext(cfg=cfg))
    assert applies(alone)
    assert not applies({**alone, 'tax': {'province': 'ontario'}})
    assert not applies({**alone, 'family': {'members': [_member('primary')]}})
