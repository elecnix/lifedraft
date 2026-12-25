#!/usr/bin/env python3
"""Issue #390: always-on CPP/QPP estimate from incomes + salary_growth.

When no Service Canada / Retraite Québec Statement is present, the contract
path derives an age-65 monthly estimate from earnings_history and the declared
jobs. A Statement always wins. Quebec residency selects the QPP. Issue #621
changed which years count and how the amount is worked out.

All test data is synthetic (DP#15).
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import input_contract as ic
from countries.canada.cpp_estimator import declared_earnings
from countries.canada.retirement_transition import member_retirement_income
from member_income import with_pension_estimates
from simulation_config import SimulationConfig
from test_input_contract import _load_example, _two_generation_subset


def _strip_statement(person: dict) -> None:
    person.pop("entitlements", None)
    benefits = person.get("benefits") or {}
    benefits.pop("cpp", None)
    if benefits:
        person["benefits"] = benefits
    else:
        person.pop("benefits", None)


def _primary(doc):
    """The first adult as their projection sees them, with their pension estimated."""
    legacy = ic.to_internal_config(doc)
    config = with_pension_estimates(SimulationConfig.from_dict(legacy))
    return config.member_by_role("primary"), legacy


class AlwaysOnFromIncomes(unittest.TestCase):
    """No Statement + employment incomes → non-zero cpp_monthly_estimated."""

    def test_incomes_alone_yield_estimate(self):
        doc = _two_generation_subset(_load_example())
        p1 = next(p for p in doc["people"] if p["id"] == "p1")
        _strip_statement(p1)
        p1.pop("earnings_history", None)
        self.assertTrue(any(i["kind"] == "employment" for i in p1["incomes"]))
        primary, _ = _primary(doc)
        self.assertGreater(primary["cpp_monthly_estimated"], 0)
        self.assertEqual(primary["cpp_benefit_source"], "estimated_from_incomes")
        self.assertEqual(primary.get("cpp_start_age"), 65)

    def test_salary_growth_changes_estimate(self):
        """Growth only moves the estimate when earnings sit below YMPE
        (above-YMPE careers are already ratio-capped)."""
        def _estimate(growth: float) -> float:
            doc = _two_generation_subset(_load_example())
            p1 = next(p for p in doc["people"] if p["id"] == "p1")
            _strip_statement(p1)
            p1.pop("earnings_history", None)
            # Below YMPE so future growth raises the average ratio.
            for inc in p1["incomes"]:
                if inc["kind"] == "employment":
                    inc["amount"] = 40_000
            doc["assumptions"]["salary_growth"] = growth
            primary, _ = _primary(doc)
            return primary["cpp_monthly_estimated"]

        low = _estimate(0.0)
        high = _estimate(0.05)
        self.assertGreater(high, low)

    def test_benefit_flows_at_claim_age(self):
        doc = _two_generation_subset(_load_example())
        p1 = next(p for p in doc["people"] if p["id"] == "p1")
        _strip_statement(p1)
        p1.pop("earnings_history", None)
        primary, _ = _primary(doc)
        # p1 born 1980; claim 65 => 2045.
        before = member_retirement_income(
            primary, 2043, oas_annual_max=8500, oas_clawback_threshold=90000)
        at_claim = member_retirement_income(
            primary, 2045, oas_annual_max=8500, oas_clawback_threshold=90000)
        self.assertEqual(before.cpp, 0.0)
        self.assertGreater(at_claim.cpp, 0.0)



class StatementStillWins(unittest.TestCase):
    def test_entitlements_ignore_incomes_estimate(self):
        doc = _two_generation_subset(_load_example())
        p1 = next(p for p in doc["people"] if p["id"] == "p1")
        p1.pop("earnings_history", None)
        p1["entitlements"] = {
            "cpp": {"estimated_monthly_at_65": 1111,
                    "as_of": "2026-01-01", "claim_age": 65},
        }
        primary, _ = _primary(doc)
        self.assertEqual(primary["cpp_monthly_estimated"], 1111)
        self.assertEqual(primary["cpp_benefit_source"], "statement")


class QuebecPlanSelection(unittest.TestCase):
    """QC residency uses QPP max-benefit table; YMPE stays CPP-centric."""

    def test_contract_path_selects_qpp_for_quebec_residency(self):
        doc = _two_generation_subset(_load_example())
        p1 = next(p for p in doc["people"] if p["id"] == "p1")
        _strip_statement(p1)
        p1.pop("earnings_history", None)
        self.assertEqual(p1["residency"]["province"], "quebec")
        primary_qc, _ = _primary(doc)

        p1["residency"] = {"province": "ontario", "since": "1980-03-14"}
        primary_on, _ = _primary(doc)
        # Same earnings; Quebec leaves out 15% of the months, the CPP 17%.
        self.assertNotEqual(
            primary_qc["cpp_monthly_estimated"],
            primary_on["cpp_monthly_estimated"],
        )
        self.assertEqual(primary_qc["cpp_benefit_source"], "estimated_from_incomes")


class ConcurrentPensionableIncomes(unittest.TestCase):
    """A household can EARN two kinds of pensionable income at once.

    The overlay used to keep the FIRST income it saw for a year and discard the
    rest (``setdefault``), while the projection path summed -- so one household
    got two different answers inside a single series, and the discarded income
    vanished with no trace. That is the AGENTS.md trap ("returning the first
    match ... silently drops the rest") applied to a government entitlement:
    employment + self-employment understated the CPP estimate.
    """

    @staticmethod
    def _two_incomes():
        return [
            {"id": "emp", "kind": "employment", "amount": 35_000,
             "from": "2018-01-01", "to": None},
            {"id": "self", "kind": "self_employment", "amount": 25_000,
             "from": "2018-01-01", "to": None},
        ]

    def test_two_incomes_in_the_same_year_are_summed_not_dropped(self):
        by_year = {e.year: e.employment_income
                   for e in declared_earnings(None, self._two_incomes(), 2026)}
        self.assertEqual(by_year[2018], 60_000)

    def test_the_estimate_rises_when_the_second_income_is_counted(self):
        """Relational, not a snapshot: the summed series cannot price the same
        as the dropped one."""
        def pension(incomes):
            doc = _two_generation_subset(_load_example())
            doc["decisions"]["income"] = []
            next(p for p in doc["people"] if p["id"] == "p1")["incomes"] = incomes
            return _primary(doc)[0]["cpp_monthly_estimated"]
        self.assertGreater(pension(self._two_incomes()), pension(self._two_incomes()[:1]))


class DeclaredEarnings(unittest.TestCase):
    def test_a_null_year_counts_as_zero(self):
        entries = declared_earnings(
            [{"year": 2010, "employment_income": None},
             {"year": 2011, "employment_income": 50_000}], None, 2026)
        self.assertEqual([(e.year, e.employment_income) for e in entries],
                         [(2010, 0.0), (2011, 50_000)])

    def test_a_declared_year_wins_over_a_job(self):
        """Even a declared year that is still to come."""
        entries = declared_earnings(
            [{"year": 2019, "employment_income": 100_000},
             {"year": 2028, "employment_income": 12_000}], self._job(), 2026)
        by_year = {e.year: e.employment_income for e in entries}
        self.assertEqual([by_year[2018], by_year[2019], by_year[2028]],
                         [35_000, 100_000, 12_000])

    def test_a_job_counts_only_before_the_projection(self):
        """The projection pays 2026 and the years after it."""
        self.assertEqual([e.year for e in declared_earnings(None, self._job(), 2026)],
                         list(range(2018, 2026)))

    @staticmethod
    def _job():
        return [{"kind": "employment", "amount": 35_000, "from": "2018-01-01", "to": None}]


class MissingResidencyRefuses(unittest.TestCase):
    def test_estimate_without_residency_raises(self):
        from contract_people import _map_member
        from contract_errors import ContractAdaptationError
        doc = _two_generation_subset(_load_example())
        p1 = next(p for p in doc["people"] if p["id"] == "p1")
        p1.pop("entitlements", None)
        p1.pop("benefits", None)
        p1.pop("earnings_history", None)
        p1["residency"] = None
        with self.assertRaises(ContractAdaptationError) as ctx:
            _map_member(doc, "p1", "primary", {})
        self.assertIn("residency.province", str(ctx.exception))


class HistoryPlusGrowth(unittest.TestCase):
    def test_history_source_provenance(self):
        doc = _two_generation_subset(_load_example())
        p1 = next(p for p in doc["people"] if p["id"] == "p1")
        _strip_statement(p1)
        p1["earnings_history"] = [
            {"year": 1990 + i, "employment_income": 100_000} for i in range(35)
        ]
        primary, _ = _primary(doc)
        self.assertGreater(primary["cpp_monthly_estimated"], 0)
        self.assertEqual(
            primary["cpp_benefit_source"], "estimated_from_earnings_history",
        )
        # Declared history length preserved (extension is ephemeral).
        self.assertEqual(len(primary["earnings_history"]), 35)


if __name__ == "__main__":
    unittest.main()
