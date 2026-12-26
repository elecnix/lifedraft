#!/usr/bin/env python3
"""Issue #306 -- the RRSP refund is household cash in the year it is received.

The refund (``ws.rrsp_deduction_savings + ws.spouse_deduction_savings``,
reported as ``YearResult.rrsp_tax_savings``) used to reach household money only
through the ``rrsp_refund_heloc_paydown`` rule, gated on a drawn personal
margin balance. Without one the refund entered no balance: two deduction
schedules left every account identical while the recorded saving differed by
thousands. With one, ``compute_net_benefit`` added ``sum(rrsp_tax_savings)`` on
top of net worth, which counted the refund twice.

The refund now has one home. It pays the personal HELOC down when that rule
applies (as before) and otherwise fills the owners' TFSA room first and lands in
the non-registered pot at book value, after that year's growth, so it compounds
from the next year. The score no
longer adds the refund as a separate term.

Figures are fabricated round numbers and ids are role-based (DP#4/DP#15). Every
engine behaviour is driven through ``FamilySimulation.run()`` (DP#11).
"""

import dataclasses
import json
import os
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.dirname(__file__))

import countries.canada  # noqa: F401  (register the jurisdiction adapter)
import contract_schema
from countries.canada.adapter import CanadaAdapter
from input_contract import load_and_map
from objective import compute_net_benefit
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationResult

from test_issue_1034_sm_horizon_accounting import _cfg, _yr
from test_issue_1040 import _engine_config
from test_issue_1040 import _run as _run_1040

_BASE = os.path.join(os.path.dirname(__file__), '..', 'examples', 'lifedraft',
                     'single-run-two-adult', 'input.json')
AS_OF = '2026-11-19'
AUGUST = '2026-08-26'


def _doc(claim_year, *, heloc_balance=0.0):
    """The synthetic two-adult example with one $20,000 undeducted position
    claimed entirely in ``claim_year``."""
    with open(_BASE) as f:
        doc = json.load(f)
    doc['as_of'] = AS_OF
    for liability in doc['liabilities']:
        if liability['id'] == 'heloc_main':
            liability['balance'] = {'amount': heloc_balance, 'as_of': AS_OF}
    for p in doc['people']:
        for room in p['room'].values():
            if room is not None:
                room['as_of'] = AS_OF
        if p['id'] == 'p1' and p['room']['rrsp'] is not None:
            p['room']['rrsp']['undeducted_contributions'] = {
                'amount': 20_000, 'contributed_on': AUGUST,
                'deduction_schedule': [{'year': claim_year, 'amount': 20_000}],
            }
    # The example's 90,000 grows with inflation and empties this household's savings,
    # so both refunds are spent by the end. At 70,000 the savings last (issue #649).
    doc['assumptions']['retirement']['spending_target'] = 70_000
    contract_schema.validate_contract(doc)
    return doc


def _terminal(claim_year, tmp_path, *, heloc_balance=0.0):
    path = tmp_path / f'contract_{claim_year}.json'
    path.write_text(json.dumps(_doc(claim_year, heloc_balance=heloc_balance)))
    cfg = SimulationConfig.from_dict(load_and_map(str(path)))
    # The savings-flow strategy contributes nothing, so every RRSP deduction
    # comes from the declared position.
    with mock.patch('strategy.StrategyEngine.allocate',
                    return_value=AllocationResult()), \
         mock.patch('rules_registered_plans._reinvest_study_withdrawals'):
        results = FamilySimulation(cfg, adapter=CanadaAdapter(cfg),
                                   deduct_later=False).run()
    return results


class TestTimingOfTheRefundIsWorthSomething:
    def test_an_earlier_claim_leaves_more_wealth_with_no_drawn_line(
            self, tmp_path):
        """(a) Same contribution, claimed in 2026 vs 2028, no personal HELOC:
        the earlier refund sits in an account two years longer, so terminal
        net worth differs. Before the fix the two tied to the cent."""
        early = _terminal(2026, tmp_path)
        late = _terminal(2028, tmp_path)
        assert all(r.drawdown_shortfall == 0 for r in early + late)
        nw = lambda rs: rs[-1].total_assets - rs[-1].total_debt  # noqa: E731
        refund_early = sum(r.rrsp_tax_savings for r in early)
        refund_late = sum(r.rrsp_tax_savings for r in late)
        assert refund_early > 0 and refund_late > 0
        assert nw(early) != pytest.approx(nw(late), abs=1.0)
        # The refund arrives in the claim year in both runs ...
        assert early[0].rrsp_tax_savings == pytest.approx(refund_early)
        assert late[2].rrsp_tax_savings == pytest.approx(refund_late)
        # ... and an earlier refund of nearly the same size is worth more.
        assert nw(early) > nw(late)


class TestHoldAndSweepDifferOnlyByTheInterestSaved:
    def test_year_one_is_equal_and_later_gaps_are_bounded_by_the_carry(self):
        """(b) Paying the draw down with the refund and keeping the refund as
        cash are the same wealth on the day the refund arrives (an asset for a
        debt). The gap can then grow only by what the carried dollars earn: at
        most the refund compounding at the investment return minus the refund
        itself (the sweep saves 5% interest, the hold earns at most 7%)."""
        _, hold = _run_1040(_engine_config(hold_draw=True))
        _, sweep = _run_1040(_engine_config(hold_draw=False))
        nw = lambda r: r.total_assets - r.total_debt  # noqa: E731
        assert nw(hold[0]) == pytest.approx(nw(sweep[0]), abs=0.01)
        rate = 0.07
        for t in range(1, len(hold)):
            bound = sum(hold[s].rrsp_tax_savings * ((1 + rate) ** (t - s) - 1)
                        for s in range(t))
            gap = abs(nw(hold[t]) - nw(sweep[t]))
            assert gap <= bound + 0.01, (t, gap, bound)
        # And the two still genuinely differ later (the interest saved).
        assert abs(nw(hold[-1]) - nw(sweep[-1])) > 1.0


class TestNetBenefitCountsTheRefundOnce:
    def test_the_score_does_not_add_the_refund_on_top_of_net_worth(self):
        """(c) The refund is already in ``total_assets - total_debt`` (paid
        into the HELOC, the TFSA or the non-reg pot), so ``compute_net_benefit``
        must not add ``rrsp_tax_savings`` again."""
        base = dict(total_assets=900_000.0, total_debt=100_000.0,
                    heloc_balance=100_000.0)
        with_refund = [_yr(rrsp_tax_savings=7_000.0, **base)]
        without = [dataclasses.replace(r, rrsp_tax_savings=0.0)
                   for r in with_refund]
        cfg = _cfg()
        assert (compute_net_benefit(with_refund, cfg)
                == pytest.approx(compute_net_benefit(without, cfg)))

    def test_with_a_drawn_line_the_engine_books_the_refund_once(self):
        """Driven through the fold: on the 1040 fixture the sweep run's year-1
        net worth rises with the refund paying the draw down, and the held run
        matches it, so a score that also added the refund would put the sweep
        above the hold by the refund."""
        _, hold = _run_1040(_engine_config(hold_draw=True))
        _, sweep = _run_1040(_engine_config(hold_draw=False))
        refund = sweep[0].rrsp_tax_savings
        assert refund > 0
        assert sweep[0].heloc_balance == pytest.approx(
            hold[0].heloc_balance - refund)
        # The held refund is cash: TFSA room first, then non-reg.
        assert ((hold[0].total_tfsa + hold[0].non_reg_balance)
                - (sweep[0].total_tfsa + sweep[0].non_reg_balance)
                == pytest.approx(refund))
