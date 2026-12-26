"""Issue #649: the score taxes the last year's gain at that year's tables.

The gain is in dollars of the last year, while the pensions under it and the tax
brackets were those of the first year, so the gain was pushed into brackets that it
wouldn't reach. The estate part of the score already used the last year's brackets, but
always at 2% of inflation, whatever the household declares.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from objective import _terminal_brackets, compute_net_benefit, objective_cfg
from simulation_config import SimulationConfig
from tax_data import default_tax_provider
from year_result import YearResult

YEARS = 11


def _tax_on_the_gain(gain, **settings):
    """What a gain in a taxable account takes off the score of an 11-year projection."""
    basis = settings.pop("dollar_basis", "nominal")
    pension = settings.pop("pension", {})
    declared = SimulationConfig(
        projection_years=YEARS, start_year=2026, family_members=[
            {"role": "primary", "id": "primary", "gross_income": 0, "birth_year": 1960,
             "cpp_monthly_estimated": 1_200, "cpp_start_age": 65, **pension}], **settings).to_dict()
    declared["assumptions"]["dollar_basis"] = basis
    cfg = objective_cfg(SimulationConfig.from_dict(declared))
    earlier = [YearResult(year=i + 1) for i in range(YEARS - 1)]

    def score(cost):
        return compute_net_benefit(earlier + [YearResult(
            year=YEARS, total_assets=200_000, non_reg_balance=200_000,
            non_reg_acb=cost)], cfg)
    return score(200_000) - score(200_000 - gain), cfg, earlier + [earlier[-1]]


def test_the_gain_is_priced_on_the_last_years_benefits_and_brackets():
    """CPP of 14,400 and OAS of 8,908 have become 28,412 after ten years at 2%. Half of
    a 70,000 gain makes 63,412, still in the first bracket of 2036, which ends at about
    66,000. On the first year's figures it was 58,308, past the end of the first bracket
    of 2026, 54,345."""
    tax, cfg, results = _tax_on_the_gain(70_000, inflation=0.02)
    first = _terminal_brackets(results, cfg)[0]
    income = (14_400 + 8_908) * 1.02 ** 10 + 35_000
    assert income == pytest.approx(63_412, abs=1)
    assert income < first["max"]
    assert first["max"] == pytest.approx(54_345 * 1.02 ** 10, abs=1)
    assert tax == pytest.approx(35_000 * first["rate"], abs=0.01)


@pytest.mark.parametrize("settings, growth", [
    ({"inflation": 0.04}, 0.04), ({"inflation": 0.02, "dollar_basis": "real"}, 0.0)])
def test_the_last_years_brackets_follow_the_households_own_inflation(settings, growth):
    _, cfg, results = _tax_on_the_gain(0, **settings)
    assert _terminal_brackets(results, cfg)[0]["max"] == pytest.approx(
        54_345 * (1 + growth) ** 10, abs=1)


def test_frozen_brackets_are_frozen_in_the_score_too():
    """The projection taxed every year on the first year's brackets, and the score then
    taxed what is left on brackets that had risen until the last one."""
    tax, cfg, results = _tax_on_the_gain(70_000, inflation=0.04, frozen_brackets=True)
    first, second = _terminal_brackets(results, cfg)[:2]
    assert first["max"] == 54_345
    # The benefits still grow: 34,502 of pensions and 35,000 of gain are past both.
    income = (14_400 + 8_908) * 1.04 ** 10 + 35_000
    assert second["max"] < income
    assert tax == pytest.approx(35_000 * _terminal_brackets(results, cfg)[2]["rate"], abs=0.01)


def test_frozen_brackets_in_the_score_are_those_of_the_households_province():
    """An Ontario household isn't scored on Quebec's brackets when they are frozen."""
    tax, cfg, results = _tax_on_the_gain(
        70_000, inflation=0.04, frozen_brackets=True, province="ontario")
    ontario = default_tax_provider().get_combined_brackets(2026, "ontario")
    assert _terminal_brackets(results, cfg) == ontario
    income = (14_400 + 8_908) * 1.04 ** 10 + 35_000
    [rate] = [b["rate"] for b in ontario
              if b["min"] <= income and (income < b["max"] or not b["max"])]
    assert tax == pytest.approx(35_000 * rate, abs=0.01)


@pytest.mark.parametrize("indexed, income, bracket", [
    (True, 67_916, 1), (False, 64_412, 0)])
def test_an_employer_pension_under_the_gain_grows_only_when_it_is_indexed(
        indexed, income, bracket):
    """CPP and OAS are 28,412 after ten years, and half of a 40,000 gain is 20,000. A
    pension of 16,000 that was already paid in 2026 is 19,504 by then if it is indexed.
    The first bracket of 2036 ends at about 66,245, between the two incomes."""
    tax, cfg, results = _tax_on_the_gain(40_000, inflation=0.02, pension={
        "retirement_age": 65, "pension_income_annual": 16_000, "pension_indexed": indexed})
    brackets = _terminal_brackets(results, cfg)
    assert brackets[0]["max"] == pytest.approx(54_345 * 1.02 ** 10, abs=1)
    assert brackets[bracket]["min"] < income < brackets[bracket]["max"]
    assert tax == pytest.approx(20_000 * brackets[bracket]["rate"], abs=0.01)
