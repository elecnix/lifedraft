"""Issue #710: without a spouse, there is no spousal RRSP to pay into.

The allocator asked only whether the two marginal rates were far enough apart.
A missing spouse gets the rate of someone with no income, so above a certain pay
part of a single person's savings went to a spousal RRSP. It used the person's room and counted in the year's total, but
nobody held it, and the next year opened without it.

At a return of 0, an account changes only by what is paid into it. Figures are
fabricated round numbers (DP#4/DP#15).
"""
import dataclasses
import json
import os
import re
import subprocess
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from canada_state_accessors import rebuild_adult_rrsp
from countries.canada.adapter import CanadaAdapter
from countries.canada.strategies import STRATEGY_BALANCED
from rule_registry import YearWorkingState
from rules_registered_plans import _reinvest_study_withdrawals
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import FamilyState, StrategyEngine
from test_issue_568_aip_rrsp_transfer import _config, _run as _run_resp
from test_issue_899_nadult_accumulators import _load_example, _two_generation_subset

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
SAVED = 24_000  # 20% of 120,000


def _run(time_step, *, spouse, income=120_000, room=200_000):
    members = [{'role': 'primary', 'birth_year': 1985, 'gross_income': income,
                'retirement_age': 67, 'rrsp_room_accumulated': room, 'tfsa_room_accumulated': 90_000}]
    if spouse:
        members.append({'role': 'spouse', 'birth_year': 1985, 'gross_income': 0, 'retirement_age': 67,
                        'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 90_000})
    config = SimulationConfig.from_dict({
        'family': {'members': members},
        'assumptions': {'start_year': 2026, 'projection_years': 5, 'investment_return': 0.0,
                        'salary_growth': 0.0, 'inflation': 0.0, 'frozen_brackets': True},
        'savings': {'rate': 0.20},
        'tax': {'province': 'qc'},
    })
    config = dataclasses.replace(config, time_step=time_step, non_reg_yield_rate=0.0)
    return FamilySimulation(config, strategy=STRATEGY_BALANCED, adapter=CanadaAdapter(config)).run()


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('spouse', [False, True], ids=['single', 'couple'])
def test_everything_paid_in_is_still_there_the_next_year(spouse, time_step):
    """The first year looks right even when the money is lost at its end."""
    rrsp = everything = 0.0
    for result in _run(time_step, spouse=spouse):
        rrsp += sum(result.contributions[k] for k in ('primary_rrsp', 'spousal_rrsp', 'spouse_rrsp'))
        everything += SAVED + result.rrsp_tax_savings  # the refund is saved too
        assert result.total_rrsp == pytest.approx(rrsp), result.year
        assert result.total_assets == pytest.approx(everything), result.year


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_the_spousal_share_goes_to_the_persons_own_rrsp(time_step):
    """Balanced puts 30% in one's own RRSP and 10% in a spousal one."""
    for result in _run(time_step, spouse=False):
        assert result.contributions['spousal_rrsp'] == 0
        assert result.contributions['primary_rrsp'] == pytest.approx(0.40 * SAVED)
        assert sum(result.contributions.values()) == pytest.approx(SAVED)


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_the_share_stops_at_the_persons_room(time_step):
    first = _run(time_step, spouse=False, room=5_000)[0]
    assert first.contributions['primary_rrsp'] == pytest.approx(5_000)
    assert sum(first.contributions.values()) == pytest.approx(SAVED)


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_the_share_is_deducted_in_the_same_year(time_step):
    """At 50,000 the two rates are the same, so nothing was lost: the share went to
    the non-registered account, without a deduction."""
    for result in _run(time_step, spouse=False, income=50_000):
        assert result.bracket_gap == 0
        assert result.contributions['primary_rrsp'] == pytest.approx(0.40 * 10_000)
        assert result.rrsp_tax_savings == pytest.approx(4_000 * result.primary_marginal)
        assert result.rrsp_deduction_carried_forward == 0


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_a_couple_still_uses_a_spousal_rrsp(time_step):
    for result in _run(time_step, spouse=True):
        assert result.contributions['spousal_rrsp'] == pytest.approx(0.10 * SAVED)
        assert result.contributions['primary_rrsp'] == pytest.approx(0.30 * SAVED)


def _state(**fields):
    return FamilyState(primary_income=120_000, primary_marginal_rate=0.45, bracket_gap=0.45,
                       annual_savings=SAVED, resp_eligible_children=0, **fields)


def test_what_does_not_fit_in_the_room_goes_to_the_non_registered_account():
    """The plan's own rule for money without room, unchanged."""
    result = StrategyEngine(STRATEGY_BALANCED).allocate(
        _state(has_spouse=False, primary_rrsp_room=8_000, primary_tfsa_room=90_000))
    assert (result.primary_rrsp, result.spousal_rrsp) == (8_000, 0)
    assert result.non_reg == pytest.approx(SAVED - 8_000 - result.primary_tfsa)


def test_a_lump_sum_fills_the_persons_own_room():
    result = StrategyEngine(STRATEGY_BALANCED).fill_room(
        50_000, _state(has_spouse=False, primary_rrsp_room=40_000))
    assert (result.primary_rrsp, result.spousal_rrsp, result.non_reg) == (40_000, 0, 10_000)


@pytest.mark.parametrize('money', [{'spousal_as_annuitant': 100.0}, {'spouse_own': 100.0}])
def test_a_spouses_rrsp_money_without_a_spouse_is_refused(money):
    amounts = {'primary_own': 0.0, 'primary_room': 0.0, 'spouse_own': 0.0, 'spouse_room': 0.0,
               'spousal_as_annuitant': 0.0, **money}
    with pytest.raises(ValueError, match='no spouse'):
        rebuild_adult_rrsp({'p1': {}}, **amounts)


def test_a_study_withdrawal_fills_the_persons_own_room():
    ws = YearWorkingState(year=0, new_rrsp_room=8_000.0)
    ctx = SimpleNamespace(
        strategy=STRATEGY_BALANCED, allocations={}, primary_marginal_rate=0.45,
        spouse_marginal_rate=0.25, config=SimpleNamespace(member_by_role=lambda role: None))
    _reinvest_study_withdrawals(ws, ctx, 10_000.0)
    assert (ws.new_rrsp_bal, ws.new_spousal_rrsp_bal, ws.new_nonreg_bal) == (8_000, 0, 2_000)


@pytest.mark.parametrize('room', [5_432.107, 5_432.102])
def test_an_resp_moved_to_an_rrsp_stops_at_a_room_with_a_part_of_a_cent(room):
    """The transfer was rounded to the cent, so it could be above the room. The
    difference went to the spouse, who may not exist."""
    config = _config(primary_room=room)
    config['family']['members'] = config['family']['members'][:1]
    first = _run_resp(config)[0]
    assert first.resp_aip_rrsp_transfer <= room
    assert first.primary_rrsp == pytest.approx(room, abs=0.01)
    assert first.spouse_rrsp == 0


def _without_spouse(node):
    """Drop `p2` and what they own alone; `p1` takes the whole of what they shared."""
    if isinstance(node, list):
        return [_without_spouse(x) for x in node if x != 'p2' and not (
            isinstance(x, dict) and 'p2' in (x.get('id'), x.get('person'), x.get('owner')))]
    if isinstance(node, dict):
        return 'p1' if 'joint' in node else {k: _without_spouse(v) for k, v in node.items()}
    return None if node == 'p2' else node


def single_person_document():
    """The example's parent alone: a pay of 120,000 and 100,000 of RRSP room."""
    doc = _two_generation_subset(_load_example())
    doc['private_loans'] = []
    doc['assumptions'].pop('emergency_reserve', None)
    doc = _without_spouse(doc)
    doc['estate']['rollover_overrides'] = []
    doc['estate']['life_insurance'] = [
        policy for policy in doc['estate']['life_insurance'] if policy.get('beneficiary')]
    person = next(p for p in doc['people'] if p['id'] == 'p1')
    next(i for i in person['incomes'] if i['id'] == 'p1_employment')['amount'] = 120_000
    person['room']['rrsp']['contribution_room'] = 100_000
    return doc


def test_the_report_plans_no_spousal_rrsp_for_a_person_alone(tmp_path):
    """The Execution Plan runs the allocator itself, on the cash taken out of the home."""
    doc = single_person_document()
    person = next(p for p in doc['people'] if p['id'] == 'p1')
    person['room']['rrsp']['contribution_room'] = 20_000  # less than the cash
    decisions = doc['decisions']
    decisions['contribution_strategy'] = decisions['contribution_strategy'][:1]
    decisions['income'] = decisions['income'][:1]
    decisions['mortgage']['refinance_options'] = [
        o for o in decisions['mortgage']['refinance_options'] if o['id'] == 'refi_50k']
    (tmp_path / 'input.json').write_text(json.dumps(doc))
    report = tmp_path / 'report.html'
    done = subprocess.run(
        [sys.executable, os.path.join(ROOT, 'optimize.py'), '--workers', '1',
         '--input', str(tmp_path / 'input.json'), '--html', str(report)],
        cwd=tmp_path, env={**os.environ, 'HOME': str(tmp_path)}, stdin=subprocess.DEVNULL,
        capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr[-2000:]
    # The yearly tables further down repeat these rows from the simulation.
    first_table = report.read_text().partition('Initial Allocation')[2].partition('</table>')[0]
    planned = dict(re.findall(r'<td>(RRSP \(\w+\))</td><td>\$([\d,]+)</td>', first_table))
    assert planned == {'RRSP (Primary)': '20,000', 'RRSP (Spousal)': '0', 'RRSP (Spouse)': '0'}
