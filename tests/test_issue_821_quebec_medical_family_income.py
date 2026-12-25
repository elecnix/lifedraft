"""Issue #821, first part: Quebec's medical expense credit counts the expenses over 3%
of the income of the couple, not of the person who claims them (Schedule B of the TP-1,
lines 10 to 14 and 36 to 40). The federal credit keeps the person's own income.
"""

import pytest

import simulation_rules  # noqa: F401 -- populates RULES via rules_* imports
from rule_registry import RULES, YearWorkingState
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_710_wire_amt import _amt_ctx


def _config(pay, medical, province='quebec', time_step='yearly'):
    members = []
    for role, amount, expenses in zip(('primary', 'spouse'), pay, medical):
        members.append({'role': role, 'birth_year': 1976, 'gross_income': amount,
                        'retirement_age': 65})
        if expenses:
            members[-1]['credits_by_year'] = {2026: {'medical_expenses': expenses}}
    return SimulationConfig.from_dict({
        'family': {'members': members, 'children': []},
        'accounts': {},
        'assumptions': {'start_year': 2026, 'projection_years': 1, 'inflation': 0.02,
                        'salary_growth': 0.0, 'investment_return': 0.0,
                        'time_step': time_step},
        'tax': {'province': province},
        'household_budget': {'living_costs': 60_000},
        'portfolio': {'accounts': {}}, 'retirement': {'spending_target': 60_000}})


def _granted(pay, medical, **kw):
    """What the declared expenses add to the year's income after tax."""
    years = [FamilySimulation(_config(pay, declared, **kw)).run()[0]
             for declared in (medical, (0, 0))]
    assert all(year.solvency_engaged for year in years), "the yearly check books credits"
    return years[0].after_tax_income - years[1].after_tax_income


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('pay,medical,credit', [
    # Federal (20,000 - 1,800) x 14% = 2,548; Quebec (20,000 - 3% x 150,000) x 14% = 2,170.
    ((60_000, 90_000), (20_000, 0), 4_718.00),
    # Federal (20,000 - 2,700) x 14% = 2,422; Quebec the same 2,170.
    ((60_000, 90_000), (0, 20_000), 4_592.00),
    # Each fills in a Schedule B, with the couple's income on both. Federal 1,148 + 1,022;
    # Quebec (10,000 - 4,500) x 14% = 770, twice.
    ((60_000, 90_000), (10_000, 10_000), 3_710.00),
    # The spouse's income takes the whole Quebec credit away; federal (4,000 - 1,800) x 14%.
    ((60_000, 90_000), (4_000, 0), 308.00),
    # Nobody else's income: 2,548 on each side.
    ((60_000, 0), (20_000, 0), 5_096.00),
    ((60_000,), (20_000,), 5_096.00),
], ids=['first', 'second', 'both', 'under', 'no-pay', 'single'])
def test_quebec_uses_the_income_of_the_couple(pay, medical, credit, time_step):
    assert _granted(pay, medical, time_step=time_step) == pytest.approx(credit, abs=0.01)


def test_another_province_keeps_the_income_of_the_person():
    assert _granted((60_000, 90_000), (20_000, 0), province='ontario') == pytest.approx(
        2_548.00, abs=0.01)


def test_the_minimum_tax_counts_the_credit_on_the_whole_income():
    """With half of the gain, the couple's income is 450,000, so the credit is 14% x
    (20,000 - 13,500) = 910. All of it comes off the regular tax and half of it off the
    minimum, so the extra tax rises by 455. The credit granted earlier in the year still
    leaves the gain out (#821)."""
    extra = []
    for medical in ((20_000, 0), (0, 0)):
        ws = YearWorkingState(year=0)
        ws.drawdown_realized_capital_gain, ws.drawdown_taxable_primary = 600_000.0, 300_000.0
        RULES['amt'](ws, _amt_ctx(
            config=_config((60_000, 90_000), medical),
            primary_income_pre=60_000.0, primary_taxable_income=60_000.0,
            spouse_income_pre=90_000.0, spouse_taxable_income=90_000.0,
            primary_retired=False, spouse_retired=False))
        extra.append(ws.qc_imr_surcharge)
    assert extra[1] > 0.0, "the scenario owes the minimum tax"
    assert extra[0] - extra[1] == pytest.approx(455.00, abs=0.01)
