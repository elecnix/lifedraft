"""Issue #664: an adult without a spouse, plus another adult, crashed the run.

The extra adults were found by position (``adults()[2:]``), which skips one when
there is no spouse. The per-adult stores are read by position too, where the
second place is the spouse's. So the run must do more than finish: the extra
adult's money must grow as their own, and never as a spouse's.
"""
import copy
import dataclasses
import json
import os
import subprocess
import sys

import pytest

import input_contract
from contract_errors import ContractAdaptationError
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from simulation_state import SimState, step_extra_adult_accounts
from test_issue_899_nadult_accumulators import (
    _add_accumulator_adult, _load_example, _two_generation_subset)

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')


def _with_second_extra_adult(doc):
    """`ad`, with twice the balances of `ac`, so the two can't be confused."""
    doc = copy.deepcopy(doc)

    def as_ad(entry):
        return json.loads(json.dumps(entry).replace('"ac"', '"ad"').replace('"ac_', '"ad_'))
    doc['people'].append(as_ad(next(p for p in doc['people'] if p['id'] == 'ac')))
    for account in [as_ad(a) for a in doc['accounts'] if a['owner'] == 'ac']:
        account['balance']['amount'] *= 2
        doc['accounts'].append(account)
    doc['decisions']['retirement_age'].append({'person': 'ad', 'candidate_ages': [80]})
    p1 = next(p for p in doc['people'] if p['id'] == 'p1')
    p1['relationships'].append({'type': 'parent_of', 'person': 'ad'})
    return doc


def _without_spouse(node):
    """Drop `p2` and what they own alone; `p1` takes the whole of what they shared."""
    if isinstance(node, list):
        return [_without_spouse(x) for x in node if x != 'p2' and not (
            isinstance(x, dict) and 'p2' in (x.get('id'), x.get('person'), x.get('owner')))]
    if isinstance(node, dict):
        return 'p1' if 'joint' in node else {k: _without_spouse(v) for k, v in node.items()}
    return None if node == 'p2' else node


def _document(extras, spouse, time_step='yearly'):
    doc = _two_generation_subset(_load_example())
    if extras:
        doc = _add_accumulator_adult(doc)
    if extras == 2:
        doc = _with_second_extra_adult(doc)
    doc['private_loans'] = []
    doc['assumptions'].pop('emergency_reserve', None)
    doc['assumptions']['time_step'] = time_step
    if not spouse:
        doc = _without_spouse(doc)
        doc['estate']['rollover_overrides'] = []
        doc['estate']['life_insurance'] = [
            policy for policy in doc['estate']['life_insurance'] if policy.get('beneficiary')]
    return doc


def _simulation(extras, spouse, time_step):
    config = SimulationConfig.from_dict(
        input_contract.to_internal_config(_document(extras, spouse, time_step)))
    assert [m['id'] for m in config.adults()] == (
        ['p1'] + ['p2'] * spouse + ['ac', 'ad'][:extras])
    return FamilySimulation(config)


def _run(extras, spouse, time_step):
    return _simulation(extras, spouse, time_step).run()


def _household(result):
    """Everything a year reports, except the extra adults' own accounts."""
    return {k: v for k, v in dataclasses.asdict(result).items() if k != 'extra_adult_accounts'}


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('extras', [1, 2])
def test_an_extra_adult_saves_the_same_with_and_without_a_spouse_in_the_house(extras, time_step):
    """An extra adult lives on their own income, so the couple changes nothing for them."""
    alone = _run(extras, spouse=False, time_step=time_step)
    couple = _run(extras, spouse=True, time_step=time_step)
    years = min(len(alone), len(couple))
    assert years > 40
    for mine, theirs in zip(alone[:years], couple[:years]):
        assert mine.extra_adult_accounts == theirs.extra_adult_accounts
    last = {e['id']: e['rrsp_balance'] + e['tfsa_balance'] for e in alone[-1].extra_adult_accounts}
    assert list(last) == ['ac', 'ad'][:extras]
    opened = {'ac': 15_000 + 8_000, 'ad': 30_000 + 16_000}
    assert all(balance > opened[person] for person, balance in last.items())


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('extras', [1, 2])
def test_an_extra_adult_is_never_taken_for_the_spouse(extras, time_step):
    """Their accounts and room are not the parent's to count, to fill or to spend."""
    with_extras = _run(extras, spouse=False, time_step=time_step)
    without = _run(0, spouse=False, time_step=time_step)
    assert len(with_extras) == len(without)
    for a, b in zip(with_extras, without):
        assert a.total_assets == b.total_assets, a.year
        assert _household(a) == _household(b), a.year


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('extras', [1, 2])
def test_a_couple_is_not_changed_by_an_extra_adult(extras, time_step):
    """The control: this held before #664 and must still hold."""
    with_extras, without = _run(extras, True, time_step), _run(0, True, time_step)
    assert len(with_extras) == len(without)
    for a, b in zip(with_extras, without):
        assert _household(a) == _household(b), a.year


@pytest.mark.parametrize('spouse', [False, True])
def test_the_couples_stores_never_hold_an_extra_adult(spouse):
    """The rules read their second entry as the spouse."""
    simulation = _simulation(2, spouse, 'yearly')
    opening = SimState.initial(simulation.config)
    simulation.run()
    for state in (opening, simulation._state):
        canada = state.jurisdiction_state['canada']
        assert list(canada['adult_rrsp']) == list(canada['adult_tfsa']) == ['p1'] + ['p2'] * spouse
        assert list(canada['extra_adult_accounts']) == ['ac', 'ad']
    opened = opening.jurisdiction_state['canada']['extra_adult_accounts']
    assert [(e['rrsp_balance'], e['tfsa_balance']) for e in opened.values()] == [
        (15_000, 8_000), (30_000, 16_000)]


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('spouse', [False, True])
def test_the_summary_agrees_with_the_last_year(spouse, time_step):
    """Issue #647: the summary counted the extra adults, and the results don't."""
    simulation = _simulation(2, spouse, time_step)
    last = simulation.run()[-1]
    summary = simulation.summary()
    assert summary['total_assets'] == pytest.approx(last.total_assets)
    assert summary['rrsp_balance'] == pytest.approx(
        last.primary_rrsp + last.spousal_rrsp + last.spouse_rrsp)
    assert summary['tfsa_balance'] == pytest.approx(last.total_tfsa)


@pytest.mark.parametrize('spouse', [False, True])
def test_a_first_home_bought_by_an_extra_adult_is_refused(spouse):
    """The engine numbers the buyers: their second place is the spouse's RRSP."""
    doc = _document(1, spouse)
    doc['first_home_purchases'] = [{'buyer': 'ac', 'year': 2030}]
    with pytest.raises(ContractAdaptationError, match="'ac'.*neither the primary nor the spouse"):
        input_contract.to_internal_config(doc)


@pytest.mark.parametrize('buyer', ['ac', 'nobody'])
@pytest.mark.parametrize('spouse', [False, True])
def test_the_engine_refuses_a_buyer_no_step_takes(spouse, buyer):
    """A config built without the adapter must not ignore the purchase in silence."""
    config = dataclasses.replace(_simulation(1, spouse, 'yearly').config,
                                 first_home_purchases=[{'buyer': buyer, 'year': 2030}])
    with pytest.raises(ValueError, match=f"{buyer!r} is neither the primary, the spouse nor a child"):
        SimState.initial(config)


def test_a_misspelled_buyer_is_told_every_declared_member():
    doc = _document(1, spouse=False)
    doc['first_home_purchases'] = [{'buyer': 'acx', 'year': 2030}]
    with pytest.raises(ContractAdaptationError, match=r"Declared members: \['ac', .*'p1'"):
        input_contract.to_internal_config(doc)


def test_the_primary_can_buy_a_first_home_beside_an_extra_adult():
    """Same purchase, same figures as in the household without the extra adult."""
    def run(extras):
        doc = _document(extras, spouse=False)
        doc['first_home_purchases'] = [{'buyer': 'p1', 'year': 2028}]
        config = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
        simulation = FamilySimulation(config)
        results = simulation.run()
        return [_household(r) for r in results]
    bought = run(1)
    assert bought == run(0)
    assert bought != [_household(r) for r in _run(0, False, 'yearly')], 'the purchase does something'


def test_an_extra_adult_without_accounts_in_the_state_raises():
    spec = {'id': 'ac', 'earned_income': 60_000.0, 'savings': 5_000.0}
    with pytest.raises(ValueError, match="no entry for 'ac'"):
        step_extra_adult_accounts({}, [spec], 0.05, 30_000, 7_000)


# ── The optimizer's report ───────────────────────────────────────────────────

# The extra adult's figures, which nobody else in the document has. They earn more
# than the parent, so the plan changes if their pay is taken for a spouse's.
THEIRS = {'pay': 161_237, 'RRSP room': 23_419, 'TFSA room': 11_873, 'RRSP': 15_391, 'TFSA': 8_647}


def _optimize(tmp_path, extras):
    """optimize.py, as a person runs it, for one income choice and one mortgage plan."""
    doc = _document(extras, spouse=False)
    decisions = doc['decisions']
    decisions['contribution_strategy'] = decisions['contribution_strategy'][:1]
    decisions['income'] = decisions['income'][:1]
    decisions['mortgage']['refinance_options'] = decisions['mortgage']['refinance_options'][:1]
    if extras:
        person = next(p for p in doc['people'] if p['id'] == 'ac')
        person['incomes'][0]['amount'] = THEIRS['pay']
        person['room']['rrsp']['contribution_room'] = THEIRS['RRSP room']
        person['room']['tfsa']['contribution_room'] = THEIRS['TFSA room']
        for account in doc['accounts']:
            if account['owner'] == 'ac':
                account['balance']['amount'] = THEIRS[account['kind'].upper()]
    folder = tmp_path / f'extras_{extras}'
    folder.mkdir()
    (folder / 'input.json').write_text(json.dumps(doc))
    reports = {name: folder / f'report.{name}' for name in ('html', 'json', 'txt', 'md')}
    command = [sys.executable, os.path.join(ROOT, 'optimize.py'), '--workers', '1',
               '--input', str(folder / 'input.json')]
    for name, path in reports.items():
        command += [f'--{name}', str(path)]
    done = subprocess.run(command, cwd=folder, env={**os.environ, 'HOME': str(folder)},
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr[-2000:]
    return {name: path.read_text() for name, path in reports.items()}


def test_the_execution_plan_never_shows_an_extra_adult_as_the_spouse(tmp_path):
    """The plan took the second member as the spouse. A "Spouse" row with zeros
    may remain until #226; another person's figures may not."""
    def plan(reports):
        _, found, rest = reports['html'].partition('Execution Plan')
        assert found
        return rest.partition('<div class="card">')[0]
    with_extra, alone = _optimize(tmp_path, 1), _optimize(tmp_path, 0)
    assert all(with_extra.values()), 'every format is written'
    shown = [name for name, amount in THEIRS.items() if f'{amount:,}' in plan(with_extra)]
    assert shown == []
    # Nor does it change because of them: the plan splits RRSP money with a spouse
    # who earns less.
    assert plan(with_extra) == plan(alone)
