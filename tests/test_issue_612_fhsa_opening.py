"""Issue #612: each adult's FHSA opens with that adult's own balance and room.

The opening lookup took the primary's figure when it was stated and the spouse's
otherwise, separately for the balance and the room. The primary's account could
then borrow half of the spouse's, and the household counted it twice.

The household is the committed single-run example with other FHSA accounts and
room. Figures are fabricated round numbers (DP#4/DP#15).
"""
import copy
import dataclasses
import json
import os
import sys

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)

import input_contract
import simulation_state
from simulation_config import SimulationConfig

EXAMPLE = os.path.join(ROOT, 'examples', 'lifedraft', 'single-run-two-adult', 'input.json')


def _config(balances, rooms):
    """The example with these FHSA balances and rooms, by person id. A person
    left out has no FHSA, or states no room."""
    with open(EXAMPLE) as fh:
        doc = json.load(fh)
    account = next(a for a in doc['accounts'] if a['kind'] == 'fhsa')
    doc['accounts'].remove(account)
    for owner, amount in balances.items():
        own = copy.deepcopy(account)
        own.update(id=f'{owner}_fhsa', owner=owner, beneficiary=None)
        own['balance']['amount'] = amount
        doc['accounts'].append(own)
    for person in doc['people']:
        if person['id'] in rooms:
            person['room']['fhsa'] = {'contribution_room': rooms[person['id']],
                                      'as_of': doc['as_of']}
    return SimulationConfig.from_dict(input_contract.to_internal_config(doc))


def _opening(balances, rooms):
    state = simulation_state.SimState.initial(_config(balances, rooms))
    accounts = state.jurisdiction_state['canada']['adult_fhsa']
    return {pid: (a['balance'], a['room']) for pid, a in accounts.items()}, state.total_assets()


@pytest.mark.parametrize('balances, rooms, expected', [
    pytest.param({'p2': 25_000}, {'p1': 8_000},
                 {'p1': (0, 8_000), 'p2': (25_000, 0)}, id='room_but_no_account'),
    pytest.param({'p1': 10_000}, {'p2': 8_000},
                 {'p1': (10_000, 0), 'p2': (0, 8_000)}, id='account_but_no_room'),
    pytest.param({'p1': 0, 'p2': 25_000}, {'p1': 8_000},
                 {'p1': (0, 8_000), 'p2': (25_000, 0)}, id='empty_account'),
    pytest.param({'p2': 25_000}, {'p2': 8_000},
                 {'p2': (25_000, 8_000)}, id='spouse_only'),
    pytest.param({'p1': 25_000}, {'p1': 8_000},
                 {'p1': (25_000, 8_000)}, id='primary_only'),
    pytest.param({'p1': 10_000, 'p2': 25_000}, {'p1': 1_000, 'p2': 8_000},
                 {'p1': (10_000, 1_000), 'p2': (25_000, 8_000)}, id='both'),
])
def test_each_fhsa_opens_with_its_owners_figures(balances, rooms, expected):
    accounts, assets = _opening(balances, rooms)
    assert accounts == expected
    _, without_fhsa = _opening({}, {})
    assert assets - without_fhsa == pytest.approx(sum(balances.values()))


@pytest.mark.parametrize('limits, expected', [
    pytest.param({'p1': 5_000, 'p2': 2_000}, 2_000, id='both_state_one'),
    pytest.param({'p1': 5_000}, 40_000, id='only_the_primary_states_one')])
def test_a_spouses_only_fhsa_never_gets_the_primarys_lifetime_limit(limits, expected):
    """No household document can state this limit, so it is set on the internal
    config. Without one, the limit is the 40,000 set by law."""
    config = _config({'p2': 0}, {'p2': 8_000})
    members = [{**m, 'fhsa_lifetime_limit': limits[m['id']]} if m.get('id') in limits else m
               for m in config.family_members]
    state = simulation_state.SimState.initial(dataclasses.replace(config, family_members=members))
    assert state.jurisdiction_state['canada']['adult_fhsa']['p2']['lifetime_limit'] == expected
