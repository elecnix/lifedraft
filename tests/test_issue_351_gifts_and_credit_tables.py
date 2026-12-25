"""Issue #351: Quebec's tables for 2023 and 2024 had no top donation rate and no
threshold for it. The code read the two as 0.0, counted all income as above the
threshold, and gave no Quebec credit on gifts above the first 200.

The second test runs both credit rules and checks each table value they read, so a
year added later can't leave one at 0.0.
"""

import dataclasses

import pytest

from countries.canada.adapter import CanadaAdapter
from countries.canada.provinces.quebec.quebec_credits import (
    quebec_charitable_donation_credit,
)
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from simulation_rules import RULES  # importing it registers every rule
from tax_data import TaxDataProvider, TaxYearData


def _after_tax_income(year, pay, province='quebec', member=None, children=()):
    config = SimulationConfig.from_dict({
        'family': {'members': [
            {'role': 'primary', 'id': 'primary', 'birth_year': 1980, 'gross_income': pay,
             'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0, **(member or {})},
        ], 'children': list(children)},
        'assumptions': {'start_year': year, 'projection_years': 1},
        'tax': {'province': province},
        'household_budget': {'living_costs': 1_000},
    })
    return FamilySimulation(config, adapter=CanadaAdapter(config)).run()[0].after_tax_income


@pytest.mark.parametrize('year, income, quebec', [
    # Work chart 395: 20% of 200, 25.75% of the gift up to the income above the
    # threshold (119,910 in 2023, 126,000 in 2024), and 24% of the rest.
    (2023, 100_000, 40 + 4_800 * 0.24),
    (2023, 122_000, 40 + 2_090 * 0.2575 + 2_710 * 0.24),
    (2024, 100_000, 40 + 4_800 * 0.24),
    (2024, 130_000, 40 + 4_000 * 0.2575 + 800 * 0.24),
])
def test_a_gift_of_5000(year, income, quebec):
    assert quebec_charitable_donation_credit(5_000, income, year) == pytest.approx(quebec)
    # In both years, the federal credit is 15% of 200 and 29% of the rest. A Quebec
    # resident keeps 83.5% of it.
    federal = 0.835 * (200 * 0.15 + 4_800 * 0.29)
    gift = {'credits_by_year': {year: {'donations': 5_000}}}
    saved = _after_tax_income(year, income, member=gift) - _after_tax_income(year, income)
    assert saved == pytest.approx(quebec + federal, abs=0.01)


def _published_years(province):
    """``available_years`` also lists the federal years, which can start earlier."""
    provider = TaxDataProvider()

    def published(year):
        try:
            return provider.get_year_data(year, province=province).year == year
        except ValueError:
            return False
    return [year for year in provider.available_years(province=province) if published(year)]


def _values_read(monkeypatch, year, province):
    """Every table value that the two credit rules read, by field."""
    fields = {f.name for f in dataclasses.fields(TaxYearData)}
    read, active = {}, []
    lookup = TaxYearData.__getattribute__

    def recorded(self, name):
        value = lookup(self, name)
        if active and name in fields - {'year', 'province', 'country'}:
            read[f"{lookup(self, 'province')} {lookup(self, 'year')} {name}"] = value
        return value

    def watched(rule):
        def run(ws, ctx):
            active.append(rule)
            try:
                return rule(ws, ctx)
            finally:
                active.pop()
        return run

    member = {'tuition_by_year': {year: 4_000},
              'credits_by_year': {year: {'medical_expenses': 10_000, 'donations': 5_000}}}
    child = {'name': 'child_a', 'birth_year': year - 20, 'tuition_by_year': {year: 9_000},
             'tuition_transfer_to': 'primary'}
    with monkeypatch.context() as patch:
        patch.setattr(TaxYearData, '__getattribute__', recorded)
        for name in ('tuition_credit', 'credits'):
            patch.setitem(RULES, name, watched(RULES[name]))
        for pay in (100_000, 400_000):  # below and above the top donation thresholds
            _after_tax_income(year, pay, province, member, [child])
    return read


@pytest.mark.parametrize('province', ['quebec', 'ontario'])
def test_no_table_value_of_the_credit_rules_is_missing(monkeypatch, province):
    years = _published_years(province)
    assert {2025, 2026} <= set(years)
    for year in years:
        read = _values_read(monkeypatch, year, province)
        assert f'federal {year} federal_brackets' in read
        if province == 'quebec':
            assert f'quebec {year} qc_charitable_donation_top_threshold' in read
        missing = sorted(field for field, value in read.items() if not value)
        assert missing == [], f'{province} {year}: add these values to the tables'
