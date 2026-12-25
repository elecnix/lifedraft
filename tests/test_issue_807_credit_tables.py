"""Issue #807: the credits a household declares use its own tax tables: its inflation
rate, and the start year's when it freezes its brackets. The expenses themselves are
still found by calendar year.

The federal medical credit counts what exceeds the lesser of 3% of income and a
ceiling: 2,902 in 2026. A Quebec resident keeps 83.5% of a federal credit (#348) and
gets Quebec's own credit too, which has no ceiling.
"""

import pytest

from countries.canada.adapter import CanadaAdapter
from countries.canada.tax_calc import FederalCreditParameters
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from tax_data import TaxDataProvider

STEPS = pytest.mark.parametrize('step', ['yearly', 'monthly'])


def _tax_saved(member, *, start, year, frozen, inflation=0.02, pay=200_000,
               province='quebec', step='yearly', children=()):
    """How much more cash the household has in ``year`` with what ``member`` declares."""
    def cash(extra, kids):
        config = SimulationConfig.from_dict({
            'family': {'members': [
                {'role': 'primary', 'id': 'primary', 'birth_year': 1995, 'gross_income': pay,
                 'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0, **extra},
            ], 'children': list(kids)},
            'assumptions': {'start_year': start, 'projection_years': year - start + 1,
                            'inflation': inflation, 'salary_growth': 0.0,
                            'frozen_brackets': frozen, 'time_step': step},
            'tax': {'province': province},
            'household_budget': {'living_costs': 1_000},
        })
        results = FamilySimulation(config, adapter=CanadaAdapter(config)).run()
        return results[-1].after_tax_income
    return cash(member, children) - cash({}, ())


@STEPS
@pytest.mark.parametrize('pay, frozen, inflation, saved', [
    # Quebec: 14% x (10,000 - 3% of pay). Federal: 83.5% of 14% x (10,000 - the lesser).
    (200_000, True, 0.02, 560 + 0.835 * 0.14 * (10_000 - 2_902)),
    (200_000, False, 0.02, 560 + 0.835 * 0.14 * (10_000 - 4_228)),
    # At 4%, the ceiling is 2,902 x 1.04^19 = 6,114: 3% of 200,000 is lower.
    (200_000, False, 0.04, 560 + 0.835 * 0.14 * (10_000 - 6_000)),
    (300_000, False, 0.04, 140 + 0.835 * 0.14 * (10_000 - 6_114)),
])
def test_the_medical_ceiling_of_2045(pay, frozen, inflation, saved, step):
    member = {'credits_by_year': {2045: {'medical_expenses': 10_000}}}
    assert _tax_saved(member, start=2026, year=2045, frozen=frozen, inflation=inflation,
                      pay=pay, step=step) == pytest.approx(saved, abs=0.01)


@STEPS
@pytest.mark.parametrize('frozen, rate', [(True, 0.15), (False, 0.14)])
def test_credits_of_2026_in_a_run_that_starts_in_2024(frozen, rate, step):
    """The lowest federal rate was 15% in 2024 and is 14% in 2026. Quebec's credits
    keep their rates: 8% for tuition, 20% and 24% for donations."""
    def saved(member, children=()):
        return _tax_saved(member, start=2024, year=2026, frozen=frozen, pay=100_000,
                          step=step, children=children)

    assert saved({'tuition_by_year': {2026: 4_000}}) == pytest.approx(
        4_000 * (0.835 * rate + 0.08), abs=0.01)
    # A child's transfer is limited to the credit on 5,000 of tuition.
    child = {'name': 'child_a', 'birth_year': 2006, 'tuition_by_year': {2026: 9_000},
             'tuition_transfer_to': 'primary'}
    assert saved({}, [child]) == pytest.approx(5_000 * 0.835 * rate, abs=0.01)
    assert saved({'credits_by_year': {2026: {'donations': 5_000}}}) == pytest.approx(
        0.835 * (200 * rate + 4_800 * 0.29) + 200 * 0.20 + 4_800 * 0.24, abs=0.01)


def test_the_ceiling_follows_the_rate_of_the_tables():
    tables = TaxDataProvider()
    tables.indexation_rate = 0.04
    assert FederalCreditParameters.for_year(2045, tables).medical_threshold_cap == 6_114
    assert FederalCreditParameters.for_year(2045).medical_threshold_cap == 4_228
    # A published ceiling isn't projected.
    assert FederalCreditParameters.for_year(2025, tables).medical_threshold_cap == 2_834
