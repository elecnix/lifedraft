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
from year_result import YearResult

YEARS = 11


def _tax_on_the_gain(gain, **settings):
    """What a gain in a taxable account takes off the score of an 11-year projection."""
    cfg = objective_cfg(SimulationConfig(
        projection_years=YEARS, start_year=2026, family_members=[
            {"role": "primary", "id": "primary", "gross_income": 0, "birth_year": 1960,
             "cpp_monthly_estimated": 1_200}], **settings))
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
    ({"inflation": 0.03}, 0.03), ({"inflation": 0.02, "dollar_basis": "real"}, 0.0)])
def test_the_last_years_brackets_follow_the_households_own_inflation(settings, growth):
    _, cfg, results = _tax_on_the_gain(0, **settings)
    assert _terminal_brackets(results, cfg)[0]["max"] == pytest.approx(
        54_345 * (1 + growth) ** 10, abs=1)
