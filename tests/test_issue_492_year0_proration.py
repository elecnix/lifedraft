#!/usr/bin/env python3
"""Tests for issue #492: an employment income that started earlier in the
``as_of`` calendar year was paid for all of year 0.

``contract_people._active_employment_income`` folds every employment income
active at ``as_of`` into the member's undated ``gross_income`` scalar, and the
fold applies that scalar to every day of the calendar year no dated segment
covers. An income whose ``from`` fell in the ``as_of`` year, on or before
``as_of``, was therefore paid from January 1, while an income starting the day
after ``as_of`` took the dated-segment path (#653) and was prorated by day
count. One day's difference in ``from`` switched year 0 between a full-year
salary and a prorated one.

The fix keeps the ``from`` date of such an income on the member
(``pay_by_state(...).starts``), and the fold counts that part of the base salary only on
and after its start date. The scalar stays the annual rate, so later years,
the tax bands and the retirement replacement target still read the annual
figure, and nothing is prorated twice.

All data is fabricated: round numbers, role-based ids (DP#4/DP#15).
"""
import json
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import contract_people
import contract_schema
import input_contract as ic
from member_income import _income_components_for_year, pay_by_state
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from countries.canada.adapter import CanadaAdapter

AS_OF = "2026-07-12"
AMOUNT = 120_000.0


def _days_from(start: str, year: int = 2026) -> int:
    return (date(year + 1, 1, 1) - date.fromisoformat(start)).days


def _days_in(year: int = 2026) -> int:
    return (date(year + 1, 1, 1) - date(year, 1, 1)).days


def _doc(income_from: str, amount: float = AMOUNT, extra_incomes=()):
    """The shipped synthetic example trimmed to the primary couple. Only the
    primary's employment income is re-dated; decisions.income[] is cleared so
    the base income schedule is the only thing under test."""
    from test_input_contract import _two_generation_subset
    with open(contract_schema.EXAMPLE_PATH) as f:
        doc = _two_generation_subset(json.load(f))
    doc["as_of"] = AS_OF
    doc["decisions"]["income"] = []
    for p in doc["people"]:
        if p["id"] == "p1":
            inc = p["incomes"][0]
            inc["amount"] = amount
            inc["from"] = income_from
            inc["to"] = None
            p["incomes"] = [inc, *extra_incomes]
    contract_schema.validate_contract(doc)
    return doc


def _config(doc) -> SimulationConfig:
    return SimulationConfig.from_dict(ic.to_internal_config(doc))


def _primary_member(cfg: SimulationConfig):
    return next(m for m in cfg.family_members if m["role"] == "primary")


def _run(cfg: SimulationConfig):
    return FamilySimulation(cfg, adapter=CanadaAdapter(cfg)).run()


def _held(amount, **dates):
    """A job held on the snapshot date, as the loader writes it."""
    return {"id": "job", "kind": "employment", "amount": amount, "to": None,
            "at_snapshot": "held", "paid": True, **dates}


def _starts(member):
    return [(job["amount"], job["from"]) for job in pay_by_state(member, 2026).starts]



class TestAsOfBoundaryFromBothSides(unittest.TestCase):
    """The year-0 income is a day count from ``from`` whichever side of
    ``as_of`` the start date falls on: the day before, the day itself and the
    day after must differ by exactly one day of salary."""

    def test_year0_income_is_a_day_count_on_both_sides_of_as_of(self):
        for income_from in ("2026-03-01", "2026-07-11", AS_OF, "2026-07-13"):
            with self.subTest(income_from=income_from):
                results = _run(_config(_doc(income_from)))
                self.assertAlmostEqual(
                    results[0].primary_income,
                    AMOUNT * _days_from(income_from) / _days_in(),
                    places=6,
                    msg=f"an income starting {income_from} must be paid only "
                        f"from that date in 2026, not from January 1")

    def test_one_day_later_start_pays_one_day_less(self):
        on = _run(_config(_doc(AS_OF)))[0].primary_income
        after = _run(_config(_doc("2026-07-13")))[0].primary_income
        self.assertAlmostEqual(on - after, AMOUNT / _days_in(), places=6)


class TestNoDoubleProration(unittest.TestCase):
    """The ``amount`` is an annual rate (schema/defs/people.json). Only the
    fold prorates it, once, in the start year; the following years pay the
    full grown rate, and the member's scalar stays the annual rate."""

    def test_following_year_pays_the_full_annual_rate(self):
        cfg = _config(_doc("2026-03-01"))
        results = _run(cfg)
        self.assertAlmostEqual(
            results[1].primary_income, AMOUNT * (1 + cfg.salary_growth), places=6)

    def test_the_member_keeps_the_annual_rate_and_the_start_date(self):
        member = _primary_member(_config(_doc("2026-03-01")))
        self.assertEqual(member["gross_income"], AMOUNT)
        self.assertEqual(_starts(member), [(AMOUNT, "2026-03-01")])
        self.assertEqual(pay_by_state(member, 2026).replacing, [])


class TestIncomeThatStartedBeforeTheYearIsUnchanged(unittest.TestCase):
    """An income active since January 1 or earlier keeps the pre-#492 mapping:
    no start date to apply, a full year-0 salary."""

    def test_start_on_or_before_january_first_adds_no_start(self):
        for income_from in ("2015-01-01", "2026-01-01"):
            with self.subTest(income_from=income_from):
                cfg = _config(_doc(income_from))
                self.assertEqual(_starts(_primary_member(cfg)), [])
                self.assertAlmostEqual(_run(cfg)[0].primary_income, AMOUNT, places=6)


class TestTwoJobsOnlyTheNewOneIsProrated(unittest.TestCase):
    """A member with an old job and a second one that started this year: the
    old job is paid all year, the new one from its start date only."""

    def test_each_income_keeps_its_own_start(self):
        second = {"id": "p1_second_job", "kind": "employment", "amount": 30_000,
                  "from": "2026-05-01", "to": None, "employer_rrsp_match": None}
        cfg = _config(_doc("2015-01-01", amount=90_000.0, extra_incomes=[second]))
        member = _primary_member(cfg)
        self.assertEqual(member["gross_income"], 120_000.0)
        self.assertEqual(_starts(member), [(30_000, "2026-05-01")])
        self.assertAlmostEqual(
            _run(cfg)[0].primary_income,
            90_000.0 + 30_000.0 * _days_from("2026-05-01") / _days_in(),
            places=6)


class TestTaxBandsAreAnnual(unittest.TestCase):
    """The tax bands are annual and are not prorated: a member who earns the
    prorated amount in a part year owes the same tax as a member who earns
    that amount over a full year."""

    def test_part_year_earner_is_taxed_like_a_full_year_earner_of_the_same_total(self):
        part_year = _run(_config(_doc("2026-03-01")))[0]
        prorated = AMOUNT * _days_from("2026-03-01") / _days_in()
        full_year = _run(_config(_doc("2015-01-01", amount=prorated)))[0]
        self.assertAlmostEqual(part_year.primary_income, full_year.primary_income, places=6)
        self.assertAlmostEqual(part_year.after_tax_income, full_year.after_tax_income, places=6)


class TestRRSPRoomFollowsTheProratedEarnedIncome(unittest.TestCase):
    """RRSP room accrues on earned income (ITA s.146(1)). The year-0 room is
    18% of the prorated salary, not of the annual rate. Driven through the fold
    (FamilySimulation.run) with the member shape the adapter produces."""

    def _room_after_year0(self, income_starts):
        member = {"role": "primary", "birth_year": 1985, "gross_income": 50_000,
                  "rrsp_room_accumulated": 0, "tfsa_room_accumulated": 0}
        if income_starts is not None:
            member["incomes"] = [_held(**start) for start in income_starts]
        cfg = SimulationConfig(
            projection_years=1, salary_growth=0.0,
            house_value=0, mortgage_balance=0, margin_available=0,
            start_year=2026, savings_rate=0.0, family_members=[member])
        sim = FamilySimulation(cfg, adapter=CanadaAdapter(cfg))
        sim.run()
        from canada_state_accessors import adult_rrsp_slot
        return adult_rrsp_slot(sim._state.jurisdiction_state["canada"], 0)[1]

    def test_room_is_prorated_with_the_income(self):
        full = self._room_after_year0(None)
        part = self._room_after_year0([{"amount": 50_000, "from": "2026-07-01"}])
        self.assertAlmostEqual(full, 0.18 * 50_000)
        self.assertAlmostEqual(part, 0.18 * 50_000 * _days_from("2026-07-01") / _days_in())


class TestIncomeComponentsWithStarts(unittest.TestCase):
    """Unit coverage of the fold's income function (DP#11)."""

    def test_start_applies_only_to_days_no_segment_covers(self):
        # A dated EI segment covers January and February; the base salary
        # started on 2026-02-01, so it is paid from March 1 only.
        segments = [{"kind": "ei", "amount": 12_000,
                     "from": "2026-01-01", "to": "2026-03-01"}]
        starts = [{"amount": 60_000, "from": "2026-02-01"}]
        total, earned = _income_components_for_year(
            60_000, segments, 2026, 0.0, 0, base_starts=starts)
        ei_days = (date(2026, 3, 1) - date(2026, 1, 1)).days
        base_days = _days_from("2026-03-01")
        self.assertAlmostEqual(total, (12_000 * ei_days + 60_000 * base_days) / 365)
        self.assertAlmostEqual(earned, 60_000 * base_days / 365)

    def test_a_start_in_an_earlier_year_has_no_effect(self):
        total, _ = _income_components_for_year(
            60_000, None, 2027, 0.0, 1,
            base_starts=[{"amount": 60_000, "from": "2026-07-01"}])
        self.assertAlmostEqual(total, 60_000)

    def test_starts_larger_than_the_base_are_refused(self):
        with self.assertRaises(ValueError):
            _income_components_for_year(
                50_000, None, 2026, 0.0, 0,
                base_starts=[{"amount": 60_000, "from": "2026-07-01"}])


class TestStartDates(unittest.TestCase):
    """Unit coverage of the start dates that the fold reads."""

    def test_selects_active_employment_incomes_that_started_this_year(self):
        person = {"incomes": [
            {"id": "old", "kind": "employment", "amount": 90_000,
             "from": "2015-01-01", "to": None},
            {"id": "jan1", "kind": "employment", "amount": 10_000,
             "from": "2026-01-01", "to": None},
            {"id": "new", "kind": "employment", "amount": 30_000,
             "from": "2026-05-01", "to": None},
            {"id": "future", "kind": "employment", "amount": 40_000,
             "from": "2026-08-01", "to": None},
            {"id": "self", "kind": "self_employment", "amount": 20_000,
             "from": "2026-04-01", "to": None},
            {"id": "ended", "kind": "employment", "amount": 15_000,
             "from": "2026-02-01", "to": "2026-06-01"},
        ]}
        self.assertEqual(
            _starts({"incomes": contract_people._income_streams(person, AS_OF)}),
            [(30_000, "2026-05-01")])



# ─── The income-shock detector (#761) reads the same start dates ──────────

from member_income import _income_shock_active_for_year


def _shock_config(*, income_from, segment, time_step="yearly"):
    """A fabricated household whose 150,000 job started on ``income_from``
    in 2026, with one dated override segment and a 25% discretionary split,
    so a detected shock shows as ``solvency_discretionary_compressed``."""
    return SimulationConfig(
        projection_years=2, house_value=800_000, mortgage_balance=300_000,
        mortgage_rate=0.05, amortization_years=25, margin_available=0,
        savings_rate=0.0, living_costs=54_000, discretionary_fraction=0.25,
        start_year=2026, time_step=time_step,
        family_members=[
            {"role": "primary", "birth_year": 1985, "gross_income": 150_000,
             "rrsp_room_accumulated": 0, "tfsa_room_accumulated": 0,
             "incomes": [_held(**{"amount": 150_000, "from": income_from})],
             "income_overrides": [segment]},
        ],
    )


def _fold_income(segments, starts, year=2026, index=0):
    return _income_components_for_year(
        150_000, segments, year, 0.0, index, base_starts=starts)[0]


class TestShockDetectorUsesTheStartDate(unittest.TestCase):
    """#761 defines a shock as an override that pays LESS than the
    no-override baseline. For an income that started this year that baseline
    is the prorated salary the fold pays without segments, so the detector
    must read the start date on both sides of its comparison."""

    STARTS_JUL = [{"amount": 150_000, "from": "2026-07-01"}]
    EI_BEFORE_START = {"kind": "ei", "amount": 20_000,
                       "from": "2026-01-01", "to": "2026-04-01"}

    def test_ei_paid_before_the_job_started_is_not_a_shock(self):
        # Without the start date the detector compared 20,000 x 90/365 +
        # 150,000 x 275/365 with a full 150,000 and called it a shock. The
        # fold pays 150,000 x 184/365 without the segment and more with it,
        # so the override ADDS income: no shock.
        self.assertGreater(_fold_income([self.EI_BEFORE_START], self.STARTS_JUL),
                           _fold_income(None, self.STARTS_JUL))
        self.assertFalse(_income_shock_active_for_year(
            150_000, [self.EI_BEFORE_START], 2026, 0.0, 0,
            base_starts=self.STARTS_JUL))

    def test_ei_after_the_start_is_still_a_shock(self):
        ei_after = {"kind": "ei", "amount": 20_000,
                    "from": "2026-09-01", "to": "2027-01-01"}
        self.assertTrue(_income_shock_active_for_year(
            150_000, [ei_after], 2026, 0.0, 0, base_starts=self.STARTS_JUL))

    def test_review_case_raise_before_the_start_is_not_a_shock(self):
        # The case raised in review: a 100,000 job from 2026-12-01 and a
        # 100,000 override over January-June. Without the segment the fold
        # pays 100,000 x 31/365 (8,493); with it, 100,000 x (181 + 31)/365.
        # The override raises the year's income, so it is not a shock.
        starts = [{"amount": 100_000, "from": "2026-12-01"}]
        raise_ = {"kind": "employment", "amount": 100_000,
                  "from": "2026-01-01", "to": "2026-07-01"}
        without = _income_components_for_year(
            100_000, None, 2026, 0.0, 0, base_starts=starts)[0]
        with_ = _income_components_for_year(
            100_000, [raise_], 2026, 0.0, 0, base_starts=starts)[0]
        self.assertAlmostEqual(without, 100_000 * 31 / 365)
        self.assertAlmostEqual(with_, 100_000 * (181 + 31) / 365)
        self.assertFalse(_income_shock_active_for_year(
            100_000, [raise_], 2026, 0.0, 0, base_starts=starts))

    def test_detector_agrees_with_the_fold(self):
        # The detector and the fold must never disagree: a shock is exactly
        # "the fold pays less with the segments than without them".
        cases = [
            ("2026-07-01", self.EI_BEFORE_START),
            ("2026-07-01", {"kind": "ei", "amount": 20_000,
                            "from": "2026-09-01", "to": "2027-01-01"}),
            ("2026-03-01", {"kind": "employment", "amount": 200_000,
                            "from": "2026-06-01", "to": None}),
            ("2026-03-01", {"kind": "ei", "amount": 20_000,
                            "from": "2026-01-01", "to": "2026-06-01"}),
        ]
        for income_from, seg in cases:
            with self.subTest(income_from=income_from, seg=seg):
                starts = [{"amount": 150_000, "from": income_from}]
                self.assertEqual(
                    _income_shock_active_for_year(
                        150_000, [seg], 2026, 0.0, 0, base_starts=starts),
                    _fold_income([seg], starts) < _fold_income(None, starts) - 1e-6)


class TestEngineThreadsStartsToTheShockDetector(unittest.TestCase):
    """Both folds (yearly and monthly) hand the start date to the
    detector, so the compression follows the prorated baseline."""

    def test_no_compression_for_ei_before_the_start(self):
        for time_step in ("yearly", "monthly"):
            with self.subTest(time_step=time_step):
                cfg = _shock_config(
                    income_from="2026-07-01", time_step=time_step,
                    segment={"kind": "ei", "amount": 20_000,
                             "from": "2026-01-01", "to": "2026-04-01"})
                results = _run(cfg)
                self.assertEqual(results[0].solvency_discretionary_compressed, 0.0)

    def test_compression_for_ei_after_the_start(self):
        cfg = _shock_config(
            income_from="2026-03-01",
            segment={"kind": "ei", "amount": 20_000,
                     "from": "2026-09-01", "to": "2027-01-01"})
        results = _run(cfg)
        self.assertAlmostEqual(results[0].solvency_discretionary_compressed,
                               54_000 * 0.25)


if __name__ == "__main__":
    unittest.main()
