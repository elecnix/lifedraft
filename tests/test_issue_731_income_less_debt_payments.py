"""Issue #731: what a household pays on its debts isn't income it can spend.

``max_after_tax_income`` never subtracted those payments, so a plan that borrows
could win although it leaves less to spend. Every test runs the engine on one
retired adult with 1,000,000 of savings, without return or inflation. The savings
pay for everything, so both plans deliver the same spending money and the scores
differ by the payments alone. Each expected amount is calculated by hand.
"""

import pytest

import model_fidelity
from objective import MAX_AFTER_TAX_INCOME
from simulation import FamilySimulation
from simulation_config import SimulationConfig

START, YEARS = 2026, 5
TIME_STEPS = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])


def _run(*, time_step='yearly', birth_year=1955, **debts):
    config = {
        'projection_years': YEARS, 'start_year': START, 'time_step': time_step,
        'investment_return': 0.0, 'non_reg_yield_rate': 0.0, 'inflation': 0.0,
        'salary_growth': 0.0, 'savings_rate': 0.0, 'house_value': 500_000,
        'mortgage_balance': 0, 'mortgage_rate': 0.0, 'amortization_years': 25,
        'margin_available': 0, 'children': [], 'living_costs': 30_000,
        'family_members': [{'role': 'primary', 'id': 'primary', 'gross_income': 0,
                            'birth_year': birth_year, 'retirement_age': 65,
                            'cpp_monthly_estimated': 0}],
        'portfolio_data': {'accounts': {'non_reg': {
            'balance': 1_000_000, 'cost_basis': 1_000_000}}},
        'retirement_data': {'spending_target': 30_000}, **debts}
    return FamilySimulation(SimulationConfig(**config),
                            use_readvanceable=False).run()


def _score(results):
    return MAX_AFTER_TAX_INCOME.evaluate(results)


def _cottage(loan):
    """Bought in the second year for 400,000, with cash or with a loan at 0% over
    25 years, which costs a 25th of its amount each year."""
    purchase = {'year': START + 1, 'closing_costs': 0.0}
    if loan:
        payment = loan / 25
        purchase['financing'] = {
            'mortgage_amount': loan, 'rate': 0.0, 'rate_type': 'fixed',
            'amortization_years': 25, 'origination_year': START + 1,
            'deductible': False, 'owner_roles': {'primary': 1.0},
            'schedule': [{'year': START + 1 + i, 'opening_balance': loan - i * payment,
                          'interest': 0.0, 'principal': payment, 'payment': payment,
                          'end_balance': loan - (i + 1) * payment}
                         for i in range(YEARS - 1)]}
    return {'properties': [{
        'id': 'cottage', 'kind': 'recreational', 'net_equity': 400_000.0 - loan,
        'value_share': 400_000.0, 'secured_share': loan, 'acb_share': 400_000.0,
        'purchase': purchase}]}


@TIME_STEPS
def test_buying_with_a_mortgage_scores_lower_by_what_it_costs(time_step):
    """300,000 over 25 years is 12,000 a year, paid in four of the five years."""
    cash = _run(time_step=time_step, **_cottage(0.0))
    mortgage = _run(time_step=time_step, **_cottage(300_000.0))
    assert not any(r.drawdown_shortfall or r.ruined for r in cash + mortgage)
    assert _score(cash) - _score(mortgage) == pytest.approx(48_000, abs=0.01)


@TIME_STEPS
def test_the_mortgage_of_the_home_counts_like_the_others(time_step):
    """250,000 over 25 years is 10,000 a year, paid in all five years."""
    clear = _run(time_step=time_step)
    owing = _run(time_step=time_step, mortgage_balance=250_000)
    assert _score(clear) - _score(owing) == pytest.approx(50_000, abs=0.01)


@pytest.mark.parametrize('debt, paid', [
    # 500 a month on 60,000 at 0%.
    ({'consumer_loans': [{'id': 'car', 'kind': 'car_loan', 'balance': 60_000,
                          'rate': 0.0, 'payment_monthly': 500.0,
                          'amortization_years': 10}]}, 30_000),
    # 24 payments of 250 and a last one of 1,000, all within the projection.
    ({'installments': [{'id': 'plan', 'owner': 'primary', 'description': 'plan',
                        'start_date': '2027-01-01', 'monthly_amount': 250.0,
                        'number_of_payments': 24, 'final_payment': 1_000.0,
                        'rate': 0.0, 'non_discretionary': True}]}, 7_000),
    # A line of 50,000 at 6%, whose interest is paid and not added to the debt.
    ({'heloc_opening_balance': 50_000, 'heloc_rate': 0.06, 'capitalize_interest': False}, 15_000),
], ids=['car_loan', 'instalments', 'interest_on_the_home_line'])
def test_each_other_debt_counts_once(debt, paid):
    assert _score(_run()) - _score(_run(**debt)) == pytest.approx(paid, abs=0.01)


def test_a_payment_that_a_credit_line_covers_still_counts():
    """No savings are left for the 10,000 a year. A line of credit lends it, and
    what it lends isn't income."""
    savings = {'portfolio_data': {'accounts': {'non_reg': {
        'balance': 150_000, 'cost_basis': 150_000}}}}
    clear = _run(**savings)
    owing = _run(**savings, mortgage_balance=250_000,
                 credit_facility_limit=100_000, credit_facility_rate=0.0)
    assert owing[-1].credit_facility_balance > 0
    spent = [sum(r.drawdown_net_delivered for r in rows) for rows in (clear, owing)]
    assert _score(clear) - _score(owing) == pytest.approx(
        spent[0] - spent[1] + 50_000, abs=0.01)


def test_payments_before_retirement_do_not_count():
    """Retired from the third year: three payments of 10,000."""
    clear = _run(birth_year=1963)
    owing = _run(birth_year=1963, mortgage_balance=250_000)
    assert [r.any_retired for r in owing] == [False, False, True, True, True]
    assert _score(clear) - _score(owing) == pytest.approx(30_000, abs=0.01)


def test_without_debts_the_score_is_the_income():
    results = _run()
    assert _score(results) == pytest.approx(sum(
        r.after_tax_income + r.drawdown_net_delivered for r in results))
    assert _score(results) > 0


def test_the_report_says_what_the_score_contains():
    said = '\n'.join(model_fidelity.render_text({}, 'max_after_tax_income'))
    assert 'subtracts what was paid on debts' in ' '.join(said.split())
    other = '\n'.join(model_fidelity.render_text({}, 'max_net_benefit'))
    assert 'retirement income score' not in other
