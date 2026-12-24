"""Issue #587: rounding residue is not a refused RRSP contribution.

The allocator and the year step subtract the same room in a different order, and
a lump sum, withdrawn cash and savings are added together. In floating point the
contribution can then exceed the room by about 1e-12 dollars. The year step
recorded that as a refusal, and the report warned that money had entered no
account.

Figures are fabricated round numbers (DP#4/DP#15).
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import countries.canada  # noqa: F401 -- registers the Canada jurisdiction providers

import model_fidelity
from rules_contributions import summarize_rrsp_refusal
from simulation import FamilySimulation
from strategy import AllocationResult, StrategyEngine
from test_issue_584_lump_room import _config, _strategy

SPLITTING = _strategy(spousal_splitting=True, rrsp_pct=0.7, spousal_rrsp_pct=0.3)
HALF_AND_QUARTER = _strategy(spousal_splitting=True, rrsp_pct=0.5, spousal_rrsp_pct=0.25)


def _run(room, *, cash_out, free_cash=0.0, time_step='yearly', strategy=None):
    config = _config(years=3, time_step=time_step, cash_out=cash_out,
                     primary={'rrsp_room_accumulated': room},
                     spouse={'rrsp_room_accumulated': room / 3})
    return FamilySimulation(config, strategy=strategy or SPLITTING,
                            use_readvanceable=False, line_draw=0.0,
                            free_cash=free_cash)


def _report(results):
    """The report's own text, from the summary the optimizer records for it."""
    cfg = {'assumptions': {'rrsp_contribution_refused': summarize_rrsp_refusal(results)}}
    return '\n'.join(model_fidelity.render_text(cfg))


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('room, cash', [
    pytest.param(22_000.0, dict(cash_out=16_000.0), id='lump'),
    pytest.param(18_000.0, dict(cash_out=10_000.0, free_cash=7_000.0), id='lump_and_free_cash'),
    # Cutting the own plan first instead of the spousal one would clear the cases
    # above and still leave a residue here.
    pytest.param(7_000.37, dict(cash_out=10_000.0, strategy=HALF_AND_QUARTER), id='uneven_room'),
])
def test_a_household_within_its_room_is_told_of_no_refusal(room, cash, time_step):
    results = _run(room, time_step=time_step, **cash).run()
    summary = summarize_rrsp_refusal(results)
    assert not summary['engaged'], summary
    assert 'refused' not in _report(results).lower()
    assert results[0].contributions['spousal_rrsp'] > 0, "non-vacuity: a shared pool"


ROLES = {'own': ('primary_rrsp', 'rrsp_contribution_refused_own', 'OWN RRSP'),
         'spousal': ('spousal_rrsp', 'rrsp_contribution_refused_spousal', 'SPOUSAL RRSP'),
         'spouse_own': ('spouse_rrsp', 'rrsp_contribution_refused_spouse_own',
                        "SPOUSE'S OWN RRSP")}


def _run_declaring(monkeypatch, account, excess, room=6_000.0):
    """The real year step, given a contribution ``excess`` above the ``room``.

    The engine's own allocator never goes over the room, so a real refusal needs
    a declared one: only the allocation is stubbed, as in the #170 tests."""
    declared = AllocationResult(**{account: room + excess})
    monkeypatch.setattr(StrategyEngine, 'allocate', lambda self, state: declared)
    config = _config(years=1, primary={'rrsp_room_accumulated': room},
                     spouse={'rrsp_room_accumulated': room})
    return FamilySimulation(config, strategy=SPLITTING, use_readvanceable=False).run()


@pytest.mark.parametrize('role', ROLES)
def test_a_real_refusal_is_still_reported_with_its_amount(monkeypatch, role):
    account, refused, label = ROLES[role]
    results = _run_declaring(monkeypatch, account, 4_000.0)
    assert getattr(results[0], refused) == pytest.approx(4_000.0)
    line = next(x for x in _report(results).splitlines() if label in x and '$' in x)
    assert '$4,000' in line and 'refused' in line


@pytest.mark.parametrize('role', ROLES)
@pytest.mark.parametrize('room', [6_000.0, 1_000_000.0])
@pytest.mark.parametrize('excess, reported', [(0.004, False), (0.006, True), (0.01, True)])
def test_half_a_cent_separates_a_refusal_from_rounding(
        monkeypatch, role, excess, reported, room):
    account, refused, _ = ROLES[role]
    results = _run_declaring(monkeypatch, account, excess, room)
    assert getattr(results[0], refused) == pytest.approx(excess if reported else 0.0, abs=1e-6)
    assert summarize_rrsp_refusal(results)['engaged'] is reported
