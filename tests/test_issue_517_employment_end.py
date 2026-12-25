#!/usr/bin/env python3
"""Tests for issue #517: an employment income's ``to`` in a year after the
``as_of`` year was ignored, so the salary was paid until the retirement age
whatever end date the contract declared.

``contract_people._active_employment_income`` folds every employment income in
effect on ``as_of`` into the member's undated ``gross_income`` scalar, and the
fold paid that scalar on every year until ``retirement_age``. The income's
``to`` reached no reader after the ``as_of`` year. The fix is the mirror of
#492's start dates: ``pay_by_state(...).stops`` has the parts that end (the declared
annual rate and its ``to``), and the fold pays that part of the base only on
days before ``to``, in every year.

The second half is the sweep axis the question needs: ``retirement_age.<person>``
pins that person's retirement age to each swept value, and
``sweep.earliest_solvent`` reads off the earliest value from which every later
one stays solvent, with the after-tax estate there.

All data is fabricated: round numbers, role-based ids (DP#4/DP#15).
"""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import contract_people
import sweep
from member_income import (
    _income_components_for_year, _income_shock_active_for_year, pay_by_state,
)
from test_issue_492_year0_proration import AMOUNT, AS_OF, _config, _doc, _primary_member, _run

GROWTH = 0.02          # the example's assumptions.salary_growth
END = "2028-03-14"     # the primary's 48th birthday


def _ending(to, retirement_ages=None, income_from="2015-01-01"):
    doc = _doc(income_from)
    for p in doc["people"]:
        if p["id"] == "p1":
            p["incomes"][0]["to"] = to
    if retirement_ages is not None:
        doc["decisions"]["retirement_age"] = [
            c for c in doc["decisions"]["retirement_age"] if c["person"] != "p1"
        ] + [{"person": "p1", "candidate_ages": retirement_ages}]
    return doc


def _days(frm: str, to: str) -> int:
    return (date.fromisoformat(to) - date.fromisoformat(frm)).days


def _stops(member):
    return [(job["amount"], job["to"]) for job in pay_by_state(member, 2026).stops]



class TestTheEndDateReachesTheEngine(unittest.TestCase):

    def test_the_member_carries_the_end_of_its_base_income(self):
        member = _primary_member(_config(_ending(END)))
        self.assertEqual(member["gross_income"], AMOUNT)
        self.assertEqual(_stops(member), [(AMOUNT, END)])

    def test_no_key_without_an_end_date(self):
        self.assertEqual(_stops(_primary_member(_config(_ending(None)))), [])

    def test_selects_active_employment_with_an_end_date_only(self):
        person = {"incomes": [
            {"id": "open", "kind": "employment", "amount": 90_000, "from": "2015-01-01", "to": None},
            {"id": "ends", "kind": "employment", "amount": 15_000, "from": "2015-01-01", "to": "2031-01-01"},
            {"id": "ends_on_as_of", "kind": "employment", "amount": 5_000, "from": "2015-01-01", "to": AS_OF},
            {"id": "ended", "kind": "employment", "amount": 15_000, "from": "2015-01-01", "to": "2026-02-01"},
            {"id": "future", "kind": "employment", "amount": 15_000, "from": "2027-01-01", "to": "2031-01-01"},
            {"id": "rent", "kind": "rental", "amount": 15_000, "from": "2015-01-01", "to": "2031-01-01"},
        ]}
        self.assertEqual(
            _stops({"incomes": contract_people._income_streams(person, AS_OF)}),
            [(15_000, "2031-01-01"), (5_000, AS_OF)])


class TestTheFoldStopsPaying(unittest.TestCase):

    def test_salary_stops_on_the_end_date_in_both_folds(self):
        for time_step in ("yearly", "monthly"):
            with self.subTest(time_step=time_step):
                doc = _ending(END)
                doc["assumptions"]["time_step"] = time_step
                results = _run(_config(doc))
                self.assertAlmostEqual(results[1].primary_income, AMOUNT * (1 + GROWTH), places=6)
                self.assertAlmostEqual(
                    results[2].primary_income,
                    AMOUNT * (1 + GROWTH) ** 2 * _days("2028-01-01", END) / 366, places=6)
                self.assertEqual(results[3].primary_income, 0.0)
                self.assertEqual(results[10].primary_income, 0.0)

    def test_an_end_at_48_and_at_65_no_longer_give_the_same_estate(self):
        early = _run(_config(_ending(END, retirement_ages=[65])))[-1].total_assets
        late = _run(_config(_ending("2045-03-14", retirement_ages=[65])))[-1].total_assets
        self.assertLess(early, late)

    def test_an_end_after_the_retirement_age_changes_nothing(self):
        # Retirement at 60 (2040) stops the salary first; an end at 62 is moot.
        with_end = _run(_config(_ending("2042-03-14", retirement_ages=[60])))
        without = _run(_config(_ending(None, retirement_ages=[60])))
        self.assertEqual([r.primary_income for r in with_end],
                         [r.primary_income for r in without])

    def test_an_income_that_starts_and_ends_is_paid_between_the_two(self):
        results = _run(_config(_ending(END, income_from="2026-03-01")))
        self.assertAlmostEqual(results[0].primary_income,
                               AMOUNT * _days("2026-03-01", "2027-01-01") / 365, places=6)
        self.assertEqual(results[3].primary_income, 0.0)


class TestIncomeComponentsWithStops(unittest.TestCase):
    """Unit coverage of the pure function (DP#11)."""

    def test_pays_the_part_only_before_its_end_and_counts_it_as_earned(self):
        total, earned = _income_components_for_year(
            100_000, None, 2030, 0.0, 4,
            base_stops=[{"amount": 36_500, "to": "2030-01-11"}])
        self.assertAlmostEqual(total, 100_000 - 36_500 * (365 - 10) / 365)
        self.assertAlmostEqual(earned, total)

    def test_a_dated_segment_covers_days_the_stop_would_otherwise_cut(self):
        segments = [{"kind": "ei", "amount": 0.0, "from": "2030-07-01", "to": None}]
        total, _ = _income_components_for_year(
            100_000, segments, 2030, 0.0, 4,
            base_stops=[{"amount": 100_000, "to": "2030-04-01"}])
        self.assertAlmostEqual(total, 100_000 * 90 / 365)

    def test_stops_larger_than_the_base_are_refused(self):
        with self.assertRaises(ValueError):
            _income_components_for_year(
                100_000, None, 2030, 0.0, 4,
                base_stops=[{"amount": 150_000, "to": "2030-04-01"}])

    def test_an_end_is_not_a_shock(self):
        segments = [{"kind": "employment", "amount": 200_000, "from": "2029-01-01", "to": "2029-06-01"}]
        self.assertFalse(_income_shock_active_for_year(
            100_000, segments, 2030, 0.0, 4,
            base_stops=[{"amount": 100_000, "to": "2030-04-01"}]))


class TestRetirementAgeAxis(unittest.TestCase):

    def test_the_axis_pins_the_person_s_candidate_ages(self):
        doc = _ending(None, retirement_ages=[60, 62, 65])
        self.assertEqual(sweep._expand_axis(doc, "retirement_age.p1"),
                         [f"decisions.retirement_age.{len(doc['decisions']['retirement_age']) - 1}.candidate_ages"])
        self.assertEqual(sweep._axis_value("retirement_age.p1", 55), [55])
        self.assertEqual(sweep._axis_value("assumptions.savings_rate", 0.1), 0.1)

    def test_a_person_without_a_candidacy_is_refused(self):
        doc = _ending(None)
        doc["decisions"]["retirement_age"] = []
        with self.assertRaises(sweep.SweepPathError):
            sweep._expand_axis(doc, "retirement_age.p1")

    def test_a_fractional_age_is_refused(self):
        with self.assertRaises(sweep.SweepPathError):
            sweep._prepare_axis(_ending(None, retirement_ages=[60]), "retirement_age.p1", [55.5])

    def test_rows_report_each_age_and_its_estate(self):
        doc = _ending(None, retirement_ages=[60])
        rows = sweep.run_axis_sweep(doc, "retirement_age.p1", [48, 65])
        self.assertEqual([r["value"] for r in rows], [48, 65])
        self.assertTrue(all(r["plan_present"] for r in rows))
        self.assertLess(rows[0]["plan_after_tax_estate"], rows[1]["plan_after_tax_estate"])
        # The swept document is not mutated.
        self.assertEqual(doc["decisions"]["retirement_age"][-1]["candidate_ages"], [60])


def _r(value, ruined, engaged=True, estate=1_000.0):
    return {"value": value, "plan_solvency_engaged": engaged, "plan_ruined": ruined,
            "plan_after_tax_estate": estate}


class TestEarliestSolvent(unittest.TestCase):

    def test_the_earliest_value_from_which_every_later_one_is_solvent(self):
        rows = [_r(60, False, estate=3.0), _r(50, True), _r(55, False, estate=2.0)]
        self.assertEqual(sweep.earliest_solvent(rows, "plan"),
                         {"engaged": True, "value": 55, "after_tax_estate": 2.0})

    def test_a_solvent_value_below_a_ruined_one_is_not_the_frontier(self):
        rows = [_r(50, False), _r(55, True), _r(60, False, estate=5.0)]
        self.assertEqual(sweep.earliest_solvent(rows, "plan")["value"], 60)

    def test_none_when_the_last_value_is_ruined(self):
        rows = [_r(50, False), _r(55, True)]
        self.assertEqual(sweep.earliest_solvent(rows, "plan"),
                         {"engaged": True, "value": None, "after_tax_estate": None})

    def test_not_engaged_when_any_row_was_not_checked(self):
        rows = [_r(50, False), _r(55, False, engaged=False)]
        self.assertEqual(sweep.earliest_solvent(rows, "plan"),
                         {"engaged": False, "value": None, "after_tax_estate": None})

    def test_the_table_prints_the_frontier_for_a_retirement_axis(self):
        def both(value, ruined, estate=1_000.0):
            row = _r(value, ruined, estate=estate)
            row.update({k.replace("plan_", "winner_"): v for k, v in row.items()
                        if k.startswith("plan_")})
            return row
        text = sweep.format_frontier(
            "retirement_age.p1", [both(50, True), both(55, False, estate=2_000_000.0)])
        self.assertIn("plan: earliest solvent 55, after-tax estate $2,000,000", text)
        self.assertIn("winner: earliest solvent 55", text)

    def test_the_table_says_when_no_frontier_can_be_read(self):
        def both(value, ruined, engaged=True):
            row = _r(value, ruined, engaged=engaged)
            row.update({k.replace("plan_", "winner_"): v for k, v in row.items()
                        if k.startswith("plan_")})
            return row
        self.assertIn("ruined at the largest swept value",
                      sweep.format_frontier("retirement_age.p1", [both(50, False), both(55, True)]))
        self.assertIn("solvency not checked on every row",
                      sweep.format_frontier("retirement_age.p1", [both(50, False, engaged=False)]))
        report = {"retirement_age.p1": [dict(both(55, False), axis="retirement_age.p1")]}
        self.assertIn("earliest solvent 55", sweep.format_all(report))

if __name__ == "__main__":
    unittest.main()
