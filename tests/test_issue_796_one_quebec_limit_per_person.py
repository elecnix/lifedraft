"""Issue #796: Quebec's limit on investment expenses also covers private loans.

Schedule N of the Quebec return (TP-1.D.N, 2025) adds back the investment expenses
that exceed the year's investment income (line 40), and carries them forward
(line 80). There is one limit for each person, whatever they borrowed from.
"""
import pytest

import model_fidelity
import objective
from simulation import FamilySimulation
from simulation_config import SimulationConfig

STEPS = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
FRIEND = {'id': 'lender_a', 'relationship': 'friend'}
# 60,000 of pay is in Quebec's second bracket (19%) in 2026, before and after 5,000 less.
SECOND_BRACKET = 0.19


def _loan(borrower='primary', lender=FRIEND, principal=100_000.0, use='investment'):
    return {'id': f'loan_{borrower}', 'lender': lender,
            'lender_is_external': isinstance(lender, dict), 'borrower': borrower,
            'rate': 0.05, 'principal': principal, 'use': use,
            'repayment': 'on_demand', 'interest': 'paid'}


def _member(role, **facts):
    return {'role': role, 'id': role, 'gross_income': 60_000, 'birth_year': 1980,
            'retirement_age': 65, 'cpp_monthly_estimated': 0, 'rrsp_balance': 0, **facts}


def _config(loans, *, invested=0.0, share=None, couple=False, time_step='yearly',
            **settings):
    """No growth, and a 4% interest yield on `invested`."""
    members = [_member('primary')] + ([_member('spouse')] if couple else [])
    estate = {} if share is None else {'non_reg_primary_share': share}
    return SimulationConfig(**{**dict(
        projection_years=1, start_year=2026, investment_return=0.04,
        non_reg_yield_rate=0.04, inflation=0.0, salary_growth=0.0, savings_rate=0.0,
        house_value=0, mortgage_balance=0, mortgage_rate=0.0, amortization_years=25,
        margin_available=0, living_costs=40_000.0 * len(members), province='quebec',
        frozen_brackets=True, time_step=time_step, family_members=members,
        private_loans=loans, estate_data=estate,
        portfolio_data={'accounts': {'non_reg': {
            'balance': invested, 'cost_basis': invested, 'yield': {'interest': 0.04}}}},
        children=[]), **settings})


def _years(loans, **settings):
    return FamilySimulation(_config(loans, **settings)).run()


def _tax_saved(loans, year=0, **settings):
    with_loan, without = _years(loans, **settings), _years([], **settings)
    return with_loan[year].after_tax_income - without[year].after_tax_income


@STEPS
def test_no_investment_income_no_quebec_deduction(time_step):
    saved = _tax_saved([_loan()], time_step=time_step)
    assert saved == pytest.approx(664.66, abs=0.01)
    year = _years([_loan()], time_step=time_step)[0]
    assert year.sm_qc_carry_forward == pytest.approx(5_000)


def test_interest_above_the_limit_can_cross_a_bracket():
    """10,000 of interest takes 60,000 of pay below 54,345, where Quebec's rate falls
    from 19% to 14%. None of it is allowed, so both parts of the tax come back."""
    limited = _tax_saved([_loan(principal=200_000.0)])
    everything = _tax_saved([_loan(principal=200_000.0)], invested=1_000_000.0)
    assert everything - limited == pytest.approx(0.19 * 5_655 + 0.14 * 4_345, abs=0.01)


@STEPS
def test_enough_investment_income_deducts_everything(time_step):
    # 200,000 at 4% is at least 8,000 of interest, more than the 5,000 paid.
    saved = _tax_saved([_loan()], invested=200_000.0, time_step=time_step)
    assert saved == pytest.approx(664.66 + 950.00, abs=0.01)
    year = _years([_loan()], invested=200_000.0, time_step=time_step)[0]
    assert year.sm_qc_carry_forward == 0


def test_the_interest_received_on_a_loan_is_investment_income():
    """The borrower also lent 40,000 to a child: 2,000 of interest received."""
    lent = {**_loan(borrower='child_a', lender='primary', principal=40_000.0,
                    use='consumption'), 'id': 'lent'}
    child = [{'name': 'child_a', 'id': 'child_a', 'birth_year': 2001}]
    both = _years([_loan(), lent], children=child)[0]
    assert both.sm_qc_carry_forward == pytest.approx(3_000)


@STEPS
def test_each_adult_has_their_own_limit(time_step):
    """The primary owns the whole account. The spouse's loan can't use its income."""
    settings = dict(couple=True, invested=200_000.0, share=1.0, time_step=time_step)
    assert _tax_saved([_loan('primary')], **settings) == pytest.approx(1_614.66, abs=0.01)
    assert _tax_saved([_loan('spouse')], **settings) == pytest.approx(664.66, abs=0.01)
    year = _years([_loan('spouse')], **settings)[0]
    assert year.sm_qc_carry_forward == 0
    assert year.spouse_qc_carry_forward == pytest.approx(5_000)


def test_the_account_is_shared_as_declared():
    """The spouse owns a quarter of the account, so a quarter of its income."""
    settings = dict(couple=True, invested=200_000.0)
    all_of_it = _years([_loan('spouse')], share=0.0, **settings)[0]
    quarter = _years([_loan('spouse')], share=0.75, **settings)[0]
    income = 0.04 * quarter.non_reg_balance
    assert all_of_it.spouse_qc_carry_forward == 0
    assert quarter.spouse_qc_carry_forward == pytest.approx(5_000 - income / 4, rel=0.03)


def test_carried_interest_is_deducted_in_a_later_year():
    """5,000 waits from the first year. The second has 4,000 of income and no loan."""
    config = _config([_loan()], projection_years=2)
    simulation = FamilySimulation(config)
    from simulation import simulate_year
    context = simulation._build_context()
    first, state = simulate_year(simulation._state, 0, context)
    assert first.sm_qc_carry_forward == pytest.approx(5_000)
    # The loan is repaid and 100,000 arrives: 4,000 of investment income.
    config.private_loans.clear()
    from dataclasses import replace
    later, _ = simulate_year(replace(state, non_reg_balance=100_000.0,
                                     non_reg_acb=100_000.0), 1, context)
    plain = _years([], projection_years=2)[1]
    used = 5_000 - later.sm_qc_carry_forward
    assert used == pytest.approx(4_000, rel=0.05)
    assert later.after_tax_income - plain.after_tax_income == pytest.approx(
        SECOND_BRACKET * used, abs=0.01)


def _with_both_loans(**settings):
    """A home loan of 100,000 to invest at 5%, beside the private loan."""
    return dict(house_value=500_000.0, mortgage_balance=100_000.0, mortgage_rate=0.05,
                deductible_mortgage_balance=100_000.0,
                deductible_mortgage_interest=5_000.0, **settings)


def test_both_kinds_of_loan_share_one_limit_and_one_carry_forward():
    """4,000 or so of income against 10,000 of interest: half of what Quebec allows
    goes to each loan, and the rest waits in one amount."""
    settings = _with_both_loans(invested=100_000.0)
    year = _years([_loan()], **settings)[0]
    private_part = (_tax_saved([_loan()], **settings) - 664.66) / SECOND_BRACKET
    allowed = 10_000 - year.sm_qc_carry_forward
    assert allowed == pytest.approx(4_000, rel=0.05)
    assert private_part == pytest.approx(allowed / 2, abs=0.1)
    assert year.sm_qc_deductible == pytest.approx(allowed / 2, abs=0.1)


@STEPS
def test_the_quebec_saving_reaches_the_cash_only_once(time_step):
    """The saving on the private loan is cash. The saving on the home loan is a
    report figure, and the private loan must add nothing to it."""
    settings = _with_both_loans(invested=1_000_000.0, time_step=time_step)
    with_loan, without = _years([_loan()], **settings)[0], _years([], **settings)[0]
    assert with_loan.after_tax_income - without.after_tax_income == pytest.approx(
        664.66 + 950.00, abs=0.01)
    assert with_loan.sm_qc_deductible == pytest.approx(without.sm_qc_deductible)
    for name in ('readvance_tax_savings', 'traced_borrowing_tax_savings'):
        assert getattr(with_loan, name) <= getattr(without, name), name


def test_a_private_loan_does_not_raise_the_limit_of_a_home_loan():
    """The account's income counts whether or not a private loan exists, also for a
    household whose only home loan is the readvanced line."""
    def allowed(loans):
        config = _config(loans, invested=60_000.0, projection_years=3,
                         house_value=600_000.0, mortgage_balance=200_000.0,
                         mortgage_rate=0.05, heloc_rate=0.06)
        years = FamilySimulation(config, use_readvanceable=True).run()
        return years[2].sm_qc_deductible, years[2].readvance_interest

    alone, interest = allowed([])
    beside, _ = allowed([_loan(principal=1_000.0)])
    assert 0 < interest < 2_400
    assert alone == pytest.approx(interest)
    assert beside == pytest.approx(alone)


def test_outside_quebec_nothing_is_limited():
    ontario = dict(province='ontario')
    assert _tax_saved([_loan()], **ontario) == pytest.approx(
        _tax_saved([_loan()], invested=1_000_000.0, **ontario), abs=0.01)
    assert _years([_loan()], **ontario)[0].sm_qc_carry_forward == 0


def test_a_loan_for_spending_carries_nothing():
    year = _years([_loan(use='consumption')])[0]
    assert year.sm_qc_carry_forward == 0


def test_the_estate_uses_what_both_adults_carry():
    config = _config([_loan('primary'), _loan('spouse')], couple=True, share=1.0)
    from config_serde import config_to_dict
    results = FamilySimulation(config).run()
    arguments = objective._estate_call_args(results, config_to_dict(config))
    assert arguments['qc_carry_forward'] == pytest.approx(10_000)


def test_the_report_says_whose_income_the_account_is():
    couple = {'family': {'members': [_member('primary'), _member('spouse')],
                         'private_loans': [_loan()]}, 'tax': {'province': 'quebec'}}
    by_id = {a.id: a for a in model_fidelity.all_approximations()}
    note = by_id['quebec_expense_limit_uses_declared_shares']
    applies = lambda cfg: note.applies(model_fidelity.FidelityContext(cfg=cfg))
    assert applies(couple)
    assert not applies({**couple, 'tax': {'province': 'ontario'}})
