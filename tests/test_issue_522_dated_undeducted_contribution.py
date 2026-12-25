#!/usr/bin/env python3
"""Issue #522 -- an undeducted RRSP contribution now says WHEN it was made.

``people[].room.rrsp.undeducted_contributions`` is the Notice of Assessment's
"unused RRSP contributions available to deduct": money ALREADY in the account's
balance whose deduction has not been claimed. The field was a bare number, so
the deduction scheduler had to assume when the money arrived -- and it assumed
the earliest year it could. In the household scenario that surfaced this, a
contribution made in August was scheduled against the previous year's income,
which only a contribution made in the first 60 days of a year may target. The
schedule was worth more than the taxpayer could legally claim, and nothing in
the output said an assumption had been made.

What is pinned here, one test per behaviour:

  * the DATED shape loads, reaches the engine, and labels the ledger entry with
    the year the money actually arrived (not "the year before the projection");
  * the BARE NUMBER still loads, as "date unknown, assume the earliest year";
  * the scheduler and the engine refuse to claim the contribution before its
    own date, and the schedule's best split never lands in the year before;
  * a January 30 contribution DOES belong to the previous year (the 60-day
    window is a property of the date, not of the account);
  * when the date is unknown the printed schedule SAYS it assumed, and names
    the field that would settle it -- a figure obtained by silent assumption is
    the defect, not a detail (DP#32);
  * the schema refuses a malformed dated declaration, and the adapter refuses a
    date after the balance sheet and an unparseable date.

The window's last day is the 60th after year end: March 1 in a common year,
February 29 in a leap year. That is pinned in ``TestTheSixtyDayWindow``; the
brief for this fix said "a March 1 one does not
[belong to the previous year]", which is one day short of the statutory span
(Jan 31 + Feb 28 = 59 days, so March 1 is day 60). The statutory day is what is
implemented and tested; see the report on the PR.

Figures are fabricated round numbers and ids are role-based (DP#4/DP#15). The
contract is the in-repo synthetic ``single-run-two-adult`` example, dated to the
household scenario's balance-sheet date so an August contribution is already
made (``as_of`` 2026-11-19), and engine behaviour is driven through
``FamilySimulation.run()`` -- never by building engine state by hand (DP#11).
"""

import json
import os
from unittest import mock

import pytest

import countries.canada  # noqa: F401  (register the jurisdiction adapter)
import contract_schema
from contract_errors import ContractAdaptationError, ContractValidationError
from countries.canada.adapter import CanadaAdapter
from countries.canada.rrsp_deduction import (
    first_deduction_year, is_within_first_60_days)
from deduction_schedule import (
    _opening_position, render_deduction_schedule, summarize_deduction_schedule)
from input_contract import load_and_map
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from simulation_state import SimState
from strategy import AllocationResult

_BASE = os.path.join(os.path.dirname(__file__), '..', 'examples', 'lifedraft',
                     'single-run-two-adult', 'input.json')

#: The contribution's date: August, so it is NOT in the first 60 days of 2026
#: and may not be deducted against 2025 (the defect #522 reports).
AUGUST = '2026-08-26'
#: A contribution inside the window: January 30 belongs to the tax year before.
JANUARY_30 = '2026-01-30'
#: The balance-sheet date. After AUGUST, so the contribution is already money in
#: the account -- the shape the issue describes (a November document).
AS_OF = '2026-11-19'


def _doc(undeducted, *, person='p1', as_of=AS_OF):
    """The synthetic two-adult example, with the contract's one-off RRSP
    contribution kept (so the deduction schedule exists at all) and ``person``'s
    unused-deduction position set to ``undeducted`` -- a bare amount or the
    dated object."""
    with open(_BASE) as f:
        doc = json.load(f)
    doc['as_of'] = as_of
    doc['registered_contributions'] = [{
        'id': 'lump', 'contributor': 'p1', 'account': 'p1_rrsp',
        'date': '2027-03-01', 'amount': 5_000, 'source': 'external',
        'deduction_timing': 'contribution_year'}]
    for p in doc['people']:
        for room in p['room'].values():
            if room is not None:
                room['as_of'] = as_of
        if p['id'] == person and p['room']['rrsp'] is not None:
            p['room']['rrsp']['undeducted_contributions'] = undeducted
    contract_schema.validate_contract(doc)
    return doc


def _mapped(doc, tmp_path):
    path = tmp_path / 'contract.json'
    path.write_text(json.dumps(doc))
    return load_and_map(str(path))


def _config(doc, tmp_path, *, start_year=None):
    """The mapped contract as a runnable config. ``start_year`` rewinds the
    projection, which is the only way a contract-loaded run can have a
    calendar year BEFORE the undeducted contribution's date -- the adapter
    refuses a contribution dated after the balance sheet. Without the rewind the
    date's floor is inert by construction, so the refusal below would be
    untestable."""
    cfg = _mapped(doc, tmp_path)
    if start_year is not None:
        cfg['assumptions']['start_year'] = start_year
    return SimulationConfig.from_dict(cfg)


def _run(cfg):
    """The real fold, with the strategy contributing NOTHING, so every RRSP
    refund comes from declared money and the seeded opening position."""
    with mock.patch('strategy.StrategyEngine.allocate',
                    side_effect=lambda *_, **__: AllocationResult()), \
         mock.patch('rules_registered_plans._reinvest_study_withdrawals'):
        return FamilySimulation(cfg, adapter=CanadaAdapter(cfg),
                                deduct_later=False).run()


def _member(cfg_dict, role):
    return next(m for m in cfg_dict['family']['members'] if m['role'] == role)


def _seed_entries(cfg, role='primary'):
    ledger = SimState.initial(cfg).jurisdiction_state['canada']['rrsp_ledger']
    return [e for e in ledger if e['role'] == role]


# ═══════════════════════════════════════════════════════════════════════════
#  The dated shape
# ═══════════════════════════════════════════════════════════════════════════

class TestTheDatedShape:
    def test_the_date_reaches_the_engine_and_labels_the_contribution_year(
            self, tmp_path):
        """The money arrived in 2026, so the ledger says 2026.

        Before #522 the seeded entry was always labelled ``-1`` ("the 0-based
        projection year before year 0", i.e. 2025 here) because the field had no
        date to label it with. The label is reported on every claim, so it told
        a reader the contribution was made a year before it was.
        """
        cfg_dict = _mapped(_doc({'amount': 20_000, 'contributed_on': AUGUST}),
                           tmp_path)
        member = _member(cfg_dict, 'primary')
        assert member['rrsp_undeducted_contributions'] == 20_000
        assert member['rrsp_undeducted_contributed_on'] == AUGUST
        assert member['rrsp_undeducted_first_deduction_year'] == 2026

        cfg = SimulationConfig.from_dict(cfg_dict)
        assert [(e['year'], e['amount']) for e in _seed_entries(cfg)] \
            == [(0, 20_000)]
        r0 = _run(cfg)[0]
        assert r0.rrsp_tax_savings > 0
        assert r0.deduction_claims[0]['year'] == 0

    def test_the_dated_position_is_first_claimable_in_its_own_year(
            self, tmp_path):
        """An August contribution is claimable from 2026, and the schedule says
        so rather than assuming."""
        cfg = _config(_doc({'amount': 20_000, 'contributed_on': AUGUST}),
                      tmp_path)
        results = _run(cfg)
        primary = summarize_deduction_schedule(cfg, results, False)['primary']
        assert primary['opening_contributed_on'] == AUGUST
        assert primary['opening_first_deduction_year'] == 2026
        assert primary['opening_date_assumed'] is False


# ═══════════════════════════════════════════════════════════════════════════
#  The bare number, kept
# ═══════════════════════════════════════════════════════════════════════════

class TestTheBareNumberStillLoads:
    def test_a_bare_amount_is_a_position_with_no_date(self, tmp_path):
        """Existing contracts keep loading: no date, no derived year, and the
        #286 ledger convention (``-1`` = "before the projection") is unchanged
        for the undated shape."""
        cfg_dict = _mapped(_doc(20_000), tmp_path)
        member = _member(cfg_dict, 'primary')
        assert member['rrsp_undeducted_contributions'] == 20_000
        assert 'rrsp_undeducted_contributed_on' not in member
        assert 'rrsp_undeducted_first_deduction_year' not in member

        cfg = SimulationConfig.from_dict(cfg_dict)
        assert [(e['year'], e['amount']) for e in _seed_entries(cfg)] \
            == [(-1, 20_000)]
        assert _run(cfg)[0].rrsp_tax_savings > 0

    def test_a_declared_zero_is_still_a_value_and_not_a_seed(self, tmp_path):
        cfg = SimulationConfig.from_dict(
            _mapped(_doc({'amount': 0, 'contributed_on': AUGUST}), tmp_path))
        assert _seed_entries(cfg) == []


# ═══════════════════════════════════════════════════════════════════════════
#  The refusal: never claim before the money arrived
# ═══════════════════════════════════════════════════════════════════════════

class TestTheWrongYearIsRefused:
    def test_the_engine_does_not_claim_august_money_against_the_year_before(
            self, tmp_path):
        """With the projection rewound to 2025, the August-2026 contribution
        must not be claimed in 2025 -- the engine's own claim, not just the
        schedule's."""
        cfg = _config(_doc({'amount': 20_000, 'contributed_on': AUGUST}),
                      tmp_path, start_year=2025)
        results = _run(cfg)
        assert results[0].rrsp_tax_savings == 0.0
        assert results[0].deduction_claims == []
        assert results[1].rrsp_tax_savings > 0

    def test_the_best_schedule_never_claims_before_the_date(self, tmp_path):
        """The planner's best split starts in 2026, the contribution's own
        year: it refuses the earlier year the solver would otherwise use."""
        cfg = _config(_doc({'amount': 20_000, 'contributed_on': AUGUST}),
                      tmp_path, start_year=2025)
        results = _run(cfg)
        primary = summarize_deduction_schedule(cfg, results, False)['primary']
        assert primary['opening_first_deduction_year'] == 2026
        assert primary['best']['claims']
        assert [c['year'] for c in primary['best']['claims']] == sorted(
            c['year'] for c in primary['best']['claims'])
        assert min(c['year'] for c in primary['best']['claims']) == 2026

    def test_an_undated_position_keeps_the_earliest_year_of_the_projection(
            self, tmp_path):
        """The bare number is still claimed from the projection's first year:
        the same behaviour as before, now disclosed instead of silent."""
        cfg = _config(_doc(20_000), tmp_path, start_year=2025)
        results = _run(cfg)
        assert results[0].rrsp_tax_savings > 0
        primary = summarize_deduction_schedule(cfg, results, False)['primary']
        assert primary['opening_first_deduction_year'] == 2025
        assert primary['opening_date_assumed'] is True


# ═══════════════════════════════════════════════════════════════════════════
#  The 60-day window belongs to the date
# ═══════════════════════════════════════════════════════════════════════════

class TestTheSixtyDayWindow:
    def test_january_30_belongs_to_the_previous_year(self, tmp_path):
        """A contribution made January 30, 2026 may be deducted against 2025.
        With the projection rewound, the engine claims it THERE -- so the
        window follows the date, never the account or the projection."""
        assert first_deduction_year(JANUARY_30) == 2025
        cfg = _config(_doc({'amount': 20_000, 'contributed_on': JANUARY_30}),
                      tmp_path, start_year=2025)
        results = _run(cfg)
        assert results[0].rrsp_tax_savings > 0
        primary = summarize_deduction_schedule(cfg, results, False)['primary']
        assert primary['opening_first_deduction_year'] == 2025
        assert primary['best']['claims'][0]['year'] == 2025

    def test_the_window_ends_on_the_sixtieth_day(self):
        """The last day of the window is the 60th after year end: March 1 in a
        common year, February 29 in a leap year -- and never March 1 of a leap
        year (day 61), nor an August contribution."""
        assert is_within_first_60_days('2026-01-30') is True
        assert first_deduction_year('2026-02-28') == 2025
        assert first_deduction_year('2026-03-01') == 2025      # day 60
        assert first_deduction_year('2026-03-02') == 2026
        assert first_deduction_year('2028-02-29') == 2027      # day 60, leap
        assert first_deduction_year('2028-03-01') == 2028
        assert first_deduction_year(AUGUST) == 2026
        assert first_deduction_year('2027-01-01') == 2026


# ═══════════════════════════════════════════════════════════════════════════
#  Saying so when it had to assume
# ═══════════════════════════════════════════════════════════════════════════

class TestTheOutputSaysWhenItAssumed:
    def test_an_undated_position_is_printed_as_an_assumption(self, tmp_path):
        cfg = _config(_doc(20_000), tmp_path)
        results = _run(cfg)
        summary = summarize_deduction_schedule(cfg, results, False)
        assert summary['primary']['opening_date_assumed'] is True
        assert summary['primary']['opening_contributed_on'] is None
        text = '\n'.join(render_deduction_schedule(summary))
        assert 'opening undeducted position: $20,000' in text
        assert 'ASSUMED' in text
        assert 'contributed_on' in text
        assert '2026' in text

    def test_a_dated_position_is_printed_as_a_fact(self, tmp_path):
        cfg = _config(_doc({'amount': 20_000, 'contributed_on': AUGUST}),
                      tmp_path)
        results = _run(cfg)
        summary = summarize_deduction_schedule(cfg, results, False)
        text = '\n'.join(render_deduction_schedule(summary))
        assert f'contributed {AUGUST}' in text
        assert 'ASSUMED' not in text

    def test_a_position_first_deductible_past_the_projection_is_refused(self):
        """Neither claiming it early (its date forbids it) nor reporting it as
        carried forever without saying why: the schedule refuses."""
        with pytest.raises(ValueError, match='first deductible in 2030'):
            _opening_position('primary', 20_000, AUGUST, 2030, 2026, 3)

    def test_a_date_without_the_derived_year_is_refused(self):
        """A hand-built config carrying the date but not the year the adapter
        derives from it cannot be scheduled silently: the rule has one home."""
        with pytest.raises(ValueError, match='first_deduction_year'):
            _opening_position('primary', 20_000, AUGUST, None, 2026, 3)


# ═══════════════════════════════════════════════════════════════════════════
#  The contract boundary refuses what it cannot represent
# ═══════════════════════════════════════════════════════════════════════════

class TestTheContractBoundary:
    def test_the_schema_requires_the_amount_and_the_date_together(self):
        """Two accepted shapes: a bare number, or an object with BOTH fields.
        ``{amount}`` alone is neither, so it is refused -- the dated object
        exists to pin the date, and one without a date would be read as the
        bare number while looking as if it stated one."""
        doc = _doc(20_000)
        contract_schema.validate_contract(doc)          # the bare number
        doc = _doc({'amount': 20_000, 'contributed_on': AUGUST})
        contract_schema.validate_contract(doc)          # the full object
        for p in doc['people']:
            if p['id'] == 'p1':
                p['room']['rrsp']['undeducted_contributions'] = {'amount': 1}
        with pytest.raises(ContractValidationError,
                           match='not valid under any of the given schemas'):
            contract_schema.validate_contract(doc)

    def test_the_schema_refuses_an_unknown_key_inside_the_dated_shape(self):
        doc = _doc(20_000)
        for p in doc['people']:
            if p['id'] == 'p1':
                p['room']['rrsp']['undeducted_contributions'] = {
                    'amount': 1, 'contributed_on': AUGUST, 'note': 'x'}
        with pytest.raises(ContractValidationError, match='note'):
            contract_schema.validate_contract(doc)

    def test_a_contribution_dated_after_the_balance_sheet_is_refused(
            self, tmp_path):
        """The money is already in the account's balance; a contribution not
        yet made is a different fact and has its own field."""
        doc = _doc({'amount': 20_000, 'contributed_on': '2027-02-01'},
                   as_of=AS_OF)
        with pytest.raises(ContractAdaptationError,
                           match='registered_contributions'):
            _mapped(doc, tmp_path)

    def test_an_unparseable_date_is_refused(self, tmp_path):
        """``format: date`` is not enforced by the validator the boundary runs,
        so the adapter is where a bad date must die -- never be read as a year,
        and never be read as nothing."""
        doc = _doc(20_000)
        for p in doc['people']:
            if p['id'] == 'p1':
                p['room']['rrsp']['undeducted_contributions'] = {
                    'amount': 20_000, 'contributed_on': '26/08/2026'}
        with pytest.raises(ContractAdaptationError,
                           match='not a YYYY-MM-DD date'):
            _mapped(doc, tmp_path)

    def test_a_dependent_child_still_cannot_declare_the_dated_form(self,
                                                                  tmp_path):
        """#286's refusal survives the new shape: the ledger has no child slot,
        so the fact would be silently dropped (DP#32)."""
        doc = _doc(20_000)
        for p in doc['people']:
            if p['id'] == 'ca':
                p['room']['rrsp'] = {'contribution_room': 0,
                                     'as_of': doc['as_of'],
                                     'undeducted_contributions': {
                                         'amount': 1_000,
                                         'contributed_on': AUGUST}}
        with pytest.raises(ContractAdaptationError,
                           match='undeducted_contributions'):
            _mapped(doc, tmp_path)

    def test_a_missing_date_is_refused_by_the_rule_itself(self):
        """The rule refuses to guess: no date, no year."""
        for bad in ('', '2026-8-26', 'August 2026', None):
            with pytest.raises(ValueError, match='contributed_on'):
                first_deduction_year(bad)
