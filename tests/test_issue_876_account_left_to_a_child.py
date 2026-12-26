"""An account left to somebody other than the spouse isn't transferred to the spouse (#876)."""

import copy
import json
from pathlib import Path

import pytest

import input_contract
import objective
from contract_errors import ContractAdaptationError
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig

EXAMPLE = (Path(__file__).resolve().parents[1]
           / 'examples' / 'lifedraft' / 'minimal-two-adult' / 'input.json')
# One account of each kind that a projection can hold, and its owner. No RRIF or pension
# account is here, because the program refuses them (#643).
ACCOUNTS = {'rrsp': ('p1_rrsp', 'p1'), 'spousal_rrsp': ('spousal_rrsp_p2', 'p2'),
            'lira': ('p2_lira', 'p2'), 'lif': ('p2_lira', 'p2'),
            'lsif': ('p1_lsif', 'p1'), 'non_reg': ('joint_nonreg', 'p1')}


def account(doc, account_id):
    return next(entry for entry in doc['accounts'] if entry['id'] == account_id)


def couple(first='p1'):
    """The example over a few years, with every account going to the spouse by default."""
    doc = json.loads(EXAMPLE.read_text())
    doc['decisions']['horizon']['until_age'] = 48
    doc['estate'].update(default_spousal_rollover=True, rollover_overrides=[], life_insurance=[])
    for belief in doc['assumptions']['mortality']:
        belief['assumed_death_age'] = 80 if belief['person'] == first else 95
    return doc


def leave(doc, heir, account_id='p1_rrsp'):
    account(doc, account_id)['beneficiary'] = heir
    if heir == 'friend':
        doc['outside_people'] = [{'id': 'friend', 'relationship': 'friend'}]
    return doc


def override(doc, rolls, account_id='p1_rrsp'):
    doc['estate']['rollover_overrides'].append(
        {'account': account_id, 'spousal_rollover': rolls})
    return doc


def tax_at_death(doc):
    config = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    results = FamilySimulation(config, adapter=CanadaAdapter(config)).run()
    estate = objective.compute_after_tax_estate(results, config.to_dict())
    return estate.registered_tax, estate.non_reg_tax


@pytest.mark.parametrize('heir', ['ca', 'friend'])
@pytest.mark.parametrize('kind', ACCOUNTS)
def test_only_the_spouse_receives_the_transfer(kind, heir):
    account_id, owner = ACCOUNTS[kind]
    doc = couple(first=owner)
    account(doc, account_id)['kind'] = kind
    plain, kept, left, both = (copy.deepcopy(doc) for _ in range(4))
    override(kept, False, account_id)
    leave(left, heir, account_id)
    override(leave(both, heir, account_id), False, account_id)
    assert tax_at_death(left) == tax_at_death(kept) == tax_at_death(both) != tax_at_death(plain)


def test_an_account_that_names_nobody_follows_the_document():
    assert tax_at_death(leave(couple(), None)) == tax_at_death(couple())


@pytest.mark.parametrize('owner', ['p1', 'p2'])
def test_a_joint_account_may_name_one_of_its_owners(owner):
    doc = couple()
    assert tax_at_death(leave(copy.deepcopy(doc), owner, 'joint_nonreg')) == tax_at_death(doc)


def test_both_adults_may_leave_their_accounts_to_a_child():
    """Only the first death can transfer anything, so the second adult's choice adds nothing."""
    first = leave(couple(), 'ca')
    both = leave(leave(couple(), 'ca'), 'ca', 'p2_rrsp')
    assert tax_at_death(both) == tax_at_death(first) != tax_at_death(couple())


@pytest.mark.parametrize('account_id', ['p1_rrsp', 'p2_rrsp', 'joint_nonreg'])
def test_a_transfer_that_contradicts_the_beneficiary_is_refused(account_id):
    doc = override(leave(couple(), 'ca', account_id), True, account_id)
    with pytest.raises(ContractAdaptationError) as caught:
        input_contract.to_internal_config(doc)
    assert str(caught.value) == (
        f"Account '{account_id}' names 'ca' as its beneficiary, but estate.rollover_overrides "
        "asks to transfer it to the spouse. Only a spouse can receive that transfer. Set "
        "spousal_rollover to false, or change the beneficiary (issue #876).")


def test_a_tfsa_left_to_a_child_changes_no_tax():
    assert tax_at_death(leave(couple(), 'ca', 'p1_tfsa')) == tax_at_death(couple())
