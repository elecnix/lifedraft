"""Unit tests for the CPP and QPP estimate (cpp_estimator.py, issues #365 and #621).

tests/test_issue_621_career_from_birth_date.py runs the same rules from a whole household
document. The amounts are worked out by hand; round numbers only (DP#15).
"""
import pytest

from countries.canada.cpp_estimator import (
    EarningsEntry, compute_benefit_estimate, years_without_declared_earnings,
)
from countries.canada.retirement import MemberRetirementData
from countries.canada.retirement_transition import cpp_from_estimate

BORN = '1960-12-15'     # 564 months, January 1979 to December 2025
AVERAGE_CEILING = 69_180 / 12


def entries(first, last, amount):
    return [EarningsEntry(year, amount) for year in range(first, last + 1)]


def estimate(earnings, plan='cpp', birth_date=BORN, price_year=2026):
    return compute_benefit_estimate(earnings, birth_date, plan, price_year)


def test_half_the_ceiling_every_year_gives_half_the_base_pension():
    from countries.canada.cpp_estimator import _ympe_for_year
    half = [EarningsEntry(y, _ympe_for_year(y) / 2) for y in range(1979, 2026)]
    assert estimate(half).base == pytest.approx(1_441.25 / 2, abs=0.005)


@pytest.mark.parametrize('plan, years_dropped', [('cpp', 8), ('qpp', 7)])
def test_the_lowest_months_are_left_out(plan, years_dropped):
    """Seven empty years disappear in both plans: 85 months in Quebec, 96 in the CPP."""
    career = entries(1979 + 7, 2025, 1e6)
    assert estimate(career, plan).base == 1_441.25
    # An eighth empty year fits in the CPP's 96 months, and leaves 11 of 479 in Quebec.
    career = entries(1979 + 8, 2025, 1e6)
    expected = 1_441.25 if years_dropped == 8 else 1_441.25 * 468 / 479
    assert estimate(career, plan).base == pytest.approx(expected, abs=0.005)


def test_nothing_is_left_out_of_the_additional_plans():
    """Only 2024 is worked: 12 months at the first ceiling and 4,700 of 68,500 above it."""
    only_2024 = estimate(entries(2024, 2024, 1e6))
    assert only_2024.first_additional == round(0.0833 * AVERAGE_CEILING * 12 / 480, 2)
    assert only_2024.second_additional == round(
        0.3333 * AVERAGE_CEILING * 12 / 480 * 4_700 / 68_500, 2)


def test_the_additional_plans_count_480_months_at_most():
    """Born in 2001, at the ceiling from 2020 to 2066: more than 40 years at the full rate."""
    career = estimate(entries(2020, 2066, 1e6), birth_date='2001-12-15')
    assert career.first_additional == round(0.0833 * AVERAGE_CEILING, 2)


def test_the_first_additional_plan_begins_in_2019_and_the_second_in_2024():
    assert estimate(entries(1979, 2018, 1e6)).first_additional == 0
    until_2023 = estimate(entries(1979, 2023, 1e6))
    assert until_2023.first_additional > 0
    assert until_2023.second_additional == 0


@pytest.mark.parametrize('earnings', [[], entries(1979, 2025, None), entries(1979, 2025, 0)])
def test_no_earnings_give_no_pension(earnings):
    assert estimate(earnings).monthly_at_65 == 0


@pytest.mark.parametrize('year, exemption', [
    (1966, 600), (1974, 700), (1975, 700), (1985, 2_300), (1997, 3_500), (2009, 3_500)])
@pytest.mark.parametrize('plan', ['cpp', 'qpp'])
def test_a_year_that_does_not_exceed_the_basic_exemption_counts_as_zero(plan, year, exemption):
    """The amounts are the CRA's "Basic exemption amount" column."""
    def pension(amount):
        return estimate(entries(year, year, amount), plan, birth_date='1945-12-15')

    assert pension(exemption).monthly_at_65 == 0
    above = pension(exemption + 100)
    assert above.base > 0       # and it counts from the first dollar
    kept = {'cpp': 540 - 92, 'qpp': 540 - 81}[plan]
    from countries.canada.cpp_estimator import _ympe_for_year
    assert above.base == pytest.approx(
        1_441.25 * 12 * (exemption + 100) / _ympe_for_year(year) / kept, abs=0.005)


def test_years_without_declared_earnings():
    declared = entries(1985, 1990, 50_000) + entries(1992, 1992, None) + entries(1995, 2030, 1)
    assert years_without_declared_earnings(declared, BORN, before_year=2026) == [
        [1979, 1984], [1991, 1991], [1993, 1994]]
    assert years_without_declared_earnings([], '1940-01-15', before_year=1968) == [[1966, 1967]]


@pytest.mark.parametrize('start_age, factor', [(60, 0.64), (65, 1), (70, 1.42)])
def test_the_start_age_adjusts_the_estimate_once(start_age, factor):
    """Issue #388: the estimate is at 65, and only cpp_from_estimate adjusts it."""
    at_65 = estimate(entries(1979, 2025, 50_000)).monthly_at_65
    member = MemberRetirementData.from_dict(
        {'birth_year': 1960, 'cpp_start_age': start_age, 'cpp_monthly_estimated': at_65})
    assert cpp_from_estimate(
        member.cpp_monthly_estimated, start_age, claim_age=start_age
    ) == pytest.approx(at_65 * 12 * factor)
