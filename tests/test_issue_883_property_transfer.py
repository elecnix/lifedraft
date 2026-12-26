"""A property's transfer to the surviving spouse follows the document's default (#883).

An exception declared for the taxable account says nothing about a cottage.
"""

import copy
import json
from pathlib import Path

import pytest

import input_contract
import objective
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_tutorial_documents import DOCUMENTS

EXAMPLE = (Path(__file__).resolve().parents[1]
           / 'examples' / 'lifedraft' / 'minimal-two-adult' / 'input.json')


def couple(default, **exceptions):
    """The example couple over a few years; the first to die owns a cottage."""
    doc = json.loads(EXAMPLE.read_text())
    doc['decisions']['horizon']['until_age'] = 48
    doc['estate'].update(
        default_spousal_rollover=default, life_insurance=[],
        rollover_overrides=[{'account': account, 'spousal_rollover': rolls}
                            for account, rolls in exceptions.items()])
    cottage = copy.deepcopy(doc['properties'][0])
    cottage.update(id='cottage', kind='recreational', owner='p1', acb=200_000,
                   designated_principal_residence_years=[])
    cottage['value']['amount'] = 500_000
    doc['properties'].append(cottage)
    return doc


def estate(doc):
    config = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    results = FamilySimulation(config, adapter=CanadaAdapter(config)).run()
    return objective.compute_after_tax_estate(results, config.to_dict())


def test_keeping_the_investments_from_the_spouse_leaves_the_cottage_alone():
    """Its whole gain is in the top bracket, so the investments below it change nothing."""
    plain, exception = estate(couple(True)), estate(couple(True, joint_nonreg=False))
    assert exception.non_reg_tax < plain.non_reg_tax
    assert exception.taxable_property_tax == pytest.approx(plain.taxable_property_tax)


@pytest.mark.parametrize('default', [True, False])
@pytest.mark.parametrize('investments', [True, False])
def test_only_the_default_decides_for_property(default, investments):
    block = input_contract.to_internal_config(couple(default, joint_nonreg=investments))['estate']
    assert (block['non_reg_rolled_fraction'], block['property_rolled_fraction']) == (
        investments, default)


def test_the_cottage_follows_the_default():
    assert (estate(couple(True)).taxable_property_tax
            > estate(couple(False)).taxable_property_tax)


def test_a_couple_without_a_taxable_account_can_pass_on_a_cottage():
    doc = couple(True)
    doc['accounts'] = [a for a in doc['accounts'] if a['kind'] != 'non_reg']
    kept = couple(False)
    kept['accounts'] = doc['accounts']
    assert estate(doc).taxable_property_tax > estate(kept).taxable_property_tax


def test_a_single_adult_has_nobody_to_pass_a_cottage_to():
    """The document's default changes nothing without a spouse (#878)."""
    taxes = []
    for default in (True, False):
        doc = copy.deepcopy(DOCUMENTS[0].values[0])
        doc['decisions']['horizon']['until_age'] = 50
        doc['estate']['default_spousal_rollover'] = default
        doc['properties'].append(
            {'id': 'cottage', 'owner': 'p1', 'kind': 'recreational', 'acb': 200_000,
             'value': {'amount': 500_000, 'as_of': doc['as_of']},
             'designated_principal_residence_years': []})
        assert input_contract.to_internal_config(doc)['estate']['property_rolled_fraction'] == 0
        taxes.append(estate(doc).taxable_property_tax)
    assert taxes[0] == taxes[1] > 0
