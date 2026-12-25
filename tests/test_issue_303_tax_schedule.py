"""Issue #303: one tax schedule for each run, with the household's own province,
start year, freeze and inflation. It never answers with another year's tables."""

import dataclasses

import pytest

from simulation_config import SimulationConfig
from tax_data import TaxDataProvider, default_tax_provider
from tax_schedule import TaxSchedule


def _limits(brackets):
    return [b['max'] for b in brackets]


def test_every_field_is_required():
    assert all(f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING
               for f in dataclasses.fields(TaxSchedule))


def test_a_frozen_schedule_keeps_the_start_year():
    schedule = TaxSchedule('ontario', 2025, frozen=True, indexation_rate=0.02)
    assert [schedule.tax_year(y) for y in (2025, 2026, 2060)] == [2025] * 3
    # Ontario's first 2025 limit, and the federal one.
    assert _limits(schedule.brackets(2060))[:2] == [52_886, 57_375]


def test_the_separate_parts_of_a_frozen_schedule_keep_the_start_year():
    schedule = TaxSchedule('ontario', 2025, frozen=True, indexation_rate=0.02)
    assert schedule.split(2060) == schedule.split(2025)


def test_an_indexed_schedule_follows_the_household_inflation():
    three = TaxSchedule('quebec', 2026, frozen=False, indexation_rate=0.03)
    assert three.tax_year(2030) == 2030
    # The federal limit of 58,523 is the second one in the combined table.
    assert _limits(three.brackets(2030))[1] == pytest.approx(58_523 * 1.03 ** 4, abs=0.01)
    # Asking at 3% doesn't change what the shared 2% provider answers.
    assert _limits(default_tax_provider().get_combined_brackets(2030))[1] == pytest.approx(
        58_523 * 1.02 ** 4, abs=0.01)


def test_the_two_parts_add_up_to_the_combined_rates():
    schedule = TaxSchedule('quebec', 2026, frozen=False, indexation_rate=0.02)
    federal, provincial = schedule.split(2026)
    assert federal[0]['rate'] + provincial[0]['rate'] == pytest.approx(
        schedule.brackets(2026)[0]['rate'], abs=1e-4)


@pytest.mark.parametrize('province, start, asked, message', [
    ('quebec', 2022, 2022, '2022.*2023'),
    ('quebec', 2026, 2022, '2022.*2023'),
    ('ontario', 2024, 2024, 'ontario.*2024'),
    ('british-columbia', 2026, 2026, 'british-columbia'),
])
def test_a_missing_table_is_an_error(province, start, asked, message):
    schedule = TaxSchedule(province, start, frozen=False, indexation_rate=0.02)
    for lookup in (schedule.brackets, schedule.split):
        with pytest.raises(ValueError, match=message):
            lookup(asked)


def test_schedules_with_the_same_rate_share_one_provider():
    a = TaxSchedule('quebec', 2026, frozen=False, indexation_rate=0.025)
    b = TaxSchedule('ontario', 2025, frozen=True, indexation_rate=0.025)
    assert a.provider is b.provider
    assert a.provider.indexation_rate == 0.025


def test_a_changed_shared_rate_is_an_error():
    """Every run at 2.6% shares this provider: changing its rate would change their tables."""
    schedule = TaxSchedule('quebec', 2026, frozen=False, indexation_rate=0.026)
    provider = schedule.provider
    provider.indexation_rate = 0.05
    try:
        with pytest.raises(RuntimeError, match='0.026.*0.05'):
            schedule.brackets(2030)
    finally:
        provider.indexation_rate = 0.026
    assert schedule.provider.indexation_rate == 0.026


def test_many_rates_keep_only_the_last_eight(monkeypatch):
    """A Monte Carlo run draws a new inflation rate each time, thousands of times."""
    import tax_schedule
    monkeypatch.setattr(tax_schedule, '_providers', {})

    def provider(rate):
        return TaxSchedule('quebec', 2026, frozen=False, indexation_rate=rate).provider

    first = provider(0.010)
    for step in range(1, 30):
        provider(0.010 + step / 1000)
        assert provider(0.010) is first  # a rate still in use is not dropped
    assert len(tax_schedule._providers) == 8


def test_a_provider_with_incomplete_data_is_not_kept(monkeypatch):
    import tax_schedule

    class Incomplete(TaxDataProvider):
        def __init__(self):
            super().__init__()
            self._registration_complete = False

    monkeypatch.setattr(tax_schedule, '_providers', {})
    monkeypatch.setattr(tax_schedule, 'TaxDataProvider', Incomplete)
    schedule = TaxSchedule('quebec', 2026, frozen=False, indexation_rate=0.02)
    assert schedule.provider is not schedule.provider


def test_the_config_builds_it():
    config = SimulationConfig(province='ontario', start_year=2025, frozen_brackets=True,
                              inflation=0.03)
    assert config.tax_schedule == TaxSchedule('ontario', 2025, True, 0.03)
