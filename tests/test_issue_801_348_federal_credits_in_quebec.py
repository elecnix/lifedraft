"""Issues #801 and #348: in Quebec, a federal non-refundable credit also lowers the
refundable abatement (return 5005-R: 16.5% of line 42900, which comes after the
credits of line 35000). So it saves 83.5% of its amount. Quebec's own credits,
and every credit in another province, keep their full value.
"""

import pytest

from countries.canada.adapter import CanadaAdapter
from countries.canada.tax_calc import tuition_tax_credit
from simulation import FamilySimulation
from simulation_config import SimulationConfig


@pytest.mark.parametrize('tuition, quebec, ontario', [
    # 15% x 0.835 + 8% in Quebec, 15% elsewhere.
    (400, 82.10, 60.00), (2_500, 513.125, 375.00),
    (4_000, 821.00, 600.00), (9_650, 1_980.6625, 1_447.50),
])
def test_tuition_credit_2024(tuition, quebec, ontario):
    assert tuition_tax_credit(tuition, 2024, province='quebec') == pytest.approx(quebec, abs=0.001)
    assert tuition_tax_credit(tuition, 2024, province='ontario') == pytest.approx(ontario)


def _tax_saved(member, province='quebec', year=2026, step='yearly', children=(), pay=80_000):
    """How much more cash the household has with what ``member`` declares."""
    def cash(extra, kids):
        config = SimulationConfig.from_dict({
            'family': {'members': [
                {'role': 'primary', 'id': 'primary', 'birth_year': 1980, 'gross_income': pay,
                 'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0, **extra},
            ], 'children': list(kids)},
            'assumptions': {'start_year': year, 'projection_years': 1, 'inflation': 0.02,
                            'time_step': step},
            'tax': {'province': province},
            'household_budget': {'living_costs': 1_000},
        })
        return FamilySimulation(config, adapter=CanadaAdapter(config)).run()[0].after_tax_income
    return cash(member, children) - cash({}, ())


@pytest.mark.parametrize('step', ['yearly', 'monthly'])
@pytest.mark.parametrize('declared, quebec, ontario', [
    # Quebec's own credit, and 83.5% of the federal one.
    ({'medical_expenses': 10_000}, 1_064.00 + 0.835 * 1_064.00, 1_064.00),
    ({'donations': 5_000}, 1_192.00 + 0.835 * 1_420.00, 1_420.00),
])
def test_medical_and_donation_credits(declared, quebec, ontario, step):
    member = {'credits_by_year': {2026: declared}}
    assert _tax_saved(member, step=step) == pytest.approx(quebec, abs=0.01)
    assert _tax_saved(member, 'ontario', step=step) == pytest.approx(ontario, abs=0.01)


@pytest.mark.parametrize('step', ['yearly', 'monthly'])
def test_a_tuition_credit_lowers_the_households_tax_by_its_value(step):
    assert _tax_saved({'tuition_by_year': {2024: 400}}, year=2024, step=step) == pytest.approx(82.10)


@pytest.mark.parametrize('province, saved', [
    # The federal limit is the credit on 5,000 of tuition: 15% in 2024.
    ('quebec', 750 * 0.835), ('ontario', 750)])
@pytest.mark.parametrize('tuition, share', [(5_000, 1.0), (9_000, 1.0), (2_000, 0.4)])
def test_a_child_transfers_the_federal_credit_at_its_value(province, saved, tuition, share):
    if province == 'ontario':
        year, saved = 2025, saved * 0.145 / 0.15  # Ontario's tables start in 2025.
    else:
        year = 2024
    child = {'name': 'child_a', 'birth_year': 2004, 'tuition_by_year': {year: tuition},
             'tuition_transfer_to': 'primary'}
    assert _tax_saved({}, province, year, children=[child]) == pytest.approx(saved * share, abs=0.01)
