#!/usr/bin/env python3
"""Issue #330: Move CPP constants to TaxDataProvider (DP#12/DP#20).

Tests that year-versioned getters work correctly for CPP_MAX_PENSIONABLE
and CPP_MAX_BENEFIT_65. The GIS has its own module since #327.

Run: uv run pytest tests/test_dp12_dp20_issue_330.py -v
"""

import unittest


class TestGetCppMaxPensionable(unittest.TestCase):
    """DP#12/DP#20 (issue #330): get_cpp_max_pensionable year-versioned lookup."""

    def test_year_in_cpp_oas_dict_returns_dict_value(self):
        from countries.canada.retirement import get_cpp_max_pensionable
        # 2026 is in CPP_OAS_BY_YEAR
        self.assertEqual(get_cpp_max_pensionable(2026), 74600)

    def test_year_not_in_dict_returns_tax_provider_or_default(self):
        from countries.canada.retirement import get_cpp_max_pensionable
        # 2030 is not in CPP_OAS_BY_YEAR, but TaxDataProvider may project
        val = get_cpp_max_pensionable(2030)
        self.assertGreater(val, 0, "Should return positive value even for projected years")

    def test_none_returns_constant(self):
        from countries.canada.retirement import get_cpp_max_pensionable, CPP_MAX_PENSIONABLE
        self.assertEqual(get_cpp_max_pensionable(2026), CPP_MAX_PENSIONABLE)


class TestGetCppMaxBenefit65(unittest.TestCase):
    """DP#12/DP#20 (issue #330): get_cpp_max_benefit_65 year-versioned lookup."""

    def test_year_in_cpp_oas_dict_returns_dict_value(self):
        from countries.canada.retirement import get_cpp_max_benefit_65
        self.assertEqual(get_cpp_max_benefit_65(2026), 18092)

    def test_year_not_in_dict_returns_tax_provider_or_default(self):
        from countries.canada.retirement import get_cpp_max_benefit_65
        val = get_cpp_max_benefit_65(2030)
        self.assertGreater(val, 0, "Should return positive value even for projected years")

    def test_none_returns_constant(self):
        from countries.canada.retirement import get_cpp_max_benefit_65, CPP_MAX_BENEFIT_65
        self.assertEqual(get_cpp_max_benefit_65(2026), CPP_MAX_BENEFIT_65)


class TestCppBenefitUsesYearVersionedGetters(unittest.TestCase):
    """DP#12/DP#20 (issue #330): cpp_benefit uses year-versioned getters."""

    def test_cpp_benefit_2026_max(self):
        from countries.canada.retirement import cpp_benefit, CPP_MAX_BENEFIT_65
        benefit = cpp_benefit(start_age=65, year=2026)
        self.assertAlmostEqual(benefit, CPP_MAX_BENEFIT_65, places=0)

    def test_cpp_benefit_2023_smaller_than_2026(self):
        from countries.canada.retirement import cpp_benefit
        benefit_2023 = cpp_benefit(start_age=65, year=2023)
        benefit_2026 = cpp_benefit(start_age=65, year=2026)
        # 2023 max benefit should be less than 2026 (indexed)
        self.assertLess(benefit_2023, benefit_2026)


class TestTaxDataProviderCppGetters(unittest.TestCase):
    """DP#12/DP#20 (issue #330): TaxDataProvider has CPP getter methods."""

    def test_get_cpp_max_pensionable(self):
        from tax_data import TaxDataProvider
        provider = TaxDataProvider()
        val = provider.get_cpp_max_pensionable(2026)
        self.assertEqual(val, 74600)

    def test_get_cpp_max_benefit_65(self):
        from tax_data import TaxDataProvider
        provider = TaxDataProvider()
        val = provider.get_cpp_max_benefit_65(2026)
        self.assertEqual(val, 18092)


if __name__ == '__main__':
    unittest.main()
