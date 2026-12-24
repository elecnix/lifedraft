"""Issue #427: pensions are estimated on the ceilings contributions are charged on.

The pension side projected its own ceilings. It started from 2022 and ignored
the newer published years, so 2027 came out at 71,654.84, below the published
74,600 of 2026. The second ceiling was that figure times 1.14, a factor with no
source. Both now come from the projection that contributions use, which starts
from the published 2027 ceilings of 76,700 and 87,400.

A projection may be wrong by a little. It may not fall below a year that is
already known, so two tests check that ceilings only rise.
"""

import pytest

import countries.canada.cpp_estimator as est
from countries.canada.retirement import CPP_OAS_BY_YEAR
from tax_data import default_tax_provider

PUBLISHED_YEARS = sorted(CPP_OAS_BY_YEAR)


class TestProjectionNeverRunsBackwardsPastAKnownYear:
    def test_the_first_projected_year_exceeds_the_last_published_one(self):
        last = PUBLISHED_YEARS[-1]
        projected = est._ympe_for_year(last + 1)
        assert projected > CPP_OAS_BY_YEAR[last]["cpp_max_pensionable"], (
            f"{last + 1} projected at {projected:.2f}, which is BELOW the "
            f"published {last} figure of "
            f"{CPP_OAS_BY_YEAR[last]['cpp_max_pensionable']:.2f}"
        )

    def test_monotonic_across_the_whole_projection_range(self):
        """Not just the first step: every projected year rises on its predecessor.

        A fix that special-cases 2027 would pass the first test and fail this.
        """
        last = PUBLISHED_YEARS[-1]
        previous = CPP_OAS_BY_YEAR[last]["cpp_max_pensionable"]
        for year in range(last + 1, last + 11):
            current = est._ympe_for_year(year)
            assert current > previous, (
                f"{year} ({current:.2f}) does not exceed {year - 1} ({previous:.2f})"
            )
            previous = current


class TestPensionsAndContributionsShareOneProjection:
    """A ceiling set too low makes a pension estimate too high.

    The pension side projected its own ceilings from 2027, below the ones
    contributions are charged on. Someone who earned less than the second
    ceiling, with counted years after 2026, was promised too much.
    """

    def test_a_70000_earner_is_estimated_on_the_published_2027_ceiling(self):
        """Hand-computed from the published ceilings and the 2026 maximum.

        Four years of 70,000 in a 40-year span with 6 years dropped, so 34
        retained. 2024 is above its ceiling of 68,500 and counts in full. The
        CRA ceilings for 2025 to 2027 are 71,300, 74,600 and 76,700:
        https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/payroll/payroll-deductions-contributions/canada-pension-plan-cpp/cpp-contribution-rates-maximums-exemptions.html
        """
        ratios = 1 + 70000 / 71300 + 70000 / 74600 + 70000 / 76700
        expected = ratios / 34 * 18092 / 12
        entries = [est.EarningsEntry(year=y, employment_income=70000)
                   for y in range(2024, 2028)]
        estimate = est.compute_benefit_estimate(entries, start_age=65)
        assert estimate.age_65_monthly == pytest.approx(expected, abs=0.005)
        assert estimate.age_65_monthly == 169.96

    def test_both_sides_use_the_same_ceilings_to_2060(self):
        provider = default_tax_provider()
        disagreements = []
        for year in range(2023, 2061):
            row = provider.get_year_data(year, "canada", "federal")
            pension = (est._ympe_for_year(year), est._yampe_for_year(year))
            contribution = (row.cpp_max_pensionable, row.cpp2_max_pensionable)
            if pension != contribution:
                disagreements.append((year, pension, contribution))
        assert disagreements == []

    def test_there_is_no_ceiling_before_the_plan_began(self):
        with pytest.raises(ValueError, match="No CPP ceiling for 1965"):
            est._ympe_for_year(1965)

    def test_earnings_before_the_plan_began_change_nothing(self):
        """The CPP began in 1966. Earlier years are not contributory years.

        The career has five years without earnings, which the dropout removes.
        Six extra years before 1966 must not lengthen the career or use up
        that dropout.
        """
        career = [est.EarningsEntry(year=y, employment_income=0 if y < 1971 else 5000)
                  for y in range(1966, 2010)]
        before = [est.EarningsEntry(year=y, employment_income=5000)
                  for y in range(1960, 1966)]
        assert est.compute_benefit_estimate(before + career) == (
            est.compute_benefit_estimate(career))
        assert est.compute_benefit_estimate(before) == est.CPPBenefitEstimate()
