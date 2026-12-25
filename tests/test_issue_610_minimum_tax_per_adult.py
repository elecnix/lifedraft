"""Issue #610: each adult owes the minimum tax on their own income and their own gains.

Made-up Quebec couples in 2026. Amounts in dollars come from the tax brackets, worked out
apart from the rule.
"""

import itertools

import pytest

import simulation_rules  # noqa: F401 -- fills RULES
from countries.canada.amt import AMTCredit
from rule_registry import RULES, YearWorkingState
from simulation import FamilySimulation
from test_issue_710_wire_amt import _amt_ctx
from test_issue_812_quebec_minimum_tax_credits import _config
from test_issue_823_property_sale_in_minimum_tax import (
    TIME_STEPS, _run, _sale, quebec_extra_tax)

GAIN = 600_000.0
ROLES = ('primary', 'spouse')
OTHER = {'primary': 'spouse', 'spouse': 'primary'}
PAYS = pytest.mark.parametrize('pay', [0.0, 60_000.0, 150_000.0, 300_000.0])


def _couple(**pay):
    return [{'role': role, 'id': role, 'gross_income': pay[role], 'birth_year': 1980,
             'retirement_age': 65, 'cpp_monthly_estimated': 0} for role in ROLES]


def _taxes(year):
    return year.amt_surcharge, year.qc_imr_surcharge


@TIME_STEPS
@pytest.mark.parametrize('owner', ROLES)
@PAYS
def test_the_owner_of_the_gain_owes_what_they_would_owe_alone(time_step, owner, pay):
    """The other adult's pay used to hide this tax. Quebec: 19% x (600,000 - 183,680) -
    1,326.64 = 77,774.16 of minimum tax, less 64,131.18 of regular tax."""
    year = _run(time_step, rental=_sale(GAIN, owners={owner: 1.0}),
                family_members=_couple(**{owner: 0.0, OTHER[owner]: pay}))[0]
    assert _taxes(year) == pytest.approx((11_578.76, 13_642.98), abs=0.01)


@TIME_STEPS
@PAYS
def test_a_gain_shared_in_halves_stays_under_both_exemptions(time_step, pay):
    year = _run(time_step, rental=_sale(GAIN, owners={'primary': 0.5, 'spouse': 0.5}),
                family_members=_couple(primary=0.0, spouse=pay))[0]
    assert year.realized_capital_gains == GAIN
    assert _taxes(year) == (0.0, 0.0)


def _rule(credits=None, pot=2_000_000.0, interest=0.0, **adults):
    """The rule alone. ``adults`` gives each one's pay and gain on a sold property."""
    ws = YearWorkingState(year=0)
    ws.sm_interest_deduction = ws.qc_deductible = interest
    ws.new_nonreg_bal = ws.new_nonreg_acb = pot
    for role, (_, gain) in adults.items():
        ws.property_gain_by_owner[role] = ws.sale_taxable_by_owner[role] = gain / 2
    pay = {role: adults[role][0] if role in adults else 0.0 for role in ROLES}
    opening = {role: (AMTCredit(year=2025, amount=amount),)
               for role, amount in (credits or {}).items()}
    RULES['amt'](ws, _amt_ctx(
        primary_retired=False, primary_taxable_income=pay['primary'],
        primary_income_pre=pay['primary'], spouse_taxable_income=pay['spouse'],
        spouse_income_pre=pay['spouse'], amt_credit_opening=opening,
        qc_imr_credit_opening=opening))
    return ws


ADULTS = list(itertools.product((0.0, 40_000.0, 120_000.0, 400_000.0),
                                (0.0, 250_000.0, 700_000.0, 2_000_000.0)))


@pytest.mark.parametrize('interest', [0.0, 20_000.0])
def test_a_couple_owes_the_sum_of_its_adults(interest):
    charged = 0
    for first, second in itertools.product(ADULTS, ADULTS):
        couple = _rule(primary=first, spouse=second, interest=interest)
        alone = [_rule(primary=first, interest=interest), _rule(primary=second)]
        for tax in ('amt_surcharge', 'qc_imr_surcharge'):
            assert getattr(couple, tax) == pytest.approx(
                sum(getattr(adult, tax) for adult in alone), abs=1e-6), (first, second)
        charged += couple.amt_surcharge > 0
    assert charged > 100


@pytest.mark.parametrize('owner', ROLES)
def test_a_credit_comes_back_only_to_the_adult_who_paid(owner):
    """250,000 of pay leaves room to recover 5,000, but only for the one who earns it."""
    kept = _rule(credits={owner: 5_000.0}, **{OTHER[owner]: (250_000.0, 0.0)})
    assert (kept.amt_credit_recovered, kept.qc_imr_credit_recovered) == (0.0, 0.0)
    assert [c.amount for c in kept.amt_credit_closing[owner]] == [5_000.0]
    assert kept.amt_credit_closing[OTHER[owner]] == ()

    back = _rule(credits={owner: 5_000.0}, **{owner: (250_000.0, 0.0)})
    assert (back.amt_credit_recovered, back.qc_imr_credit_recovered) == (5_000.0, 5_000.0)


def test_each_adult_carries_their_share_of_what_was_paid():
    """The account pays only 10,000, so each credit is reduced in the same proportion."""
    year = _rule(primary=(0.0, GAIN), spouse=(0.0, 900_000.0), pot=10_000.0)
    owed = {role: _rule(primary=(0.0, gain))
            for role, gain in (('primary', GAIN), ('spouse', 900_000.0))}
    share = 10_000.0 / sum(a.amt_surcharge + a.qc_imr_surcharge for a in owed.values())
    for role, alone in owed.items():
        assert year.amt_credit_closing[role][0].amount == pytest.approx(
            alone.amt_surcharge * share)
        assert year.qc_imr_credit_closing[role][0].amount == pytest.approx(
            alone.qc_imr_surcharge * share)


def _with_a_loss(loss, *, planned=0.0, sold=0.0, denied=0.0, interest=0.0):
    """An adult paid 100,000 loses ``loss`` in an emergency sale, in a year when they also
    realize ``planned`` on a withdrawal or ``sold`` on a property."""
    ws = YearWorkingState(year=0)
    ws.new_nonreg_bal = ws.new_nonreg_acb = 1_000_000.0
    ws.drawdown_realized_capital_gain, ws.drawdown_taxable_primary = planned, planned / 2
    ws.property_gain_by_owner['primary'] = ws.sale_taxable_by_owner['primary'] = sold / 2
    ws.solvency_realized_gain = ws.solvency_realized_loss = -loss
    ws.superficial_loss_position_adjustment = denied
    ws.sm_interest_deduction = ws.qc_deductible = interest
    RULES['amt'](ws, _amt_ctx(primary_retired=False, primary_taxable_income=100_000.0,
                              primary_income_pre=100_000.0))
    return ws.amt_taxable_income, *_taxes(ws)


@pytest.mark.parametrize('kind', ['planned', 'sold'])
def test_a_loss_of_the_year_is_taken_off_the_gains_of_the_year(kind):
    """TP-776.42, notes 1 and 2: gains and losses both count in full. The regular tax is on
    half of the net gain."""
    assert _with_a_loss(200_000.0, **{kind: 800_000.0}) == pytest.approx(
        _with_a_loss(0.0, **{kind: 600_000.0}))
    income, _, quebec = _with_a_loss(200_000.0, **{kind: 800_000.0})
    assert income == 400_000.0
    assert quebec == pytest.approx(quebec_extra_tax(400_000, 300_000), abs=0.01)


@pytest.mark.parametrize('kind', ['planned', 'sold'])
def test_a_loss_never_lowers_other_income(kind):
    assert _with_a_loss(900_000.0, interest=1_000.0, **{kind: 800_000.0})[0] == 99_000.0


def test_a_denied_loss_does_not_count():
    """The tax rules refuse a loss when the same investment is bought back (#141)."""
    assert _with_a_loss(200_000.0, sold=800_000.0, denied=200_000.0) == pytest.approx(
        _with_a_loss(0.0, sold=800_000.0))


@TIME_STEPS
def test_a_projection_counts_a_forced_loss_the_year_it_is_released(time_step):
    """Bills force a sale at a loss in 2026. The program holds the loss until 2027, since a
    purchase within 30 days would cancel it (#141). A rental sold in 2027 at a gain of
    900,000 then owes the tax on the difference."""
    rental = _sale(900_000.0)
    rental['sale']['year'] = 2027
    first, second = _run(time_step, rental=rental, savings=1_000_000.0, cost=2_000_000.0,
                         living_costs=400_000.0, years=2)
    loss = -first.forced_liquidation_realized_loss
    assert loss > 100_000
    assert (first.amt_surcharge, first.qc_imr_surcharge) == (0.0, 0.0)
    assert second.qc_imr_surcharge > 0
    assert second.qc_imr_surcharge == pytest.approx(
        quebec_extra_tax(100_000 + (900_000 - loss) / 2, (900_000 - loss) / 2), abs=0.01)


@TIME_STEPS
def test_an_emergency_sale_counts_once(time_step):
    """Bills force the sale of investments that are all gain. The same gain on a planned
    sale of a rental owes the same."""
    forced = _run(time_step, savings=2_000_000.0, living_costs=600_000.0)[0]
    gain = forced.realized_capital_gains
    assert gain > 500_000
    planned = _run(time_step, rental=_sale(gain))[0]
    assert _taxes(forced) == pytest.approx(_taxes(planned), abs=0.01)
    assert forced.qc_imr_surcharge == pytest.approx(
        quebec_extra_tax(100_000 + gain / 2, gain / 2), abs=0.01)


@pytest.mark.parametrize('pay', [60_000, 300_000])
def test_the_gain_follows_the_only_retired_adult(pay):
    """The program taxes the planned withdrawal to the second adult, the only one retired.
    The untaxed half of its gain must be theirs too."""
    year = FamilySimulation(_config(target=500_000.0, gross_income=pay)).run()[0]
    half = year.realized_capital_gains / 2
    assert half > 132_245, "in the top bracket"
    assert year.qc_imr_surcharge > 0
    assert year.qc_imr_surcharge == pytest.approx(quebec_extra_tax(half, half), abs=0.01)


@pytest.mark.parametrize('roles,shown', [(ROLES, True), (('primary',), False)])
def test_the_report_names_the_shared_account(roles, shown):
    from model_fidelity import active_approximations

    names = [a.id for a in active_approximations({
        'family': {'members': [{'role': role, 'birth_year': 1980, 'gross_income': 0}
                               for role in roles], 'children': []},
        'assumptions': {'start_year': 2026, 'projection_years': 5}})]
    assert ('minimum_tax_on_a_shared_account' in names) is shown
