"""Issue #880: a tuition credit only goes to somebody whom the law lets receive it.

Income Tax Act, sections 118.8 (spouse or common-law partner), 118.9 (parent or grandparent) and
252(2) (the spouse's parents and grandparents count too).
"""

import json
import os

import pytest

import input_contract
from contract_errors import ContractAdaptationError, ContractValidationError

EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       'examples', 'lifedraft', 'minimal-two-adult', 'input.json')
STUDIES = {'institution': 'round test college', 'program': 'arts', 'start_date': '2028-09-01',
           'end_date': '2032-05-01', 'tuition': 8_000}
PEOPLE = {'p1': 0, 'p2': 1, 'ca': 2, 'cb': 3}


def household(student, recipient, **parent_of):
    """The example, one student who gives their credit, and outsiders with their children."""
    with open(EXAMPLE, encoding='utf-8') as f:
        doc = json.load(f)
    doc['people'][PEOPLE[student]]['study_periods'] = [{**STUDIES, 'transfer_to': recipient}]
    doc['outside_people'] = [
        {'id': person, 'relationship': 'round test label',
         'relationships': [{'type': 'parent_of', 'person': child} for child in children]}
        for person, children in parent_of.items()]
    return doc


def refusal(doc, error=ContractAdaptationError):
    with pytest.raises(error) as caught:
        input_contract.to_internal_config(doc)
    return str(caught.value)


@pytest.mark.parametrize('student, recipient, parent_of', [
    ('ca', 'p1', {}),                             # their parent
    ('p2', 'p1', {}),                             # their spouse, whom p1 declares
    ('p1', 'p2', {}),                             # their spouse, whom they declare
    ('ca', 'gm', {'gm': ['p1']}),                 # their grandparent
    ('ca', 'ex', {'ex': ['ca']})])                # their other parent
def test_a_transfer_that_the_law_allows_is_accepted(student, recipient, parent_of):
    input_contract.to_internal_config(household(student, recipient, **parent_of))


def test_a_parents_spouse_counts_as_a_parent():
    """A document may name a child under one parent only."""
    doc = household('ca', 'p2')
    doc['people'][1]['relationships'] = []
    input_contract.to_internal_config(doc)


@pytest.mark.parametrize('student, recipient, parent_of', [
    ('p1', 'gm', {'gm': ['p1']}),                 # their parent
    ('p2', 'gm', {'gm': ['p1']}),                 # their spouse's parent
    ('p2', 'gg', {'gg': ['gm'], 'gm': ['p1']})])  # their spouse's grandparent
def test_an_adults_transfer_outside_the_household_is_allowed_but_not_counted_yet(
        student, recipient, parent_of):
    text = refusal(household(student, recipient, **parent_of))
    assert 'The program would keep the credit' in text and '(issue #880)' in text


@pytest.mark.parametrize('student, recipient', [
    ('ca', 'cb'),                                 # a sibling
    ('p2', 'ca'),                                 # their child
    ('p2', 'p2')])                                # themselves
def test_a_transfer_inside_the_household_that_the_law_does_not_allow_is_refused(
        student, recipient):
    assert refusal(household(student, recipient)) == (
        f"people['{student}'].study_periods transfers the tuition credit to '{recipient}'. The "
        "law only allows a transfer to the student's spouse, parent or grandparent, and the "
        f"document's relationships don't make '{recipient}' one of them. Set transfer_to to null, "
        "or add the missing relationship (issue #880).")


@pytest.mark.parametrize('student, recipient, parent_of', [
    ('ca', 'friend_a', {'friend_a': []}),
    ('p2', 'friend_a', {'friend_a': []}),
    ('cb', 'ex', {'ex': ['ca']}),                 # the parent of another child only
    ('ca', 'gg', {'gg': ['gm'], 'gm': ['p1']})])  # a great-grandparent
def test_a_transfer_to_an_outsider_whom_the_law_does_not_allow_is_refused(
        student, recipient, parent_of):
    assert refusal(household(student, recipient, **parent_of)) == (
        f"people['{student}'].study_periods transfers the tuition credit to '{recipient}' (round "
        "test label), who is in outside_people[]. The law only allows a transfer to the student's "
        f"spouse, parent or grandparent, and the document doesn't say that '{recipient}' is one of "
        'them. If they are, add {"type": "parent_of", "person": ...} to their relationships. If '
        'not, set transfer_to to null (issue #880).')


def test_every_study_period_is_checked():
    doc = household('ca', 'p1')
    doc['people'][2]['study_periods'].append(
        {**STUDIES, 'start_date': '2033-09-01', 'end_date': '2034-05-01', 'transfer_to': 'cb'})
    assert "transfers the tuition credit to 'cb'" in refusal(doc)


def circle(*people):
    names = ' -> '.join(repr(person) for person in people)
    return (f'The parent_of relationships go in a circle: {names}. Nobody can be their own '
            'ancestor. Correct one of them.')


def test_nobody_outside_is_their_own_ancestor():
    assert refusal(household('ca', 'p1', gm=['gm'])) == circle('gm', 'gm')
    assert refusal(household('ca', 'p1', aa=['bb'], bb=['aa'])) in (
        circle('aa', 'bb', 'aa'), circle('bb', 'aa', 'bb'))


def test_nobody_in_the_household_is_their_own_ancestor():
    itself, each_other = household('ca', 'p1'), household('ca', 'p1')
    itself['people'][0]['relationships'].append({'type': 'parent_of', 'person': 'p1'})
    each_other['people'][2]['relationships'].append({'type': 'parent_of', 'person': 'p1'})
    assert refusal(itself) == circle('p1', 'p1')
    assert refusal(each_other) in (circle('p1', 'ca', 'p1'), circle('ca', 'p1', 'ca'))


def test_a_circle_cannot_go_through_both_lists():
    """Somebody in the household can't be declared as an outsider's parent."""
    doc = household('ca', 'p1', gm=['p1'])
    doc['people'][2]['relationships'].append({'type': 'parent_of', 'person': 'gm'})
    assert "people/2/relationships/0/person: names 'gm'" in refusal(doc, ContractValidationError)


def test_an_outsider_only_declares_whose_parent_they_are():
    doc = household('ca', 'p1', gm=['p1'])
    doc['outside_people'][0]['relationships'][0]['type'] = 'spouse_of'
    assert "outside_people/0/relationships/0/type: 'parent_of' was expected" in refusal(
        doc, ContractValidationError)
