#!/usr/bin/env python3
"""Tests for issue #514: an employment income that ended during the ``as_of``
calendar year, before ``as_of``, was dropped.

Year 0 of the projection is the whole ``as_of`` calendar year. Since #492 a job
that started that year is paid from its start date. A job that ended that year
is the mirror case: ``_is_active_employment`` reads it as inactive, so it was
left out of the base scalar, and no other reader took it. Its days of salary
vanished from year-0 taxable and earned income, silently.

The fix keeps such an income on the member as ``ended`` (the declared
annual rate and its ``[from, to)`` window), and the fold pays it for its days in
the year by day count. It stays out of the base scalar, so later years and the
retirement replacement target never see it.

All data is fabricated: round numbers, role-based ids (DP#4/DP#15).
"""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import contract_people
from member_income import _ended_employment_income_for_year, pay_by_state
from simulation_config import SimulationConfig
from test_issue_492_year0_proration import (
    AMOUNT, AS_OF, _config, _days_from, _days_in, _doc, _primary_member, _run,
)

OLD_RATE = 120_000.0
NEW_FROM = "2026-06-01"


def _rates(jobs):
    return [(job["amount"], job["from"], job["to"]) for job in jobs]


def _old_job(to: str, frm: str = "2020-01-01") -> dict:
    return {"id": "p1_old_job", "kind": "employment", "amount": OLD_RATE,
            "from": frm, "to": to, "employer_rrsp_match": None}


def _days(frm: str, to: str) -> int:
    return (date.fromisoformat(to) - date.fromisoformat(frm)).days


def _switcher(to: str = "2026-04-01", frm: str = "2020-01-01", time_step=None):
    """A member who left one job before ``as_of`` and started another."""
    doc = _doc(NEW_FROM, extra_incomes=[_old_job(to, frm)])
    if time_step is not None:
        doc["assumptions"]["time_step"] = time_step
    return _config(doc)


class TestTheEndedJobReachesTheEngine(unittest.TestCase):

    def test_the_member_carries_the_ended_income_outside_the_base(self):
        member = _primary_member(_switcher())
        self.assertEqual(member["gross_income"], AMOUNT)
        self.assertEqual(_rates(pay_by_state(member, 2026).ended),
                         [(OLD_RATE, "2020-01-01", "2026-04-01")])

    def test_year0_pays_each_job_for_its_own_days(self):
        expected = (OLD_RATE * _days("2026-01-01", "2026-04-01")
                    + AMOUNT * _days_from(NEW_FROM)) / _days_in()
        for time_step in ("yearly", "monthly"):
            with self.subTest(time_step=time_step):
                results = _run(_switcher(time_step=time_step))
                self.assertAlmostEqual(results[0].primary_income, expected, places=6)

    def test_an_ended_job_that_started_this_year_is_paid_from_its_start(self):
        results = _run(_switcher(frm="2026-02-01"))
        self.assertAlmostEqual(
            results[0].primary_income,
            (OLD_RATE * _days("2026-02-01", "2026-04-01")
             + AMOUNT * _days_from(NEW_FROM)) / _days_in(),
            places=6)

    def test_the_following_year_pays_only_the_current_job(self):
        cfg = _switcher()
        self.assertAlmostEqual(_run(cfg)[1].primary_income,
                               AMOUNT * (1 + cfg.salary_growth), places=6)

    def test_the_ended_job_raises_year0_tax(self):
        with_old = _run(_switcher())[0]
        without = _run(_config(_doc(NEW_FROM)))[0]
        self.assertGreater(with_old.primary_income - with_old.after_tax_income,
                           without.primary_income - without.after_tax_income)


class TestNothingToPayOutsideTheYear(unittest.TestCase):
    """A job that ended before the ``as_of`` year, or on its first day, has no
    day in year 0: the member doesn't carry it and the run is
    the one without that income."""

    def test_no_key_when_the_job_has_no_day_in_the_year(self):
        for to in ("2025-10-01", "2026-01-01"):
            with self.subTest(to=to):
                cfg = _switcher(to=to)
                self.assertEqual(pay_by_state(_primary_member(cfg), 2026).ended, [])
                self.assertAlmostEqual(
                    _run(cfg)[0].primary_income,
                    _run(_config(_doc(NEW_FROM)))[0].primary_income, places=6)


class TestEarnedIncomeAndRoom(unittest.TestCase):
    """The ended job's days are employment income, so they accrue RRSP room
    (ITA s.146(1)). Driven through the fold with the member shape the adapter
    produces."""

    def test_room_accrues_on_the_ended_days(self):
        from canada_state_accessors import adult_rrsp_slot
        from countries.canada.adapter import CanadaAdapter
        from simulation import FamilySimulation

        def room(ended):
            member = {"role": "primary", "birth_year": 1985, "gross_income": 0,
                      "rrsp_room_accumulated": 0, "tfsa_room_accumulated": 0}
            if ended is not None:
                member["incomes"] = [{**job, "kind": "employment", "at_snapshot": "ended",
                                      "paid": True} for job in ended]
            cfg = SimulationConfig(
                projection_years=1, salary_growth=0.0, house_value=0,
                mortgage_balance=0, margin_available=0, start_year=2026,
                savings_rate=0.0, family_members=[member])
            sim = FamilySimulation(cfg, adapter=CanadaAdapter(cfg))
            sim.run()
            return adult_rrsp_slot(sim._state.jurisdiction_state["canada"], 0)[1]

        self.assertAlmostEqual(room(None), 0.0)
        self.assertAlmostEqual(
            room([{"amount": 50_000, "from": "2020-01-01", "to": "2026-07-01"}]),
            0.18 * 50_000 * _days("2026-01-01", "2026-07-01") / _days_in())


class TestEndedIncomeHelpers(unittest.TestCase):
    """Unit coverage of the two pure functions (DP#11)."""

    def test_selects_employment_that_ended_in_the_as_of_year_before_as_of(self):
        person = {"incomes": [
            {"id": "active", "kind": "employment", "amount": 90_000,
             "from": "2015-01-01", "to": None},
            {"id": "ended", "kind": "employment", "amount": 15_000,
             "from": "2026-02-01", "to": "2026-06-01"},
            {"id": "ended_last_year", "kind": "employment", "amount": 15_000,
             "from": "2024-02-01", "to": "2025-06-01"},
            {"id": "ended_jan1", "kind": "employment", "amount": 15_000,
             "from": "2024-02-01", "to": "2026-01-01"},
            {"id": "ends_later", "kind": "employment", "amount": 15_000,
             "from": "2024-02-01", "to": "2026-12-01"},
            {"id": "self", "kind": "self_employment", "amount": 20_000,
             "from": "2026-01-01", "to": "2026-05-01"},
        ]}
        self.assertEqual(
            _rates(pay_by_state(
                {"incomes": contract_people._income_streams(person, AS_OF)}, 2026).ended),
            [(15_000, "2026-02-01", "2026-06-01")])

    def test_pays_the_overlap_with_the_year_by_day_count(self):
        ended = [{"amount": 36_500, "from": "2025-12-01", "to": "2026-01-11"}]
        self.assertAlmostEqual(_ended_employment_income_for_year(ended, 2026), 1_000.0)
        self.assertAlmostEqual(_ended_employment_income_for_year(ended, 2025),
                               36_500 * 31 / 365)
        self.assertEqual(_ended_employment_income_for_year(ended, 2027), 0.0)
        self.assertEqual(_ended_employment_income_for_year(None, 2026), 0.0)


if __name__ == "__main__":
    unittest.main()
