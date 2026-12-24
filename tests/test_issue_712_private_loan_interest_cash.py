"""Issue #712: the interest on a loan between individuals is paid and received."""
import pytest

import model_fidelity
from objective import MAX_AFTER_TAX_INCOME
from simulation import FamilySimulation
from simulation_config import SimulationConfig

LENDER = {'id': 'lender_a', 'relationship': 'friend'}


def _loan(lender, borrower, use='consumption', interest='paid', repayment='on_demand'):
    return {'id': 'loan', 'lender': lender, 'lender_is_external': isinstance(lender, dict),
            'borrower': borrower, 'rate': 0.05, 'principal': 100_000.0, 'use': use,
            'repayment': repayment, 'interest': interest}


def _member(role, **facts):
    return {'role': role, 'id': role, 'gross_income': 60_000, 'birth_year': 1980,
            'retirement_age': 65, 'cpp_monthly_estimated': 0, 'rrsp_balance': 0, **facts}


def _config(loans, *, couple=False, time_step='yearly', primary=None, **settings):
    members = [_member('primary', **(primary or {}))]
    if couple:
        members.append(_member('spouse'))
    return SimulationConfig(**{**dict(
        projection_years=2, start_year=2026, investment_return=0.0,
        non_reg_yield_rate=0.0, inflation=0.0, salary_growth=0.0, savings_rate=0.0,
        house_value=0, mortgage_balance=0, mortgage_rate=0.0, amortization_years=25,
        margin_available=0, living_costs=45_000.0 * len(members), province='quebec',
        time_step=time_step, family_members=members, private_loans=loans,
        portfolio_data={'accounts': {
            'non_reg': {'balance': 100_000.0, 'cost_basis': 100_000.0}}},
        children=[{'name': 'child_a', 'id': 'child_a', 'birth_year': 2001}]), **settings})


def _first_year(loans, **settings):
    return FamilySimulation(_config(loans, **settings)).run()[0]


def _figures(year):
    """The year's results without the list of declared loans that comes with them."""
    return {**vars(year), 'attribution_summary': None}


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('use', ['consumption', 'investment'])
def test_the_borrower_pays_the_interest(use, time_step):
    before = _first_year([], time_step=time_step)
    after = _first_year([_loan(LENDER, 'primary', use)], time_step=time_step)
    # 100,000 at 5% is 5,000. The pay left after living costs covers part of it, with
    # the tax saved by the deduction when the money was borrowed to invest. Savings
    # cover the rest.
    saved_tax = after.after_tax_income - before.after_tax_income
    assert (saved_tax > 0) == (use == 'investment')
    left = before.after_tax_income - 45_000
    assert after.debt_service == pytest.approx(5_000)
    assert after.solvency_shortfall == pytest.approx(5_000 - left - saved_tax)
    assert before.non_reg_balance - after.non_reg_balance == pytest.approx(
        5_000 - left - saved_tax)


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_the_lender_receives_the_interest(time_step):
    before = _first_year([], time_step=time_step)
    after = _first_year([_loan('primary', 'child_a')], time_step=time_step)
    # 5,000 comes in, and the tax on it is less than that.
    gained = after.after_tax_income - before.after_tax_income
    assert 2_000 < gained < 5_000
    assert after.solvency_shortfall == 0
    assert after.non_reg_balance == pytest.approx(100_000)


def test_the_interest_received_pays_a_bill():
    # Living costs are 3,000 above what the pay leaves, less than the interest brings.
    budget = _first_year([]).after_tax_income + 3_000
    without = _first_year([], living_costs=budget)
    received = _first_year([_loan('primary', 'child_a')], living_costs=budget)
    assert without.solvency_shortfall == pytest.approx(3_000)
    assert received.solvency_shortfall == 0


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_a_loan_between_the_two_adults_moves_no_cash(time_step):
    before = _first_year([], couple=True, time_step=time_step)
    after = _first_year([_loan('spouse', 'primary')], couple=True, time_step=time_step)
    assert after.debt_service == 0
    # Both have the same pay, so only the tax on the 5,000 changes.
    tax = before.after_tax_income - after.after_tax_income
    assert 0 < tax < 5_000 * 0.5331


@pytest.mark.parametrize('lender, borrower', [(LENDER, 'primary'), ('primary', 'child_a')])
def test_a_loan_without_interest_changes_nothing(lender, borrower):
    loan = _loan(lender, borrower, interest='on_demand')
    assert _figures(_first_year([loan])) == _figures(_first_year([]))


def test_a_loan_that_the_couple_has_no_part_in_moves_no_cash():
    assert _figures(_first_year([_loan(LENDER, 'child_a')])) == _figures(_first_year([]))


def test_a_retired_borrower_pays_the_interest():
    retired = dict(primary={'birth_year': 1958, 'retirement_age': 65},
                   retirement_data={'spending_target': 30_000})
    before = _first_year([], **retired)
    after = _first_year([_loan(LENDER, 'primary')], **retired)
    assert after.any_retired
    assert after.solvency_shortfall - before.solvency_shortfall == pytest.approx(5_000)
    # Money that pays interest can't be spent, so the income ranked is 5,000 lower.
    income = MAX_AFTER_TAX_INCOME.fn
    assert income([before], {}) - income([after], {}) == pytest.approx(5_000)


def test_the_reserve_covers_the_interest():
    # Six months of 45,000 a year in living costs and 5,000 in interest. The year's
    # shortfall then comes out of the reserve first.
    settings = dict(emergency_reserve_target_months=6, emergency_reserve_rate=0.0,
                    emergency_reserve_held_in='non_reg')
    year = _first_year([_loan(LENDER, 'primary')], **settings)
    assert year.emergency_reserve_target == pytest.approx(25_000)
    assert year.emergency_reserve_balance == pytest.approx(
        25_000 - year.solvency_shortfall)


@pytest.mark.parametrize('loans, told', [([], False), ([_loan(LENDER, 'primary')], True)])
def test_the_report_says_what_happens_to_the_principal(loans, told):
    context = model_fidelity.FidelityContext(cfg={'family': {'private_loans': loans}})
    notes = [note for note in model_fidelity.all_approximations()
             if note.id == 'private_loan_principal_left_out' and note.is_active(context)]
    assert bool(notes) == told
    for note in notes:
        assert "isn't counted as a debt" in note.summary
        assert 'Repaying it' in note.detail
        assert note.findings(context) == [
            'loan: 100,000 borrowed by primary from lender_a']


@pytest.mark.parametrize('loan, told', [
    (_loan('child_a', 'primary'),
     ["loan: 5,000 a year goes to child_a and leaves the family's total"]),
    (_loan('primary', 'child_a'),
     ["loan: 5,000 a year comes from child_a and adds to the family's total"]),
    (_loan(LENDER, 'child_a'),
     ["loan: 5,000 a year is owed by child_a, and nothing pays it"]),
    (_loan(LENDER, 'primary'), None),
    (_loan('spouse', 'primary'), None),
    (_loan('child_a', 'primary', interest='on_demand'), None)])
def test_the_report_says_that_a_childs_accounts_do_not_change(loan, told):
    context = model_fidelity.FidelityContext(cfg={'family': {
        'members': [_member('primary'), _member('spouse')], 'private_loans': [loan]}})
    notes = [note for note in model_fidelity.all_approximations()
             if note.id == 'private_loan_interest_of_a_child' and note.is_active(context)]
    assert [note.findings(context) for note in notes] == ([] if told is None else [told])
    for note in notes:
        assert 'max_family_after_tax_networth' in note.biased_figure


@pytest.mark.parametrize('loan, told', [
    (_loan('primary', 'child_a'), ['loan: primary receives 5,000 a year, before tax']),
    (_loan('primary', 'child_a', interest='on_demand'), None),
    (_loan(LENDER, 'primary'), None),
    (_loan('spouse', 'primary'), None)])
def test_the_report_says_where_received_interest_goes(loan, told):
    context = model_fidelity.FidelityContext(cfg={'family': {
        'members': [_member('primary'), _member('spouse')], 'private_loans': [loan]}})
    notes = [note for note in model_fidelity.all_approximations()
             if note.id == 'private_loan_interest_received_unused' and note.is_active(context)]
    assert [note.findings(context) for note in notes] == ([] if told is None else [told])
    for note in notes:
        assert "isn't saved" in note.summary
        assert note.issue == '#715' and '#624' in note.detail
