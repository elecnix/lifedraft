"""Issue #602, step 0: an account is stored under the person who owns it.

An FHSA or a LIRA that only the spouse owns used to be stored under the
primary's id. The engine reads these stores by position, so the wrong id did not
itself change a figure, but a lookup by owner would find the wrong person.

The household is the committed single-run example, where the spouse owns the
only FHSA and the only LIRA.
"""
import copy
import json
import os
import sys

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)

import input_contract
import simulation_state
from simulation import FamilySimulation
from simulation_config import SimulationConfig

EXAMPLE = os.path.join(ROOT, 'examples', 'lifedraft', 'single-run-two-adult', 'input.json')
STORES = ('adult_fhsa', 'adult_lira', 'adult_lif')


def _account(doc, account_id):
    return next(a for a in doc['accounts'] if a['id'] == account_id)


def _opening(doc):
    """The opening per-adult stores of a household document."""
    config = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    return simulation_state.SimState.initial(config).jurisdiction_state['canada'], config


@pytest.fixture
def doc():
    with open(EXAMPLE) as fh:
        return json.load(fh)


def test_accounts_only_the_spouse_owns_are_stored_under_the_spouse(doc):
    canada, _ = _opening(doc)
    assert {store: list(canada[store]) for store in STORES} == dict.fromkeys(STORES, ['p2'])
    assert canada['adult_fhsa']['p2']['balance'] == 12_000
    assert canada['adult_lira']['p2']['balance'] == 38_000


def test_accounts_the_primary_owns_are_stored_under_the_primary(doc):
    for account in ('p2_fhsa', 'p2_lira'):
        _account(doc, account)['owner'] = 'p1'
    canada, _ = _opening(doc)
    assert {store: list(canada[store]) for store in STORES} == dict.fromkeys(STORES, ['p1'])


def test_a_lira_shared_by_two_owners_stays_under_the_primary(doc):
    """One pot can't be split between two people yet (#602, step 4)."""
    second = copy.deepcopy(_account(doc, 'p2_lira'))
    second.update(id='p1_lira', owner='p1')
    doc['accounts'].append(second)
    for person in doc['people'][:2]:
        person['birth_date'] = '1980-03-14'  # the adapter pools only equal birth years
    canada, _ = _opening(doc)
    assert list(canada['adult_lira']) == ['p1']
    assert canada['adult_lira']['p1']['balance'] == 76_000


def test_with_no_owner_the_empty_entry_stays_with_the_primary(doc):
    doc['accounts'] = [a for a in doc['accounts'] if a['kind'] not in ('fhsa', 'lira')]
    canada, _ = _opening(doc)
    assert {store: list(canada[store]) for store in STORES} == dict.fromkeys(STORES, ['p1'])


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_the_owner_keeps_the_accounts_every_year(doc, time_step, monkeypatch):
    """The LIRA turns into a LIF during the run, and it stays with the spouse."""
    doc['assumptions']['time_step'] = time_step
    _, config = _opening(doc)
    states, real_step = [], simulation_state.simulate_year_pure

    def recording_step(*args, **kwargs):
        result, state = real_step(*args, **kwargs)
        states.append(state.jurisdiction_state['canada'])
        return result, state

    monkeypatch.setattr(simulation_state, 'simulate_year_pure', recording_step)
    FamilySimulation(config).run()
    assert any(s['adult_lif']['p2']['balance'] > 0 for s in states), 'the LIRA never converted'
    for canada in states:
        assert {store: list(canada[store]) for store in STORES} == dict.fromkeys(STORES, ['p2'])
