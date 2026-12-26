#!/usr/bin/env python3
"""Tests for issue #516: a long-term disability event, its coverage, and a
sweep over when it starts and how long it lasts.

A disability is declared in two places, because they are two kinds of fact:

* the COVERAGE is a fact about an employment income -- the group plan that
  comes with the job: ``people[].incomes[].disability_coverage`` (waiting
  period, monthly cap, replacement rate, whether the benefit is taxable, who
  pays the premium). ``null`` says the job has no such coverage;
* the EVENT is a hypothesis the household wants to test --
  ``decisions.disability``: whose, at what age, for how long, and an optional
  partial return to work at a reduced salary.

The adapter turns the event into the dated income segments the engine already
folds (#674): no pay over the waiting period, the capped benefit until the
event ends, the reduced salary over the partial return, then the base salary
again. Solvency, drawdown and runway read those segments unchanged.

All data is fabricated: round numbers, role-based ids (DP#4/DP#15).
"""
import copy
import json
import os
import sys
import unittest
import unittest.mock
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import contract_schema
import input_contract as ic
from contract_disability import disability_start, add_months
from contract_errors import ContractAdaptationError
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation, _income_components_for_year
from simulation_config import SimulationConfig

BIRTH = "1980-03-14"          # the example's primary
AS_OF = "2026-07-12"          # the example's as_of
SALARY = 120_000.0
GROWTH = 0.02


def _coverage(**over):
    cov = {"waiting_period_days": 120, "monthly_cap": 5_000.0,
           "replacement_rate": 0.6, "taxable": True, "premium_payer": "employer"}
    cov.update(over)
    return cov


def _event(**over):
    ev = {"person": "p1", "start_age": 50, "duration_months": 24,
          "partial_return": None}
    ev.update(over)
    return ev


def _doc(coverage=..., event=..., spouse_coverage=None):
    """The shipped synthetic example trimmed to the primary couple, with the
    income scenarios cleared so the disability is the only dated schedule."""
    from test_input_contract import _two_generation_subset
    with open(contract_schema.EXAMPLE_PATH) as f:
        doc = _two_generation_subset(json.load(f))
    doc["decisions"]["income"] = []
    doc["assumptions"]["salary_growth"] = GROWTH
    for p in doc["people"]:
        if p["id"] == "p1":
            p["incomes"][0]["amount"] = SALARY
            if coverage is not ...:
                p["incomes"][0]["disability_coverage"] = coverage
        if p["id"] == "p2":
            p["incomes"][0]["disability_coverage"] = spouse_coverage
    if event is not ...:
        doc["decisions"]["disability"] = event
    contract_schema.validate_contract(doc)
    return doc


def _internal(doc):
    return ic.to_internal_config(doc)


def _primary(internal):
    return next(m for m in internal["family"]["members"] if m["role"] == "primary")


def _run(doc):
    cfg = SimulationConfig.from_dict(_internal(doc))
    # Issue #576: disability-runway fixtures isolate the runway, not the RESP.
    with unittest.mock.patch(
            'rules_registered_plans._reinvest_study_withdrawals'):
        return FamilySimulation(cfg, adapter=CanadaAdapter(cfg)).run()


def _salary_in(year):
    return SALARY * (1 + GROWTH) ** (year - 2026)


START = date(2030, 3, 14)                 # age 50
END = date(2032, 3, 14)                   # + 24 months
BENEFIT_FROM = date(2030, 7, 12)          # + 120 days


class TestDates(unittest.TestCase):

    def test_start_is_the_birthday_at_that_age(self):
        self.assertEqual(disability_start(BIRTH, 50), START)

    def test_a_leap_day_birthday_starts_on_february_28(self):
        self.assertEqual(disability_start("1980-02-29", 47), date(2027, 2, 28))

    def test_add_months_clamps_to_the_end_of_the_month(self):
        self.assertEqual(add_months(date(2030, 1, 31), 1), date(2030, 2, 28))
        self.assertEqual(add_months(date(2030, 3, 14), 24), END)


class TestTheEventBecomesDatedSegments(unittest.TestCase):

    def test_no_event_adds_nothing(self):
        member = _primary(_internal(_doc(coverage=_coverage(), event=None)))
        self.assertNotIn("income_segments", member)
        member = _primary(_internal(_doc(coverage=_coverage())))
        self.assertNotIn("income_segments", member)

    def test_waiting_period_then_capped_benefit(self):
        member = _primary(_internal(_doc(coverage=_coverage(), event=_event())))
        benefit = min(0.6 * _salary_in(2030), 5_000.0 * 12)
        self.assertEqual(member["income_segments"], [
            {"kind": "other", "amount": 0.0, "from": START.isoformat(),
             "to": BENEFIT_FROM.isoformat(), "taxable": True},
            {"kind": "other", "amount": benefit, "from": BENEFIT_FROM.isoformat(),
             "to": END.isoformat(), "taxable": True},
        ])

    def test_the_cap_binds_a_high_salary_and_not_a_low_one(self):
        high = _primary(_internal(_doc(coverage=_coverage(), event=_event())))
        low = _primary(_internal(_doc(
            coverage=_coverage(monthly_cap=50_000.0), event=_event())))
        self.assertEqual(high["income_segments"][1]["amount"], 60_000.0)
        self.assertAlmostEqual(low["income_segments"][1]["amount"],
                               0.6 * _salary_in(2030))

    def test_no_coverage_pays_nothing_for_the_whole_event(self):
        member = _primary(_internal(_doc(coverage=None, event=_event())))
        self.assertEqual(member["income_segments"], [
            {"kind": "other", "amount": 0.0, "from": START.isoformat(),
             "to": END.isoformat(), "taxable": True}])

    def test_a_waiting_period_longer_than_the_event_pays_nothing(self):
        member = _primary(_internal(_doc(
            coverage=_coverage(waiting_period_days=1_000), event=_event())))
        self.assertEqual(len(member["income_segments"]), 1)
        self.assertEqual(member["income_segments"][0]["amount"], 0.0)

    def test_employee_paid_premium_makes_the_benefit_tax_free(self):
        member = _primary(_internal(_doc(
            coverage=_coverage(taxable=False, premium_payer="employee"),
            event=_event())))
        self.assertIs(member["income_segments"][1]["taxable"], False)

    def test_partial_return_at_a_reduced_salary_then_the_base(self):
        member = _primary(_internal(_doc(
            coverage=_coverage(),
            event=_event(partial_return={"salary_fraction": 0.5, "months": 6}))))
        last = member["income_segments"][-1]
        self.assertEqual(last, {
            "kind": "employment", "amount": 0.5 * _salary_in(2032),
            "from": END.isoformat(), "to": date(2032, 9, 14).isoformat(),
            "taxable": True})


class TestLoudRefusals(unittest.TestCase):

    def _refused(self, doc, needle):
        with self.assertRaises(ContractAdaptationError) as ctx:
            _internal(doc)
        self.assertIn(needle, str(ctx.exception))

    def test_coverage_not_declared(self):
        self._refused(_doc(event=_event()), "disability_coverage")

    def test_taxability_contradicts_who_pays(self):
        self._refused(_doc(coverage=_coverage(taxable=False), event=_event()),
                      "premium_payer")
        self._refused(_doc(coverage=_coverage(taxable=True, premium_payer="employee"),
                           event=_event()), "premium_payer")

    def test_start_before_as_of(self):
        self._refused(_doc(coverage=_coverage(), event=_event(start_age=45)),
                      "as_of")

    def test_no_employment_at_the_start(self):
        doc = _doc(coverage=_coverage(), event=_event())
        doc["people"][0]["incomes"][0]["to"] = "2029-01-01"
        self._refused(doc, "employment")

    def test_a_person_who_is_not_an_adult_member(self):
        self._refused(_doc(coverage=_coverage(), event=_event(person="ca")), "ca")

    def test_a_disability_reaching_the_retirement_year(self):
        # Retirement at 60 (the example's first candidate) starts 2040-01-01;
        # the fold would stop the benefit there without a word.
        self._refused(_doc(coverage=_coverage(), event=_event(duration_months=120)),
                      "retires them")
        self._refused(_doc(coverage=_coverage(), event=_event(
            duration_months=108, partial_return={"salary_fraction": 0.5, "months": 12})),
            "retires them")

    def test_the_earliest_declared_retirement_age_bounds_the_event(self):
        # 108 months from age 50 ends at 59; a later first candidate does not
        # hide the earlier one a run may use.
        doc = _doc(coverage=_coverage(), event=_event(duration_months=108))
        doc["decisions"]["retirement_age"] = [
            c for c in doc["decisions"]["retirement_age"] if c["person"] != "p1"
        ] + [{"person": "p1", "candidate_ages": [65, 58]}]
        self._refused(doc, "age 58")

    def test_out_of_range_values_a_sweep_can_write(self):
        # A sweep row re-maps its document through to_internal_config, which
        # validates the schema, so a swept zero-month event cannot vanish.
        from contract_errors import ContractValidationError
        for event, needle in (
                (_event(duration_months=0), "duration_months"),
                (_event(partial_return={"salary_fraction": 0.5, "months": 0}), "partial_return"),
                (_event(partial_return={"salary_fraction": 0.0, "months": 6}), "partial_return"),
                (_event(partial_return={"salary_fraction": 1.0, "months": 6}), "partial_return")):
            doc = _doc(coverage=_coverage(), event=_event())
            doc["decisions"]["disability"] = event
            with self.subTest(event=event):
                with self.assertRaises(ContractValidationError):
                    _internal(doc)

    def test_a_partial_return_with_no_job_to_return_to(self):
        doc = _doc(coverage=_coverage(), event=_event(
            partial_return={"salary_fraction": 0.5, "months": 6}))
        doc["people"][0]["incomes"][0]["to"] = "2031-01-01"
        self._refused(doc, "no salary to return to")

    def test_an_income_scenario_on_the_same_person(self):
        doc = _doc(coverage=_coverage(), event=_event())
        doc["decisions"]["income"] = [{"id": "cut", "label": "cut", "overrides": [
            {"income_id": "p1_employment", "kind": "employment", "amount": 90_000,
             "from": "2028-01-01", "to": None}]}]
        self._refused(doc, "decisions.income")



def _second_job(doc, coverage, frm="2015-01-01", amount=40_000.0):
    """A second employment income for the primary, with its own plan."""
    p1 = next(p for p in doc["people"] if p["id"] == "p1")
    job = copy.deepcopy(p1["incomes"][0])
    job.update({"id": "p1_second_job", "amount": amount, "from": frm, "to": None,
                "disability_coverage": coverage})
    p1["incomes"].append(job)
    contract_schema.validate_contract(doc)
    return doc


class TestSeveralPlans(unittest.TestCase):
    """Each plan pays from the end of its own waiting period; their benefits
    add up over the days they overlap."""

    def test_benefits_add_up_from_each_waiting_period(self):
        doc = _second_job(_doc(coverage=_coverage(), event=_event()),
                          _coverage(waiting_period_days=30, monthly_cap=1_000.0))
        second_from = date(2030, 4, 13)   # start + 30 days
        first = min(0.6 * _salary_in(2030), 60_000.0)
        second = min(0.6 * 40_000.0 * (1 + GROWTH) ** 4, 12_000.0)
        segs = _primary(_internal(doc))["income_segments"]
        self.assertEqual([(s["from"], s["to"]) for s in segs], [
            (START.isoformat(), second_from.isoformat()),
            (second_from.isoformat(), BENEFIT_FROM.isoformat()),
            (BENEFIT_FROM.isoformat(), END.isoformat())])
        self.assertEqual(segs[0]["amount"], 0.0)
        self.assertAlmostEqual(segs[1]["amount"], second)
        self.assertAlmostEqual(segs[2]["amount"], first + second)

    def test_plans_taxed_differently_are_refused(self):
        doc = _second_job(_doc(coverage=_coverage(), event=_event()),
                          _coverage(taxable=False, premium_payer="employee"))
        with self.assertRaises(ContractAdaptationError) as ctx:
            _internal(doc)
        self.assertIn("taxed differently", str(ctx.exception))

    def test_a_plan_that_pays_nothing_leaves_one_unpaid_segment(self):
        segs = _primary(_internal(_doc(coverage=_coverage(monthly_cap=0.0),
                                       event=_event())))["income_segments"]
        self.assertEqual([(s["from"], s["to"], s["amount"]) for s in segs],
                         [(START.isoformat(), END.isoformat(), 0.0)])

    def test_a_job_starting_during_the_disability_is_refused(self):
        doc = _second_job(_doc(coverage=_coverage(), event=_event()), None,
                          frm="2031-01-01")
        with self.assertRaises(ContractAdaptationError) as ctx:
            _internal(doc)
        self.assertIn("overlaps", str(ctx.exception))

class TestTheFoldPaysTheSegments(unittest.TestCase):

    def test_income_in_the_start_year(self):
        member = _primary(_internal(_doc(coverage=_coverage(), event=_event())))
        total, earned = _income_components_for_year(
            SALARY, member["income_segments"], 2030, GROWTH, 4)
        days = (date(2031, 1, 1) - date(2030, 1, 1)).days
        base_days = (START - date(2030, 1, 1)).days
        benefit_days = (date(2031, 1, 1) - BENEFIT_FROM).days
        self.assertAlmostEqual(
            total, (_salary_in(2030) * base_days + 60_000.0 * benefit_days) / days)
        self.assertAlmostEqual(earned, _salary_in(2030) * base_days / days)

    def test_salary_returns_in_full_after_the_event(self):
        results = _run(_doc(coverage=_coverage(), event=_event()))
        year_2033 = next(r for r in results if r.year == 2033 - 2026 + 1)
        self.assertAlmostEqual(year_2033.primary_income, _salary_in(2033), places=4)

    def test_a_tax_free_benefit_leaves_more_after_tax_than_a_taxable_one(self):
        taxable = _run(_doc(coverage=_coverage(), event=_event()))
        tax_free = _run(_doc(coverage=_coverage(taxable=False, premium_payer="employee"),
                             event=_event()))
        y = 2031 - 2026  # index of 2031, fully on benefit
        self.assertGreater(tax_free[y].after_tax_income, taxable[y].after_tax_income)
        # The tax-free benefit is not taxable income.
        self.assertLess(tax_free[y].primary_income, taxable[y].primary_income)

    def test_yearly_and_monthly_folds_agree_on_after_tax_income(self):
        doc = _doc(coverage=_coverage(taxable=False, premium_payer="employee"),
                   event=_event())
        yearly = _run(doc)
        doc_m = copy.deepcopy(doc)
        doc_m["assumptions"]["time_step"] = "monthly"
        monthly = _run(doc_m)
        y = 2031 - 2026
        self.assertAlmostEqual(monthly[y].after_tax_income,
                               yearly[y].after_tax_income, delta=1.0)

    def test_without_coverage_the_household_spends_its_own_money(self):
        covered = _run(_doc(coverage=_coverage(), event=_event(duration_months=60)))
        bare = _run(_doc(coverage=None, event=_event(duration_months=60)))
        self.assertLess(bare[-1].total_assets, covered[-1].total_assets)



class TestTheBenefitIsNotIncomeForTheResp(unittest.TestCase):
    """A tax-free benefit is not in net income, so the CESG/QESI family-income
    test must not see it; it still funds savings and after-tax income."""

    def test_cesg_reads_the_income_without_the_tax_free_benefit(self):
        from unittest import mock
        from countries.canada.resp_rules import RESPCalculator
        seen = {}
        # Issue #534: the fold now calls the catch-up variant (unused room is
        # paid instead of dropped), so the spy has to sit on the entry point
        # the engine actually uses. The claim under test is unchanged: the
        # family income handed to the CESG test must not include the
        # tax-free benefit.
        real = RESPCalculator.calculate_cesg_with_catchup

        def spy(self, contribution, child, year, family_income, *a, **k):
            seen[year] = family_income
            return real(self, contribution, child, year, family_income, *a, **k)

        with mock.patch.object(RESPCalculator, "calculate_cesg_with_catchup", spy):
            results = _run(_doc(coverage=_coverage(taxable=False, premium_payer="employee"),
                                event=_event()))
        # 2030: the disability starts in March, the benefit is paid from July.
        r2030 = results[4]  # results[0] is 2026, the as_of year
        self.assertIn(2030, seen, "no CESG call in 2030: the test would prove nothing")
        self.assertAlmostEqual(seen[2030], r2030.primary_income + r2030.spouse_income)

class TestSweepRows(unittest.TestCase):
    """A sweep over the event's start age and duration reports the usual
    consequences plus how long the household's own money lasts with no salary
    and no benefit (#516)."""

    def test_rows_carry_the_self_funded_runway(self):
        import sweep
        doc = _doc(coverage=_coverage(), event=_event())
        rows = sweep.run_axis_sweep(doc, "decisions.disability.duration_months", [6, 60])
        for row in rows:
            self.assertEqual(row["disability_waiting_period_days"], 120)
            self.assertIn("disability_self_funded_runway_months", row)
            self.assertIn("disability_runway_months", row)
            self.assertTrue(row["disability_runway_engaged"])
            self.assertTrue(row["disability_self_funded_runway_engaged"])

    def test_a_ruin_of_one_run_is_read_beside_an_unchecked_one(self):
        """#625: without a budget only a ruin is a result, and each run has its own.

        In 2033 the couple can pay 180,103 without the benefit, and 227,576 with it.
        The bill of 200,000 falls between the two: only the first is ruined."""
        import sweep
        from _example_doc import keep_only_a_tfsa
        doc = _doc(coverage=_coverage(), event=_event(duration_months=114))
        keep_only_a_tfsa(doc, 100_000)
        doc["decisions"]["horizon"]["until_age"] = 59  # the year before they retire
        doc["cash_flows"] = [{
            "id": "bill", "owner": None, "date": "2033-03-01", "amount": -200_000,
            "tax_treatment": "tax_free", "description": "round test amount"}]
        row, = sweep.run_axis_sweep(doc, "assumptions.salary_growth", [0.02])
        self.assertTrue(row["disability_self_funded_runway_engaged"])
        self.assertIsNotNone(row["disability_self_funded_runway_months"])
        self.assertIn("living costs are not declared",
                      row["disability_self_funded_runway_unengaged_reason"])
        self.assertFalse(row["disability_runway_engaged"])
        self.assertIsNone(row["disability_runway_months"])

    def test_a_doc_without_an_event_has_no_disability_fields(self):
        import sweep
        doc = _doc(coverage=_coverage())
        rows = sweep.run_axis_sweep(doc, "assumptions.salary_growth", [0.02])
        self.assertNotIn("disability_self_funded_runway_months", rows[0])


class TestSelfFundedRunway(unittest.TestCase):
    """Unit coverage of the runway pair the sweep publishes."""

    @staticmethod
    def _runways(living_costs):
        from disability_runway import disability_runway
        # 114 months from age 50 ends before the retirement year (age 60).
        doc = _doc(coverage=_coverage(), event=_event(duration_months=114))
        doc["household_budget"]["annual_living_costs"] = living_costs
        # Issue #576: isolate the runway from the study-year RESP reinvestment.
        with unittest.mock.patch(
                'rules_registered_plans._reinvest_study_withdrawals'):
            rw = disability_runway(doc)
        assert rw["self_funded"]["engaged"] and rw["with_coverage"]["engaged"]
        return rw["self_funded"]["runway_months"], rw["with_coverage"]["runway_months"]

    def test_the_benefit_is_what_keeps_the_household_solvent(self):
        # At this spending, the coverage carries the household through working
        # life (None: no ruin) while its own money alone runs out.
        #
        # Issue #530 (the projection charges the engine's own income tax, not
        # the brackets alone) lowered every year's tax by the non-refundable
        # credits, so the household's own money lasts longer: at 150,000 it no
        # longer runs out inside the 114-month window (measured: own = None).
        #
        # Issue #649 made the budget grow with inflation, while the plan's
        # monthly maximum is a contract amount and stays. The case now exists
        # from 135,000 (own = 101.5 months) to 155,000 (own = 56.6 months). At
        # 160,000 the coverage runs out too, in month 113 of 114. 145,000 is the
        # middle of that range (own = 75.7 months, coverage = None).
        own, covered = self._runways(145_000)
        self.assertIsNone(covered)
        self.assertIsNotNone(own)

    def test_own_money_alone_ruins_sooner_than_with_the_benefit(self):
        own, covered = self._runways(200_000)
        self.assertIsNotNone(covered)
        self.assertLess(own, covered)

    def test_no_event_is_refused(self):
        from disability_runway import disability_runway
        with self.assertRaises(ValueError):
            disability_runway(_doc(coverage=_coverage()))


if __name__ == "__main__":
    unittest.main()
