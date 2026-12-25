"""Issue #303, the projection's part: frozen brackets are those of the household's
own province in its start year, not Quebec's in 2026.

Each case is run in yearly and monthly steps. The expected amounts are worked out
by hand from the published 2025 and 2026 limits and rates.
"""

import pytest

from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig


def _simulation(province, start_year=2026, step='yearly', pay=110_000, frozen=True):
    config = SimulationConfig.from_dict({
        'family': {'members': [
            {'role': 'primary', 'birth_year': 1980, 'gross_income': pay,
             'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0},
            {'role': 'spouse', 'birth_year': 1980, 'gross_income': 70_000,
             'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0},
        ], 'children': []},
        'assumptions': {'start_year': start_year, 'projection_years': 2,
                        'inflation': 0.02, 'salary_growth': 0.0,
                        'frozen_brackets': frozen, 'time_step': step},
        'tax': {'province': province},
    })
    return FamilySimulation(config, adapter=CanadaAdapter(config))


@pytest.mark.parametrize('step', ['yearly', 'monthly'])
def test_a_frozen_ontario_household_pays_ontario_rates(step):
    # At 110,000 in 2026: 20.5% federal + 11.16% Ontario. At 70,000: 20.5% + 9.15%.
    for year in _simulation('ontario', step=step).run():
        assert year.primary_marginal == pytest.approx(0.3166)
        assert year.spouse_marginal == pytest.approx(0.2965)


@pytest.mark.parametrize('step', ['yearly', 'monthly'])
def test_a_household_that_starts_in_2025_keeps_the_2025_limits(step):
    # At 58,000 in Quebec, 57,375 was the 2025 federal limit (58,523 in 2026), so the
    # second federal rate applies: 20.5% x 0.835 + 19%.
    for year in _simulation('quebec', 2025, step, pay=58_000).run():
        assert year.primary_marginal == pytest.approx(0.205 * 0.835 + 0.19, abs=1e-4)


def test_a_province_without_data_is_refused():
    with pytest.raises(ValueError, match='alberta'):
        _simulation('alberta').run()


@pytest.mark.parametrize('frozen', [True, False])
def test_a_start_year_before_the_first_published_one_is_refused(frozen):
    with pytest.raises(ValueError, match='2022.*2023'):
        _simulation('quebec', 2022, frozen=frozen).run()


def test_a_start_year_after_the_last_published_one_is_projected():
    # 58,523 is the 2026 federal limit. Two years at 2% make it 60,887.33, so 60,000 is
    # still in the first federal bracket in 2028: 14% x 0.835 + 19%.
    first = _simulation('quebec', 2028, pay=60_000).run()[0]
    assert first.primary_marginal == pytest.approx(0.14 * 0.835 + 0.19, abs=1e-4)


@pytest.mark.parametrize('province, start_year, pay, rate', [
    ('ontario', 2026, 110_000, 0.3166),
    ('quebec', 2025, 58_000, 0.205 * 0.835 + 0.19),
])
def test_the_optimizer_freezes_the_same_brackets(province, start_year, pay, rate):
    from countries.canada.strategies import STRATEGY_BALANCED
    from optimizer import GridOptimizer
    config = _simulation(province, start_year, pay=pay).config
    years, _ = GridOptimizer(config)._run_simulation(config, STRATEGY_BALANCED)
    assert [y.primary_marginal for y in years] == pytest.approx([rate] * 2, abs=1e-4)
