"""Issue #812: Quebec's minimum tax counts the taxpayer's non-refundable credits.

Form TP-776.42 takes all of them off the regular tax, and off the minimum it takes
80% of the credit for gifts and 50% of the others (Work Chart 7). Each amount below
was worked out by hand from the form. The household is made up.
"""

import pytest

import simulation_rules  # noqa: F401 -- populates RULES via rules_* imports
from countries.canada.amt import AMTCredit
from countries.canada.tax_calc import quebec_tax
from rule_registry import RULES, YearWorkingState
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_710_wire_amt import _amt_ctx

BASIC_CREDIT = 2_653.28  # 18,952 x 14%, 2026
GIFTS = {'credits_by_year': {2026: {'donations': 10_000.0}}}
MEDICAL = {'credits_by_year': {2026: {'medical_expenses': 20_000.0}}}
TUITION = {'tuition_by_year': {2026: 10_000.0}}


def _config(province='quebec', target=0.0, bills=0.0, **primary):
    """An adult aged 50 who earns 60,000, and a retired spouse without income, who draws
    ``target`` from an account that is all gain. With ``bills``, the spouse is 50 too and
    the account is sold for the first adult."""
    config = SimulationConfig.from_dict({
        'family': {'members': [
            {'role': 'primary', 'birth_year': 1976, 'gross_income': 60_000,
             'retirement_age': 65, **primary},
            {'role': 'spouse', 'birth_year': 1976 if bills else 1956, 'gross_income': 0,
             'retirement_age': 65}], 'children': []},
        'accounts': {},
        'assumptions': {'start_year': 2026, 'projection_years': 1, 'inflation': 0.02,
                        'salary_growth': 0.0, 'investment_return': 0.0},
        'tax': {'province': province},
        'portfolio': {'accounts': {'non_reg': {'balance': 3_000_000, 'cost_basis': 0}}},
        'retirement': {'spending_target': target}})
    config.living_costs = bills
    return config


def _minimum_tax(pay, gain, carried_in=0.0, tuition_credit=0.0, **primary):
    """The minimum tax rule alone, to set the gain to the dollar."""
    ws = YearWorkingState(year=0)
    ws.drawdown_realized_capital_gain = gain
    ws.drawdown_taxable_primary = gain / 2
    ws.quebec_tuition_credit_by_owner = {'primary': tuition_credit}
    RULES['amt'](ws, _amt_ctx(
        config=_config(**primary), primary_income_pre=pay, primary_retired=False,
        primary_taxable_income=pay,
        qc_imr_credit_opening={
            'primary': (AMTCredit(year=2025, amount=carried_in),) * bool(carried_in)}))
    return ws


# Worked out from the form alone by someone who saw neither this code nor its figures.
@pytest.mark.parametrize('declared,tuition_credit,extra', [
    ({}, 0.0, 9_592.98),        # 89,174.16 of minimum - 79,581.18
    # The year's income is 360,000 with half of the gain.
    (GIFTS, 0.0, 10_105.68),    # 87,123.36 - 77,017.68; 200 x 20% + 9,800 x 25.75%
    (MEDICAL, 0.0, 10_236.98),  # 88,530.16 - 78,293.18; (20,000 - 10,800) x 14%
    ({}, 800.0, 9_992.98),      # 88,774.16 - 78,781.18; 10,000 x 8%
], ids=['basic', 'gifts', 'medical', 'tuition'])
def test_a_year_that_pays_follows_the_form(declared, tuition_credit, extra):
    ws = _minimum_tax(60_000.0, 600_000.0, tuition_credit=tuition_credit, **declared)
    assert ws.qc_imr_surcharge == pytest.approx(extra, abs=0.01)


@pytest.mark.parametrize('gain,recovered', [
    (0.0, 13_629.47),        # all the regular tax: 16,282.75 - 2,653.28
    (200_000.0, 17_607.02),  # 38,381.18 of regular tax - 20,774.16 of minimum
])
def test_a_year_that_recovers_follows_the_form(gain, recovered):
    ws = _minimum_tax(100_000.0, gain, carried_in=50_000.0)
    assert ws.qc_imr_surcharge == 0.0
    assert ws.qc_imr_credit_recovered == pytest.approx(recovered, abs=0.01)


@pytest.mark.parametrize('declared,credit,share', [
    ({}, 0.0, 0.0), (GIFTS, 2_563.50, 0.8), (MEDICAL, None, 0.5),
    (TUITION, 800.00, 0.5),
    # Refundable: it is no part of line 399.
    ({'credits_by_year': {2026: {'solidarity': 1_000.0}}}, 0.0, 0.0),
], ids=['basic', 'gifts', 'medical', 'tuition', 'solidarity'])
def test_the_projection_counts_each_credit_at_its_share(declared, credit, share):
    year = FamilySimulation(_config(bills=500_000.0, **declared)).run()[0]
    gain = year.realized_capital_gains
    assert gain > 500_000, "the scenario sells at a gain"
    if credit is None:  # 14% of the expenses above 3% of the year's income
        credit = 0.14 * (20_000 - 0.03 * (60_000 + gain / 2))
    minimum = (0.19 * (60_000 + gain - 183_680) - 0.5 * BASIC_CREDIT - share * credit)
    regular = quebec_tax(60_000 + gain / 2, 2026) - BASIC_CREDIT - credit
    assert year.qc_imr_surcharge == pytest.approx(minimum - regular, abs=0.01)


def test_the_regular_tax_does_not_hold_the_basic_credit_yet():
    """Fails when #325 takes the basic credit off ``quebec_tax``. The minimum tax rule
    must then stop taking it off itself, or it would count twice."""
    # 14% x 54,345 + 19% x 5,655
    assert quebec_tax(60_000.0, 2026) == pytest.approx(8_682.75, abs=0.01)


def test_another_province_has_no_quebec_minimum_tax():
    year = FamilySimulation(_config(province='ontario', target=500_000.0)).run()[0]
    assert year.qc_imr_surcharge == 0.0


@pytest.mark.parametrize('province,birth_years,years,shown', [
    ('quebec', (1970, 1972), 10, True),    # 65 in the last year, 2035
    ('quebec', (1970, 1972), 9, False),
    ('quebec', (1990,), 5, True),          # lives alone
    ('ontario', (1956, 1956), 10, False),
])
def test_the_report_names_the_credits_left_out(province, birth_years, years, shown):
    from model_fidelity import active_approximations

    config = {
        'family': {'members': [
            {'role': role, 'birth_year': born, 'gross_income': 0}
            for role, born in zip(('primary', 'spouse'), birth_years)], 'children': []},
        'assumptions': {'start_year': 2026, 'projection_years': years},
        'tax': {'province': province}}
    names = [a.id for a in active_approximations(config)]
    assert ('quebec_minimum_tax_without_age_credit' in names) is shown
