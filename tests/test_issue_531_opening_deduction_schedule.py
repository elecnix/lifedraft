#!/usr/bin/env python3
"""Issue #531 -- a household can declare its OWN split of an undeducted RRSP
contribution, instead of only reading the one the engine chose.

``people[].room.rrsp.undeducted_contributions`` carries money already made and
not yet deducted (#286, dated by #522). The engine's deduction scheduler claims
it on the run's income path, and the run shows the split it picked
(``deduction_claims``) -- but the household could not DECLARE a different split
to compare against, because the contribution precedes ``as_of`` and so cannot
live in ``registered_contributions[]``. The comparison a household actually
asks for -- "what if we claimed it all next year instead?" -- was unaskable.

What is pinned here, one test per behaviour:

  * the declaration loads, reaches the engine, and the engine claims EXACTLY
    the declared slices, each in its own year (2026: 5,000; 2027: nothing;
    2028: 15,000) -- no policy path claims a scheduled slice early or late;
  * absent the declaration, nothing changes: one seeded entry, the #522 shape,
    and the engine chooses;
  * every malformed declaration is refused loudly rather than normalised: a
    total that does not sum, a year listed twice, a year before the earliest
    legal claim the contribution's DATE allows, a non-positive slice, and a
    claim outside the projection (refused by the engine, which must not depend
    on an adapter check three modules away);
  * a January 30 contribution MAY be claimed against the previous year -- the
    60-day window belongs to the date (#522), so the validator must not refuse
    a year the statute allows;
  * the schedule report treats a declared split as the household's FIXED
    election: it is priced in ``as_declared``, is NOT offered back as a "best"
    split, and the surface says so. When nothing is left free, it says that
    instead of printing a "best" of $0 beside a fixed schedule.

Figures are fabricated round numbers and ids are role-based (DP#4/DP#15). The
document is the in-repo synthetic ``single-run-two-adult`` example, dated so an
August contribution is already made, and engine behaviour is driven through
``FamilySimulation.run()`` -- never by building engine state by hand (DP#11).
"""

import json
import os
from unittest import mock

import pytest

import countries.canada  # noqa: F401  (register the jurisdiction adapter)
import contract_schema
from contract_contributions import _scheduled_claims
from contract_errors import ContractAdaptationError, ContractValidationError
from contract_people import _rrsp_undeducted_position
from countries.canada.adapter import CanadaAdapter
from deduction_schedule import (
    render_deduction_schedule, summarize_deduction_schedule)
from input_contract import load_and_map
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from simulation_state import SimState
from strategy import AllocationResult

_BASE = os.path.join(os.path.dirname(__file__), '..', 'examples', 'lifedraft',
                     'single-run-two-adult', 'input.json')

#: An August contribution: NOT in the first 60 days of 2026, so it may not be
#: deducted against 2025.
AUGUST = '2026-08-26'
#: Inside the 60-day window: January 30 belongs to the tax year before.
JANUARY_30 = '2026-01-30'
#: The balance-sheet date, after AUGUST, so the money is already in the account.
AS_OF = '2026-11-19'


def _schedule(*slices):
    return [{'year': year, 'amount': amount} for year, amount in slices]


def _doc(undeducted, *, person='p1', as_of=AS_OF, registered=None,
         heloc_balance=0.0):
    """The synthetic two-adult example with ``person``'s undeducted position
    set to ``undeducted`` (a bare amount or the dated/scheduled object), and the
    household's personal margin HELOC optionally drawn."""
    with open(_BASE) as f:
        doc = json.load(f)
    doc['as_of'] = as_of
    if registered is not None:
        doc['registered_contributions'] = registered
    for liability in doc['liabilities']:
        if liability['id'] == 'heloc_main':
            liability['balance'] = {'amount': heloc_balance, 'as_of': as_of}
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


def _config(doc, tmp_path):
    return SimulationConfig.from_dict(_mapped(doc, tmp_path))


def _run(cfg):
    """The real fold, with the savings-flow strategy contributing NOTHING, so
    every RRSP deduction in the run comes from the opening position."""
    with mock.patch('strategy.StrategyEngine.allocate',
                    return_value=AllocationResult()), \
         mock.patch('rules_registered_plans._reinvest_study_withdrawals'):
        return FamilySimulation(cfg, adapter=CanadaAdapter(cfg),
                                deduct_later=False).run()


def _claims_per_year(results):
    return [sum(c['amount'] for c in r.deduction_claims) for r in results]


def _member(cfg_dict, role):
    return next(m for m in cfg_dict['family']['members'] if m['role'] == role)


def _seed_entries(cfg, role='primary'):
    ledger = SimState.initial(cfg).jurisdiction_state['canada']['rrsp_ledger']
    return [e for e in ledger if e['role'] == role]


# ═══════════════════════════════════════════════════════════════════════════
#  The declaration loads and reaches the engine
# ═══════════════════════════════════════════════════════════════════════════

class TestTheDeclaredSplitLoads:
    def test_the_schedule_is_mapped_in_year_order(self, tmp_path):
        """The household declared 2028 before 2026; the mapping keeps the
        household's slices, ordered, and still carries the date it derives
        the earliest legal year from."""
        cfg_dict = _mapped(_doc({
            'amount': 20_000, 'contributed_on': AUGUST,
            'deduction_schedule': _schedule((2028, 15_000), (2026, 5_000)),
        }), tmp_path)
        member = _member(cfg_dict, 'primary')
        assert member['rrsp_undeducted_contributions'] == 20_000
        assert member['rrsp_undeducted_contributed_on'] == AUGUST
        assert member['rrsp_undeducted_first_deduction_year'] == 2026
        assert member['rrsp_undeducted_claims'] == [
            {'year': 2026, 'amount': 5_000.0},
            {'year': 2028, 'amount': 15_000.0},
        ]

    def test_absent_the_declaration_the_seed_is_unchanged(self, tmp_path):
        """No schedule: one entry, the #522 shape, and the engine chooses --
        the exact behaviour every existing contract keeps."""
        cfg = _config(_doc({'amount': 20_000, 'contributed_on': AUGUST}),
                      tmp_path)
        assert _seed_entries(cfg) == [{
            'year': 0, 'amount': 20_000, 'role': 'primary',
            'deducted': False, 'deduction_year': None,
            'deduction_marginal_rate': None,
        }]

    def test_a_january_contribution_may_claim_the_previous_year(self, tmp_path):
        """ITA s.146(5): the first 60 days of a year belong to the year before.
        The validator must follow the DATE, so 2025 is a legal claim year for
        a January 30 contribution -- refusing it would invent a rule."""
        cfg = _config(_doc({
            'amount': 20_000, 'contributed_on': JANUARY_30,
            'deduction_schedule': _schedule((2025, 20_000)),
        }), tmp_path)
        member = _member(_mapped(_doc({
            'amount': 20_000, 'contributed_on': JANUARY_30,
            'deduction_schedule': _schedule((2025, 20_000)),
        }), tmp_path), 'primary')
        assert member['rrsp_undeducted_first_deduction_year'] == 2025
        assert cfg is not None


class TestTheAdapterRefusesAMalformedSplit:
    def test_a_total_that_does_not_sum_is_refused_not_trimmed(self, tmp_path):
        with pytest.raises(ContractAdaptationError, match='sum to'):
            _mapped(_doc({
                'amount': 20_000, 'contributed_on': AUGUST,
                'deduction_schedule': _schedule((2026, 5_000), (2027, 10_000)),
            }), tmp_path)

    def test_a_year_listed_twice_is_refused_not_summed(self, tmp_path):
        with pytest.raises(ContractAdaptationError, match='more than once'):
            _mapped(_doc({
                'amount': 20_000, 'contributed_on': AUGUST,
                'deduction_schedule': _schedule((2026, 5_000), (2026, 15_000)),
            }), tmp_path)

    def test_a_year_before_the_earliest_legal_year_is_refused(self, tmp_path):
        """An August contribution cannot be deducted against the year before:
        the 60-day window closed on March 1."""
        with pytest.raises(ContractAdaptationError,
                           match='earliest legal claim year'):
            _mapped(_doc({
                'amount': 20_000, 'contributed_on': AUGUST,
                'deduction_schedule': _schedule((2025, 20_000)),
            }), tmp_path)

    def test_a_non_positive_slice_is_refused(self, tmp_path):
        with pytest.raises(ContractAdaptationError, match='positive amount'):
            _mapped(_doc({
                'amount': 20_000, 'contributed_on': AUGUST,
                'deduction_schedule': _schedule((2026, 0), (2027, 20_000)),
            }), tmp_path)

    def test_a_fractional_claim_year_is_refused_not_truncated(self):
        """Cite's finding on #533: `int()` used to book 2026.5 as 2026, silently
        changing the household's declared year. The shared validator refuses it
        (DP#32), so the engine's integer-year gate is not defeated upstream."""
        with pytest.raises(ContractAdaptationError, match='not an integer year'):
            _rrsp_undeducted_position('p1', {
                'amount': 20_000, 'contributed_on': AUGUST,
                'deduction_schedule': [{'year': 2026.5, 'amount': 20_000}],
            }, AS_OF)

    def test_a_json_number_with_no_fraction_is_the_same_year(self):
        """JSON has no int/float distinction: 2026.0 is 2026, not a coercion."""
        mapped = _rrsp_undeducted_position('p1', {
            'amount': 20_000, 'contributed_on': AUGUST,
            'deduction_schedule': [{'year': 2026.0, 'amount': 20_000}],
        }, AS_OF)
        assert mapped['rrsp_undeducted_claims'] == [
            {'year': 2026, 'amount': 20_000.0}]

    def test_a_non_numeric_slice_amount_is_refused(self):
        with pytest.raises(ContractAdaptationError, match='not a number'):
            _rrsp_undeducted_position('p1', {
                'amount': 20_000, 'contributed_on': AUGUST,
                'deduction_schedule': [{'year': 2026, 'amount': '20000'}],
            }, AS_OF)

    def test_the_registered_path_refuses_a_fractional_year_too(self):
        """The same validator guards registered_contributions[].deduction_
        schedule, so #495's truncation is closed by the same change."""
        with pytest.raises(ContractAdaptationError, match='not an integer year'):
            _scheduled_claims(
                "registered_contributions['x']",
                {'amount': 20_000,
                 'deduction_schedule': [{'year': 2027.5, 'amount': 20_000}]},
                2027, None)

    def test_the_schema_refuses_a_malformed_slice(self, tmp_path):
        with pytest.raises(ContractValidationError):
            _doc({
                'amount': 20_000, 'contributed_on': AUGUST,
                'deduction_schedule': [{'year': 2026}],  # no amount
            })

    def test_a_schedule_without_a_date_is_refused_by_the_mapper(self):
        """The schema requires `contributed_on` in the object form, so this
        shape cannot arrive through the contract; the mapper refuses it anyway,
        because a hand-built caller must not get a schedule whose earliest
        claim year had to be assumed (DP#32)."""
        with pytest.raises(ContractAdaptationError, match='no contributed_on'):
            _rrsp_undeducted_position('p1', {
                'amount': 20_000, 'contributed_on': None,
                'deduction_schedule': _schedule((2026, 20_000)),
            }, AS_OF)

    def test_an_empty_schedule_is_refused_by_the_mapper(self):
        """`minItems: 1` refuses this at the schema; the mapper refuses it too
        rather than treating an empty list as "no election"."""
        with pytest.raises(ContractAdaptationError, match='non-empty'):
            _rrsp_undeducted_position('p1', {
                'amount': 20_000, 'contributed_on': AUGUST,
                'deduction_schedule': [],
            }, AS_OF)

    def test_the_schema_refuses_an_unknown_key_on_a_slice(self, tmp_path):
        with pytest.raises(ContractValidationError):
            _doc({
                'amount': 20_000, 'contributed_on': AUGUST,
                'deduction_schedule': [{'year': 2026, 'amount': 20_000,
                                        'rate': 0.4}],
            })


# ═══════════════════════════════════════════════════════════════════════════
#  The engine claims exactly what was declared
# ═══════════════════════════════════════════════════════════════════════════

class TestTheEngineClaimsEachSliceInItsYear:
    def test_the_fold_claims_each_slice_and_nothing_else(self, tmp_path):
        """2026: 5,000. 2027: NOTHING -- the deduct-now policy would claim
        everything still undeducted, and must not. 2028: the other 15,000."""
        cfg = _config(_doc({
            'amount': 20_000, 'contributed_on': AUGUST,
            'deduction_schedule': _schedule((2026, 5_000), (2028, 15_000)),
        }), tmp_path)
        results = _run(cfg)
        assert _claims_per_year(results)[:3] == [5_000, 0, 15_000]
        # And the refund follows the claims: no tax saved in the empty year.
        assert results[1].rrsp_tax_savings == 0.0
        assert results[0].rrsp_tax_savings > 0
        assert results[2].rrsp_tax_savings > 0

    def test_without_a_declaration_the_engine_claims_it_all_at_once(
            self, tmp_path):
        """The contrast: the same position, undeclared, is claimed down to the
        lowest taxed income in year 0 -- the behaviour #531 lets a household
        compare against instead of being stuck with."""
        cfg = _config(_doc({'amount': 20_000, 'contributed_on': AUGUST}),
                      tmp_path)
        results = _run(cfg)
        assert _claims_per_year(results)[0] == 20_000
        assert _claims_per_year(results)[1] == 0

    def test_a_claim_outside_the_projection_is_refused(self, tmp_path):
        """The adapter cannot know the horizon; the engine does, and must
        refuse rather than let the money sit unclaimed without saying so."""
        cfg = _config(_doc({
            'amount': 20_000, 'contributed_on': AUGUST,
            'deduction_schedule': _schedule((2026, 5_000), (2090, 15_000)),
        }), tmp_path)
        with pytest.raises(ValueError, match='outside the projection'):
            SimState.initial(cfg)

    def test_the_engine_rechecks_the_total(self, tmp_path):
        """A hand-built config that skips the adapter must not get a silently
        normalised schedule: the engine re-checks the sum (DP#32)."""
        cfg_dict = _mapped(_doc({
            'amount': 20_000, 'contributed_on': AUGUST,
            'deduction_schedule': _schedule((2026, 5_000), (2028, 15_000)),
        }), tmp_path)
        _member(cfg_dict, 'primary')['rrsp_undeducted_claims'] = [
            {'year': 2026, 'amount': 5_000.0}]
        with pytest.raises(ValueError, match='summing to'):
            SimState.initial(SimulationConfig.from_dict(cfg_dict))

    def test_a_fractional_claim_year_is_refused_not_left_unclaimed(
            self, tmp_path):
        """``claim_scheduled`` matches an integer projection year, so a
        fractional one would never match and the slice would sit unclaimed
        forever without a word -- refused here instead (DP#32)."""
        cfg_dict = _mapped(_doc({
            'amount': 20_000, 'contributed_on': AUGUST,
            'deduction_schedule': _schedule((2026, 5_000), (2028, 15_000)),
        }), tmp_path)
        _member(cfg_dict, 'primary')['rrsp_undeducted_claims'] = [
            {'year': 2026.5, 'amount': 20_000.0}]
        with pytest.raises(ValueError, match='integer year'):
            SimState.initial(SimulationConfig.from_dict(cfg_dict))


# ═══════════════════════════════════════════════════════════════════════════
#  The report treats a declared split as the household's election
# ═══════════════════════════════════════════════════════════════════════════

class TestTheReportHonoursTheDeclaredSplit:
    def test_a_declared_split_is_reported_as_fixed(self, tmp_path):
        """No registered contribution at all: the opening schedule alone makes
        the report exist, prices the household's own split in ``as_declared``,
        and does NOT offer a competing "best" over money that is not free."""
        cfg = _config(_doc({
            'amount': 20_000, 'contributed_on': AUGUST,
            'deduction_schedule': _schedule((2026, 5_000), (2028, 15_000)),
        }), tmp_path)
        results = _run(cfg)
        primary = summarize_deduction_schedule(cfg, results, False)['primary']
        assert primary['opening_declared_claims'] == [
            {'year': 2026, 'amount': 5_000.0},
            {'year': 2028, 'amount': 15_000.0},
        ]
        assert primary['best'] is None
        assert primary['claim_as_available'] is None
        assert primary['gain_vs_as_declared'] is None
        assert [(c['year'], c['amount'])
                for c in primary['as_declared']['claims']] == [
            (2026, 5_000.0), (2028, 15_000.0)]
        assert primary['as_declared']['tax_saved'] > 0

        text = '\n'.join(render_deduction_schedule({'primary': primary}))
        assert 'deduction split declared by the household: ' \
               '2026 $5,000; 2028 $15,000' in text
        assert "no contribution is free to schedule" in text
        assert 'tax saved as declared' in text

    def test_the_free_remainder_is_what_best_answers(self, tmp_path):
        """With a separate free declared contribution, ``best`` is about THAT
        money only, and the surface says the declared split is excluded."""
        cfg = _config(_doc({
            'amount': 20_000, 'contributed_on': AUGUST,
            'deduction_schedule': _schedule((2026, 20_000)),
        }, registered=[{
            'id': 'later', 'contributor': 'p1', 'account': 'p1_rrsp',
            'date': '2027-03-01', 'amount': 5_000, 'source': 'external',
            'deduction_timing': 'contribution_year'}]), tmp_path)
        results = _run(cfg)
        primary = summarize_deduction_schedule(cfg, results, False)['primary']
        assert primary['best'] is not None
        assert sum(c['amount'] for c in primary['best']['claims']) <= 5_000 + 1e-6
        assert primary['gain_vs_as_declared'] is not None

        text = '\n'.join(render_deduction_schedule({'primary': primary}))
        assert 'covers the remaining declared contributions' in text

    def test_the_declared_split_reaches_wealth(self, tmp_path):
        """End to end: the same position claimed in 2026 leaves the household
        richer at the horizon than claimed in 2028, because the refund arrives
        two years earlier. The claims land where they were declared, so the
        election reaches the money, not only the report.

        The savings have to last: a household that runs out has spent both
        refunds by the end. The example's 90,000 of retirement spending grows
        with inflation and empties them, and 70,000 does not (issue #649)."""
        def run(year):
            doc = _doc({
                'amount': 20_000, 'contributed_on': AUGUST,
                'deduction_schedule': _schedule((year, 20_000)),
            }, heloc_balance=50_000)
            doc['assumptions']['retirement']['spending_target'] = 70_000
            return _run(_config(doc, tmp_path))

        results = {year: run(year) for year in (2026, 2028)}
        assert all(r.drawdown_shortfall == 0 for rs in results.values() for r in rs)
        net = {year: r[-1].total_assets - r[-1].total_debt
               for year, r in results.items()}
        assert net[2026] > net[2028] + 1.0
        assert [i for i, r in enumerate(results[2028])
                if r.deduction_claims] == [2]

    def test_a_claim_past_the_projection_is_refused_by_the_report_too(
            self, tmp_path):
        """The engine refuses such a claim when it seeds the ledger; a caller
        that asks the report for the same year must get a named refusal, not an
        IndexError or a silently dropped slice (DP#32)."""
        cfg = _config(_doc({
            'amount': 20_000, 'contributed_on': AUGUST,
            'deduction_schedule': _schedule((2026, 20_000)),
        }), tmp_path)
        results = _run(cfg)
        cfg.member_by_role('primary', {})['rrsp_undeducted_claims'] = [
            {'year': 2090, 'amount': 20_000.0}]
        with pytest.raises(ValueError, match='outside the projection'):
            summarize_deduction_schedule(cfg, results, False)

    def test_the_spouse_position_alone_reaches_the_report(self, tmp_path):
        """The report is per contributor: a spouse-only declaration must be
        reported for the spouse, not dropped because the primary declared no
        one-off contribution."""
        cfg = _config(_doc({
            'amount': 20_000, 'contributed_on': AUGUST,
            'deduction_schedule': _schedule((2026, 20_000)),
        }, person='p2'), tmp_path)
        results = _run(cfg)
        summary = summarize_deduction_schedule(cfg, results, False)
        assert 'spouse' in summary
        assert summary['spouse']['opening_declared_claims'] == [
            {'year': 2026, 'amount': 20_000.0},
        ]
        # And the engine claimed it: the spouse's own scheduled slice is on
        # the year-0 record, exactly 20,000.
        assert [(c['year'], c['amount'])
                for c in results[0].deduction_claims] == [(0, 20_000.0)]
