"""Issue #550: every person a document names must be declared in it.

A mistyped id used to be accepted in most fields. The projection then ran on another household: a
horizon that named nobody ran ten years instead of fifty.
"""

import copy
import json
import os

import pytest

import contract_schema
import input_contract
from contract_errors import ContractAdaptationError, ContractValidationError
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig

EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       'examples', 'lifedraft', 'minimal-two-adult', 'input.json')
PEOPLE = "['ca', 'cb', 'p1', 'p2']"

REFERS_TO = 'x-refers-to'
PEOPLE_OR_OUTSIDERS = 'people or outside_people'

POLICY = {'id': 'policy_a', 'owner': 'p1', 'insured': 'p1', 'beneficiary': 'p2',
          'kind': 'permanent', 'face_amount': 100_000, 'premium_annual': 1_000,
          'as_of': '2026-01-01', 'term_end_date': None}
COTTAGE = {'id': 'cottage', 'owner': 'p1', 'kind': 'recreational',
           'value': {'amount': 200_000, 'as_of': '2026-06-30'}, 'acb': 100_000,
           'designated_principal_residence_years': []}
PLAN = {'id': 'plan_a', 'owner': 'p1', 'description': 'round test plan',
        'start_date': '2027-01-01', 'monthly_amount': 100, 'number_of_payments': 12, 'rate': 0,
        'non_discretionary': True}
GRANT = {'id': 'grant_a', 'owner': 'p1', 'grantor': 'round test company',
         'grant_date': '2025-01-01', 'liquidity': 'private',
         'vesting': {'cliff_date': '2026-01-01', 'fully_vested_date': '2029-01-01'}}
DEPOSIT = {'id': 'deposit_a', 'contributor': 'p1', 'account': 'family_resp', 'date': '2027-02-01',
           'amount': 100, 'source': 'external', 'beneficiary': 'ca'}
STUDIES = {'institution': 'round test college', 'program': 'arts', 'start_date': '2028-09-01',
           'end_date': '2032-05-01', 'tuition': 8_000}
BILL = {'id': 'bill_a', 'owner': 'p1', 'date': '2030-03-01', 'amount': -7_000,
        'tax_treatment': 'tax_free', 'description': 'round test amount'}


def example():
    with open(EXAMPLE, encoding='utf-8') as f:
        return json.load(f)


def by_id(doc, block, entry_id):
    return next(entry for entry in doc[block] if entry['id'] == entry_id)


def joint(*shares):
    return {'joint': [{'person': person, 'pct': pct} for person, pct in shares]}


def resp(doc):
    return by_id(doc, 'accounts', 'family_resp')['resp']


def outside(doc, person_id='gm'):
    doc['outside_people'] = [{'id': person_id, 'relationship': 'grandparent',
                              'relationships': [{'type': 'parent_of', 'person': 'p1'}]}]


def refusal(doc, error=ContractValidationError):
    with pytest.raises(error) as caught:
        input_contract.to_internal_config(doc)
    return str(caught.value)


def _account(field):
    return lambda doc, who: by_id(doc, 'accounts', 'p1_tfsa').update({field: who})


def _add(block, entry, field):
    return lambda doc, who: doc.setdefault(block, []).append({**entry, field: who})


def _add_joint(block, entry):
    return lambda doc, who: doc.setdefault(block, []).append(
        {**entry, 'owner': joint(('p1', 0.8), (who, 0.2))})


def _policy(field):
    return lambda doc, who: doc['estate'].update(life_insurance=[{**POLICY, field: who}])


# One way to put a person in each field, by its path in the schema.
FIELDS = {
    'accounts[].beneficiary': _account('beneficiary'),
    'accounts[].contributors[]': lambda doc, who: by_id(
        doc, 'accounts', 'spousal_rrsp_p2').update(contributors=[who]),
    'accounts[].owner': _account('owner'),
    'accounts[].owner.joint[].person': lambda doc, who: by_id(
        doc, 'accounts', 'joint_nonreg').update(owner=joint(('p1', 0.8), (who, 0.2))),
    'accounts[].resp.beneficiaries[]': lambda doc, who: resp(doc)['beneficiaries'].append(who),
    'accounts[].resp.beneficiary_history[].beneficiary': lambda doc, who: resp(
        doc)['beneficiary_history'][0].update(beneficiary=who),
    'accounts[].resp.subscribers[]': lambda doc, who: resp(doc).update(subscribers=[who]),
    'accounts[].successor_holder': _account('successor_holder'),
    'assumptions.mortality[].person': lambda doc, who: doc[
        'assumptions']['mortality'][2].update(person=who),
    'cash_flows[].owner': _add('cash_flows', BILL, 'owner'),
    'decisions.disability.person': lambda doc, who: doc['decisions'].update(disability={
        'person': who, 'start_age': 50, 'duration_months': 12, 'partial_return': None}),
    'decisions.horizon.person': lambda doc, who: doc['decisions']['horizon'].update(person=who),
    'decisions.retirement_age[].person': lambda doc, who: doc[
        'decisions']['retirement_age'][1].update(person=who),
    'equity_grants[].owner': _add('equity_grants', GRANT, 'owner'),
    'estate.life_insurance[].beneficiary': _policy('beneficiary'),
    'estate.life_insurance[].insured': _policy('insured'),
    'estate.life_insurance[].owner': _policy('owner'),
    'first_home_purchases[].buyer': _add('first_home_purchases', {'year': 2040}, 'buyer'),
    'gifts[].from': lambda doc, who: doc['gifts'][0].update({'from': who}),
    'gifts[].to': lambda doc, who: doc['gifts'][0].update(to=who),
    'installments[].owner': _add('installments', PLAN, 'owner'),
    'installments[].owner.joint[].person': _add_joint('installments', PLAN),
    'liabilities[].owner': lambda doc, who: by_id(
        doc, 'liabilities', 'car_loan_p2').update(owner=who),
    'liabilities[].owner.joint[].person': lambda doc, who: by_id(
        doc, 'liabilities', 'mortgage_main').update(owner=joint(('p1', 0.8), (who, 0.2))),
    'outside_people[].relationships[].person': lambda doc, who: doc.setdefault(
        'outside_people', []).append({'id': 'friend_a', 'relationship': 'friend', 'relationships': [
            {'type': 'parent_of', 'person': who}]}),
    'people[].relationships[].person': lambda doc, who: doc[
        'people'][0]['relationships'][1].update(person=who),
    'people[].study_periods[].transfer_to': lambda doc, who: doc['people'][2].update(
        study_periods=[{**STUDIES, 'transfer_to': who}]),
    'private_loans[].borrower': lambda doc, who: doc['private_loans'][0].update(borrower=who),
    'private_loans[].lender': lambda doc, who: doc['private_loans'][0].update(lender=who),
    'properties[].owner': _add('properties', COTTAGE, 'owner'),
    'properties[].owner.joint[].person': _add_joint('properties', COTTAGE),
    'registered_contributions[].beneficiary': _add(
        'registered_contributions', DEPOSIT, 'beneficiary'),
    'registered_contributions[].contributor': _add(
        'registered_contributions', DEPOSIT, 'contributor'),
}
ACCEPT_OUTSIDERS = {
    'accounts[].beneficiary', 'estate.life_insurance[].beneficiary',
    'outside_people[].relationships[].person', 'people[].study_periods[].transfer_to',
    'properties[].owner', 'properties[].owner.joint[].person'}
# These accept an outsider only for an RESP that nobody in the household holds (#877). Each
# entry of FIELDS leaves a household member on the account, or uses another kind of account.
ONLY_FOR_SOME_ACCOUNTS = {
    'accounts[].owner', 'accounts[].owner.joint[].person', 'accounts[].resp.subscribers[]'}


def schema_strings():
    """``(path, node)`` for every string the composed schema can hold.

    ``node`` merges what the schema says about it, through references.
    """
    schema = contract_schema.compose_schema()

    def walk(node, path, seen):
        if '$ref' in node:
            name = node['$ref'].removeprefix('#/$defs/')
            if name in seen:
                return
            merged = {**schema['$defs'][name], **{k: v for k, v in node.items() if k != '$ref'}}
            yield from walk(merged, path, seen | {name})
            return
        if node.get('type') == 'string':
            yield path, node
        for keyword in ('anyOf', 'oneOf', 'allOf'):
            for branch in node.get(keyword, []):
                yield from walk(branch, path, seen)
        for name, child in node.get('properties', {}).items():
            yield from walk(child, f'{path}.{name}' if path else name, seen)
        if isinstance(node.get('items'), dict):
            yield from walk(node['items'], path + '[]', seen)
        if isinstance(node.get('additionalProperties'), dict):
            yield from walk(node['additionalProperties'], path + '.*', seen)

    return list(walk(schema, '', frozenset()))


def test_every_person_field_of_the_schema_is_tried_here():
    named = {path for path, node in schema_strings() if REFERS_TO in node}
    assert named - {'people[].id'} == set(FIELDS)
    accepting = {path for path, node in schema_strings()
                 if node.get(REFERS_TO) == PEOPLE_OR_OUTSIDERS}
    assert accepting == ACCEPT_OUTSIDERS | ONLY_FOR_SOME_ACCOUNTS


def test_a_field_named_after_a_person_has_the_checked_type():
    """A plain string here would let a mistyped id through again."""
    words = {'person', 'owner', 'insured', 'beneficiary', 'beneficiaries', 'subscribers',
             'contributor', 'contributors', 'buyer', 'borrower', 'lender', 'from', 'to',
             'transfer_to', 'successor_holder', 'spouse', 'child', 'donor', 'holder', 'annuitant'}
    unchecked = [path for path, node in schema_strings()
                 if path.split('.')[-1].rstrip('[]') in words
                 and REFERS_TO not in node and node.get('format') != 'date']
    assert unchecked == []


@pytest.mark.parametrize('field', FIELDS)
def test_a_person_nobody_declares_is_refused(field):
    doc = example()
    FIELDS[field](doc, 'nobody_here')
    text = refusal(doc)
    declared = sorted(person['id'] for person in doc['people'] + doc.get('outside_people', []))
    lists = 'people[] or outside_people[]' if field in ACCEPT_OUTSIDERS | ONLY_FOR_SOME_ACCOUNTS else 'people[]'
    assert (f"names 'nobody_here', but no person with that id is declared in {lists}. "
            f"Declared: {declared}.") in text
    assert '(1 error)' in text


def test_a_horizon_that_names_nobody_no_longer_runs_ten_years():
    doc = example()
    doc['decisions']['horizon']['person'] = 'p11'
    assert refusal(doc) == (
        "Input contract failed validation (1 error):\n"
        "  - decisions/horizon/person: names 'p11', but no person with that id is declared in "
        f"people[]. Declared: {PEOPLE}.")


def test_every_undeclared_person_is_named_in_one_refusal():
    doc = example()
    doc['decisions']['horizon']['person'] = 'p11'
    doc['decisions']['retirement_age'][1]['person'] = 'p22'
    text = refusal(doc)
    assert '(2 errors)' in text and "'p11'" in text and "'p22'" in text


def test_another_mistake_beside_the_id_is_still_reported():
    doc = example()
    by_id(doc, 'accounts', 'joint_nonreg')['owner'] = joint(('p1', 0.8), ('p22', 5))
    text = refusal(doc)
    assert "accounts/6/owner/joint/1/person: names 'p22'" in text
    assert 'accounts/6/owner/joint/1/pct: 5 is greater than the maximum of 1' in text


@pytest.mark.parametrize('people', [None, [{'label': 'no id'}], ['p1']])
def test_a_malformed_people_list_is_the_only_thing_reported(people):
    doc = example()
    doc['people'] = people
    text = refusal(doc)
    assert 'people' in text and 'no person with that id' not in text


def test_a_document_that_is_not_an_object_is_refused():
    with pytest.raises(ContractValidationError, match="not of type 'object'"):
        contract_schema.validate_contract([])


# ── The same id twice ─────────────────────────────────────────────────────

def test_the_same_person_declared_twice_is_refused():
    doc = example()
    doc['people'].append({**copy.deepcopy(doc['people'][1]), 'birth_date': '1990-01-01'})
    assert ("people/4/id: 'p2' is already declared at people/1/id. Each person needs their own "
            "id.") in refusal(doc)


def test_the_same_outsider_declared_twice_is_refused():
    doc = example()
    outside(doc)
    doc['outside_people'] *= 2
    assert "outside_people/1/id: 'gm' is already declared at outside_people/0/id." in refusal(doc)


def test_a_household_member_is_not_an_outsider_too():
    doc = example()
    outside(doc, 'ca')
    assert "outside_people/0/id: 'ca' is already declared at people/2/id." in refusal(doc)


# ── People outside the household ──────────────────────────────────────────

@pytest.mark.parametrize('field, reason', [
    ('liabilities[].owner', "The program would count the whole debt as the couple's. Enter only "
     "the part that the couple owes, with the couple as its owner, or leave the debt out if they "
     "owe none of it (issue #696)."),
    ('liabilities[].owner.joint[].person', '(issue #696).'),
    ('estate.life_insurance[].owner', "enter each year's premium as a dated amount in "
     'cash_flows (issue #874).'),
    ('estate.life_insurance[].insured', '(issue #874).'),
    ('private_loans[].lender', 'Write this lender here as {"id": ..., "relationship": ...} '
     'instead.'),
    ('decisions.horizon.person', "The program can't follow a person outside the household here "
     'yet.')])
def test_an_outsider_is_refused_where_they_would_be_counted_wrongly(field, reason):
    doc = example()
    outside(doc)
    FIELDS[field](doc, 'gm')
    text = refusal(doc)
    assert "names 'gm' (grandparent), who is in outside_people[]. " in text
    assert reason in text


@pytest.mark.parametrize('field, account, reason', [
    ('accounts[].owner.joint[].person', 'joint_nonreg', "The program would count the whole "
     "account as the couple's. Enter only the couple's part of the balance and of its cost, "
     "with the couple as its owner, or leave the account out if they own none of it (issue "
     '#875).'),
    ('accounts[].resp.subscribers[]', 'family_resp', "It is also held by 'p1', who is in "
     "people[]. The program can't divide one RESP between the household and somebody outside "
     'it (issue #877).')])
def test_an_account_shared_with_an_outsider_is_refused(field, account, reason):
    doc = example()
    outside(doc)
    FIELDS[field](doc, 'gm')
    assert refusal(doc, ContractAdaptationError) == (
        f"Account '{account}' is partly or wholly held by 'gm' (grandparent), who is in "
        f"outside_people[]. {reason}")


def test_an_account_that_is_all_an_outsiders_can_be_left_out():
    doc = example()
    outside(doc)
    doc['accounts'].append(
        {**by_id(doc, 'accounts', 'p1_tfsa'), 'id': 'gm_tfsa', 'owner': 'gm'})
    text = refusal(doc, ContractAdaptationError)
    assert "'gm_tfsa' is partly or wholly held by 'gm' (grandparent)" in text
    assert 'or leave the account out if they own none of it' in text


@pytest.mark.parametrize('field', sorted(set(FIELDS) - ACCEPT_OUTSIDERS - ONLY_FOR_SOME_ACCOUNTS))
def test_no_other_field_accepts_an_outsider(field):
    doc = example()
    outside(doc)
    FIELDS[field](doc, 'gm')
    text = refusal(doc)
    assert "names 'gm' (grandparent), who is in outside_people[]. " in text and '(1 error)' in text


@pytest.mark.parametrize('field', sorted(ACCEPT_OUTSIDERS))
def test_an_outsider_is_accepted_where_they_are_counted_correctly(field):
    doc = example()
    outside(doc)
    FIELDS[field](doc, 'gm')
    input_contract.to_internal_config(doc)


def last_year(doc):
    config = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    return config, FamilySimulation(config, adapter=CanadaAdapter(config)).run()


def test_only_the_couples_part_of_a_shared_cottage_counts():
    shared, smaller = example(), example()
    outside(shared)
    shared['properties'].append(
        {**COTTAGE, 'owner': joint(('p1', 0.4), ('p2', 0.4), ('gm', 0.2))})
    smaller['properties'].append(
        {**COTTAGE, 'owner': joint(('p1', 0.5), ('p2', 0.5)), 'acb': 80_000,
         'value': {'amount': 160_000, 'as_of': '2026-06-30'}})
    (config, results), (expected_config, expected) = last_year(shared), last_year(smaller)
    assert results[-1].total_assets == pytest.approx(expected[-1].total_assets)
    assert config.estate_data == expected_config.estate_data


def test_a_tuition_credit_given_to_an_outsider_saves_the_couple_nothing():
    def run(who):
        doc = example()
        outside(doc)
        FIELDS['people[].study_periods[].transfer_to'](doc, who)
        return [year.after_tax_income for year in last_year(doc)[1]]
    nobody, parent, outsider = run(None), run('p1'), run('gm')
    assert outsider == nobody
    assert max(a - b for a, b in zip(parent, nobody)) == pytest.approx(700)


def test_the_home_cannot_be_shared_with_an_outsider_yet():
    doc = example()
    outside(doc)
    doc['properties'][0]['owner'] = joint(('p1', 0.8), ('gm', 0.2))
    text = refusal(doc, ContractAdaptationError)
    assert text.startswith("Property 'principal_residence' is partly or wholly owned by 'gm' "
                           "(grandparent), who is in outside_people[].")
    assert 'issue #768' in text


def test_a_shared_property_cannot_have_a_debt_on_it_yet():
    doc = example()
    outside(doc)
    doc['properties'].append({**COTTAGE, 'owner': joint(('p1', 0.8), ('gm', 0.2))})
    by_id(doc, 'liabilities', 'heloc_main')['collateral'] = 'cottage'
    text = refusal(doc, ContractAdaptationError)
    assert "The debt 'heloc_main' is secured by it" in text and 'issue #696' in text


def test_a_property_without_an_outsider_is_left_alone():
    """Passing means that the document loads without a refusal."""
    doc = example()
    outside(doc)
    input_contract.to_internal_config(doc)


@pytest.mark.parametrize('account', ['p2_fhsa', 'family_resp'])
def test_some_accounts_cannot_name_an_outsider_as_their_beneficiary_yet(account):
    doc = example()
    outside(doc)
    by_id(doc, 'accounts', account)['beneficiary'] = 'gm'
    text = refusal(doc, ContractAdaptationError)
    assert text.startswith(f"Account '{account}' names 'gm' (grandparent), who is in "
                           "outside_people[], as its beneficiary.")
    assert 'issue #876' in text


def test_an_adults_own_tuition_credit_cannot_go_to_an_outsider_yet():
    doc = example()
    outside(doc)
    doc['people'][1]['study_periods'] = [{**STUDIES, 'transfer_to': 'gm'}]
    text = refusal(doc, ContractAdaptationError)
    assert text.startswith("people['p2'].study_periods transfers the tuition credit to 'gm' "
                           "(grandparent), who is in outside_people[].")
    assert 'issue #880' in text
