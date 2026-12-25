"""Issue #651: a bill or an inflow of someone outside the couple isn't the couple's.

The projection follows the money of two adults. An amount that the document gives to a child, to
another adult or to nobody it knows would be taken from, or added to, that couple's savings.
"""

import json
import os

import pytest

import contract_schema
import input_contract
from contract_errors import ContractAdaptationError
from contract_transfers import map_installments
from test_issue_899_nadult_accumulators import _add_accumulator_adult

EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       'examples', 'lifedraft', 'minimal-two-adult', 'input.json')


def cash_flow(owner, amount=-7_000):
    return 'cash_flows', {'id': 'dated_a', 'owner': owner, 'date': '2030-03-01', 'amount': amount,
                          'tax_treatment': 'tax_free', 'description': 'round test amount'}


def installment(owner):
    return 'installments', {'id': 'plan_a', 'owner': owner, 'description': 'round test plan',
                            'start_date': '2027-01-01', 'monthly_amount': 100,
                            'number_of_payments': 12, 'rate': 0, 'non_discretionary': True}


def joint(*people):
    return {'joint': [{'person': person, 'pct': 1 / len(people)} for person in people]}


def load(block, entry, *, third_adult=False):
    with open(EXAMPLE, encoding='utf-8') as f:
        doc = json.load(f)
    if third_adult:
        doc = _add_accumulator_adult(doc)
    doc[block] = [entry]
    contract_schema.validate_contract(doc)
    return input_contract.to_internal_config(doc)


@pytest.mark.parametrize('owner', ['ca', 'ac', 'nobody_here'])
@pytest.mark.parametrize('block, entry_id, make', [
    ('cash_flows', 'dated_a', cash_flow),
    ('cash_flows', 'dated_a', lambda owner: cash_flow(owner, amount=7_000)),
    ('installments', 'plan_a', installment),
    ('installments', 'plan_a', lambda owner: installment(joint('p1', owner)))])
def test_an_amount_of_someone_outside_the_couple_is_refused(block, entry_id, make, owner):
    with pytest.raises(ContractAdaptationError) as refusal:
        load(*make(owner), third_adult=owner == 'ac')
    text = str(refusal.value)
    assert text.startswith(f"{block} entry '{entry_id}' belongs to '{owner}', who isn't one of the "
                           "two adults whose money this projection follows ('p1', 'p2').")
    assert 'issue #651' in text


@pytest.mark.parametrize('entry, says', [
    (cash_flow('ca'), "If the couple pays or receives it, set its owner to null or to one of them."),
    (installment('ca'), "If the couple pays it, set its owner to one of them or to both.")])
def test_the_refusal_says_what_the_block_accepts(entry, says):
    with pytest.raises(ContractAdaptationError) as refusal:
        load(*entry)
    assert says in str(refusal.value)


@pytest.mark.parametrize('owner', [None, 'p1', 'p2'])
def test_a_dated_amount_of_the_couple_is_kept(owner):
    assert load(*cash_flow(owner))['cash_flows'] == [
        {'year': 2030, 'amount': -7_000, 'tax_treatment': 'non-taxable'}]


@pytest.mark.parametrize('owner', ['p1', 'p2', joint('p1', 'p2')])
def test_an_installment_plan_of_the_couple_is_kept(owner):
    plan, = load(*installment(owner))['installments']
    assert plan['owner'] == owner


def test_a_household_of_one_adult_is_named_as_such():
    block, plan = installment('ca')
    with pytest.raises(ContractAdaptationError, match=(
            r"belongs to 'ca', who isn't the adult whose money this projection follows \('p1'\)\.")):
        map_installments({'as_of': '2026-06-30', block: [plan]}, ['p1'])
