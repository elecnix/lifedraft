#!/usr/bin/env python3
"""Tests for issue #653: an employment income whose ``from`` date is after the
document's ``as_of`` was silently mapped to ``gross_income = 0.0``.

``_snapshot_pay`` sums only the incomes ACTIVE at ``as_of`` and
skips any income that starts later. That is correct for the flat base scalar
-- a not-yet-started job pays nothing on the snapshot date -- but the
projection begins at ``as_of`` and reaches that future start date within its
first year(s). Flattening the schedule to one scalar therefore read the
earner's salary as $0 for the WHOLE horizon: the marginal rate came out
roughly half, RRSP deductions looked worthless, and the ranked strategy
flipped -- all silently.

The fix models a future-dated employment income as a dated entry of
``member["incomes"]`` (the same machinery #674 added for job-loss scenarios), so
``member_income.member_year_income`` turns the income ON in the
calendar year it actually begins -- $0 before, the declared amount after --
instead of never.

All data is fabricated: round numbers, role-based ids (DP#4/DP#15).
"""
import copy
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import input_contract as ic
from member_income import member_year_income
from one_persons_pay import incomes_at
import contract_people
import contract_schema

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_example():
    with open(contract_schema.EXAMPLE_PATH) as f:
        return json.load(f)


def _single_earner_doc(income_from: str, amount: float = 200_000.0,
                       as_of: str = "2026-01-01"):
    """The shipped example trimmed to the primary couple, with the primary's
    ONE employment income re-dated. decisions.income[] is cleared so the only
    thing under test is how the BASE income schedule maps."""
    from test_input_contract import _two_generation_subset
    doc = _two_generation_subset(_load_example())
    doc["as_of"] = as_of
    doc["decisions"]["income"] = []
    for p in doc["people"]:
        if p["id"] == "p1":
            inc = p["incomes"][0]
            inc["amount"] = amount
            inc["from"] = income_from
            inc["to"] = None
    contract_schema.validate_contract(doc)
    return doc


def _primary_member(doc):
    cfg = ic.to_internal_config(doc)
    return next(m for m in cfg["family"]["members"] if m["role"] == "primary")


class TestFutureDatedIncomeReachesEngine(unittest.TestCase):
    def test_future_income_is_modelled_as_a_dated_segment(self):
        """A ``from`` strictly after ``as_of`` must not vanish: the member
        carries it with the date it starts."""
        member = _primary_member(_single_earner_doc("2029-01-01"))
        self.assertEqual(incomes_at(member, "later"), [(200_000.0, "2029-01-01", None)])

    def test_income_is_zero_before_and_full_after_the_start_year(self):
        """The engine's own income function must read $0 for the years before
        the job starts and the full amount for the start year onward -- the
        exact behaviour that was silently zeroed across the whole horizon."""
        member = _primary_member(_single_earner_doc("2029-01-01"))

        # start_year 2026 (as_of), 0% salary growth to isolate the schedule.
        years = [member_year_income(member, 2026 + n, 0.0, n) for n in range(5)]
        self.assertEqual([y.income for y in years], [0.0, 0.0, 0.0, 200_000.0, 200_000.0])
        self.assertEqual(years[3].earned, 200_000.0,
                         msg="employment income accrues RRSP room once it starts")


def _later(person):
    return [(i["id"], i["from"], i["amount"])
            for i in contract_people._income_streams(person, "2026-01-01")
            if i["at_snapshot"] == "later"]


class TestFutureIncomesHelper(unittest.TestCase):
    """Unit coverage of the incomes that start later, as the fold reads them (DP#11)."""

    def test_only_an_income_that_starts_later_is_marked_so(self):
        person = {"incomes": [
            {"id": "past", "kind": "employment", "amount": 90_000,
             "from": "2015-01-01", "to": None},
            {"id": "future_job", "kind": "employment", "amount": 200_000,
             "from": "2029-01-01", "to": None},
            {"id": "future_business", "kind": "self_employment", "amount": 50_000,
             "from": "2030-01-01", "to": None},
        ]}
        self.assertEqual(_later(person), [("future_job", "2029-01-01", 200_000),
                                          ("future_business", "2030-01-01", 50_000)])

    def test_no_incomes_yields_no_segments(self):
        self.assertEqual(_later({"incomes": []}), [])


class TestActiveIncomeIsUnchanged(unittest.TestCase):
    """DP#32 / golden invariant: a person whose income is ACTIVE at as_of is
    mapped exactly as before -- a flat base ``gross_income`` that
    nothing replaces. The fix is a strict no-op unless a future start date
    is declared."""

    def test_currently_active_income_has_no_segments(self):
        member = _primary_member(_single_earner_doc("2015-01-01"))
        self.assertEqual(member["gross_income"], 200_000.0)
        self.assertEqual(incomes_at(member, "later"), [])


if __name__ == "__main__":
    unittest.main()
