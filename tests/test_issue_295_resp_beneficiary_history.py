"""Issue #295: declared per-beneficiary RESP history decides the 16/17 gate.

All engine assertions cross the input contract and drive FamilySimulation.run().
Figures and role-based ids are fabricated (DP#4/DP#15).
"""

import copy

import pytest

from contract_errors import ContractAdaptationError, ContractValidationError
from test_issue_549_lump_sum_destinations import _arm, _doc, _run


CONTRIBUTION_YEARS = tuple(range(2015, 2024))
ANNUAL_CONTRIBUTION = 2_500
ANNUAL_CESG = 500


def _history(beneficiary):
    """Nine equal years: $22,500 contributed and $4,500 of CESG per child."""
    return {
        'beneficiary': beneficiary,
        'contributions': [
            {'year': year, 'amount': ANNUAL_CONTRIBUTION}
            for year in CONTRIBUTION_YEARS
        ],
        'grants': [
            {'year': year, 'cesg_received': ANNUAL_CESG,
             'qesi_received': 0, 'clb_received': 0}
            for year in CONTRIBUTION_YEARS
        ],
    }


def _equal_history_doc():
    """A 17-year-old and a 16-year-old with identical declared histories."""
    doc = _doc(_arm(
        'family_resp', source='external', beneficiary='cb',
        amount=5_000, date='2026-12-01'))
    people = {p['id']: p for p in doc['people']}
    people['ca']['birth_date'] = '2009-01-01'  # 17 in 2026
    people['cb']['birth_date'] = '2010-01-01'  # 16, then 17 in 2027

    account = next(a for a in doc['accounts'] if a['id'] == 'family_resp')
    account['balance']['amount'] = 54_000
    account['resp'].update({
        'contributions_total': 45_000,
        'cesg_received': 9_000,
        'qesi_received': 0,
        'clb_received': 0,
        'beneficiary_history': [_history('ca'), _history('cb')],
    })
    return doc


def test_named_contribution_uses_the_younger_beneficiarys_declared_history():
    """$5,000 buys $1,000 of basic catch-up CESG for the 16-year-old only.

    The $4,500 already received leaves $2,700 of the $7,200 lifetime grant;
    nine years at $2,500 also satisfy both forms of the pre-15 condition.
    """
    cfg, sim, rows = _run(_equal_history_doc())
    children = {c['id']: i for i, c in enumerate(cfg.children)}
    older = sim.resp_children[children['ca']]
    younger = sim.resp_children[children['cb']]

    assert rows[0].contributions['resp'] == pytest.approx(5_000)
    assert younger.total_contributions == pytest.approx(27_500)
    assert older.total_contributions == pytest.approx(22_500)
    assert younger.total_cesg_received == pytest.approx(5_500)
    assert older.total_cesg_received == pytest.approx(4_500)


def test_missing_history_names_the_field_instead_of_failing_the_condition():
    """An undeclared history is absent data, not a failed statutory test."""
    doc = _equal_history_doc()
    account = next(a for a in doc['accounts'] if a['id'] == 'family_resp')
    del account['resp']['beneficiary_history']

    with pytest.raises(ContractAdaptationError) as refused:
        _run(doc)
    message = str(refused.value)
    assert 'beneficiary_history' in message
    assert 'contributions' in message
    assert 'not met' not in message.lower()


def test_declared_history_that_fails_the_test_contributes_but_earns_no_grant():
    """Distinguish 'declared and unmet' from 'not declared'."""
    doc = _equal_history_doc()
    account = next(a for a in doc['accounts'] if a['id'] == 'family_resp')
    younger = next(h for h in account['resp']['beneficiary_history']
                   if h['beneficiary'] == 'cb')
    younger['contributions'] = [
        {'year': 2021, 'amount': 100},
        {'year': 2022, 'amount': 100},
        {'year': 2023, 'amount': 100},
    ]
    account['resp']['contributions_total'] = 22_800
    account['balance']['amount'] = 31_800

    cfg, sim, rows = _run(doc)
    index = next(i for i, c in enumerate(cfg.children) if c['id'] == 'cb')
    child = sim.resp_children[index]
    assert rows[0].contributions['resp'] == pytest.approx(5_000)
    assert child.total_contributions == pytest.approx(5_300)
    assert child.total_cesg_received == pytest.approx(4_500)


def test_account_totals_must_agree_with_the_declared_beneficiary_history():
    doc = _equal_history_doc()
    account = next(a for a in doc['accounts'] if a['id'] == 'family_resp')
    account['resp']['cesg_received'] += 1

    with pytest.raises(ContractAdaptationError, match='beneficiary_history sums'):
        _run(doc)


def test_declared_history_clears_the_pre_projection_room_caveat():
    from input_contract import to_internal_config
    from model_fidelity import active_approximations

    cfg = to_internal_config(_equal_history_doc())
    active = {a.id for a in active_approximations(cfg, None)}
    assert 'resp_grant_room_accrues_only_inside_the_projection' not in active


def _resp_account(doc):
    return next(a for a in doc['accounts'] if a['id'] == 'family_resp')


def test_history_must_be_declared_on_every_resp_account():
    doc = _equal_history_doc()
    second = copy.deepcopy(_resp_account(doc))
    second['id'] = 'second_resp'
    del second['resp']['beneficiary_history']
    doc['accounts'].append(second)

    with pytest.raises(ContractAdaptationError, match='missing on'):
        _run(doc)


def test_duplicate_account_beneficiaries_are_refused():
    doc = _equal_history_doc()
    account = _resp_account(doc)
    account['resp']['beneficiaries'].append('ca')

    with pytest.raises(ContractAdaptationError, match='more than once'):
        _run(doc)


def test_history_cannot_name_a_non_beneficiary():
    doc = _equal_history_doc()
    account = _resp_account(doc)
    account['resp']['beneficiary_history'].append(_history('p1'))

    with pytest.raises(ContractAdaptationError, match='not a declared beneficiary'):
        _run(doc)


def test_duplicate_beneficiary_history_is_refused():
    doc = _equal_history_doc()
    account = _resp_account(doc)
    account['resp']['beneficiary_history'].append(_history('ca'))

    with pytest.raises(ContractAdaptationError, match='declares .ca. more than once'):
        _run(doc)


def test_every_account_beneficiary_needs_a_history_entry():
    doc = _equal_history_doc()
    account = _resp_account(doc)
    account['resp']['beneficiary_history'] = [
        row for row in account['resp']['beneficiary_history']
        if row['beneficiary'] != 'cb']

    with pytest.raises(ContractAdaptationError, match='does not name'):
        _run(doc)


def test_history_beneficiary_must_be_a_declared_person():
    doc = _equal_history_doc()
    doc['registered_contributions'] = []
    account = _resp_account(doc)
    account['resp']['beneficiaries'] = ['ca', 'nobody']
    next(row for row in account['resp']['beneficiary_history']
         if row['beneficiary'] == 'cb')['beneficiary'] = 'nobody'

    with pytest.raises(ContractValidationError) as refusal:
        _run(doc)
    for field in ('beneficiaries/1', 'beneficiary_history/1/beneficiary'):
        assert (f"resp/{field}: names 'nobody', but no person with that id is declared in "
                "people[].") in str(refusal.value)


def test_history_beneficiary_must_have_a_birth_date():
    doc = _equal_history_doc()
    next(person for person in doc['people'] if person['id'] == 'ca')['birth_date'] = None

    with pytest.raises(ContractAdaptationError,
                       match="names 'ca', who is not a declared person with a birth_date"):
        _run(doc)


def test_named_contribution_without_history_keeps_the_pooled_opening_split():
    """Issue #549's pooled opening path still runs when no history is declared.

    The named child is 13, so no 16/17 history is required; the absent per-child
    history keeps the existing even split of the account's opening totals.
    """
    doc = _doc(_arm('family_resp', source='external', beneficiary='cb'))
    account = _resp_account(doc)
    del account['resp']['beneficiary_history']

    cfg, sim, _ = _run(doc)
    index = next(i for i, c in enumerate(cfg.children) if c['id'] == 'ca')
    child = sim.resp_children[index]
    assert child.total_contributions == pytest.approx(16_000)
    assert child.total_cesg_received == pytest.approx(3_200)
    assert child.total_qesi_received == pytest.approx(1_600)


def test_contract_shaped_accounts_do_not_break_the_room_caveat():
    from model_fidelity import FidelityContext, active_approximations

    cfg = {
        'family': {'children': [{'id': 'child_a', 'birth_year': 2015}]},
        'accounts': [],  # contract shape: a list, not the internal dict
        'assumptions': {'start_year': 2026},
    }
    entry = next(a for a in active_approximations(cfg, None)
                 if a.id == 'resp_grant_room_accrues_only_inside_the_projection')
    assert entry.findings_for(FidelityContext(cfg=cfg))


def test_history_lookup_accepts_the_child_id_or_name():
    from countries.canada.adapter import CanadaAdapter

    history = _empty_mapped_history('child_a')
    found, reaches_back = CanadaAdapter().resp_beneficiary_history(
        {'id': 'ca', 'name': 'child_a'}, {'child_a': history}, 2026)
    assert found is history
    assert reaches_back is True


def test_declared_history_named_by_child_label_clears_the_model_caveat():
    from model_fidelity import (
        FidelityContext, all_approximations,)

    cfg = {
        'family': {'children': [
            {'id': 'ca', 'name': 'child_a', 'birth_year': 2015}]},
        'accounts': {'resp_composition': {'beneficiary_history': {
            'child_a': _empty_mapped_history('child_a')}}},
        'assumptions': {'start_year': 2026},
    }
    entry = next(a for a in all_approximations()
                 if a.id == 'resp_grant_room_accrues_only_inside_the_projection')
    assert not entry.findings_for(FidelityContext(cfg=cfg))


def _empty_mapped_history(beneficiary):
    return {
        'beneficiary': beneficiary,
        'contribution_years': [[2020, 2_500]],
        'total_contributions': 2_500.0,
        'total_before_age_15': 2_500.0,
        'total_cesg_received': 500.0,
        'total_qesi_received': 0.0,
        'total_clb_received': 0.0,
    }
