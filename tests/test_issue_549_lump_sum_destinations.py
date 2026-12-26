"""Issue #549: one dated lump sum, compared across every destination.

All engine assertions drive the real contract boundary and FamilySimulation.run().
Figures and role-based ids are fabricated (DP#4/DP#15).
"""

import copy
import json
import os

import pytest

import sweep
from contract_errors import ContractAdaptationError, ContractValidationError
from contract_schema import validate_contract
from input_contract import to_internal_config
from objective import get_objective
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy


_BASE = os.path.join(os.path.dirname(__file__), '..', 'examples', 'lifedraft',
                     'single-run-two-adult', 'input.json')
AMOUNT = 5000
DATE = '2027-03-01'
YEAR_INDEX = 1


def _doc(*contributions):
    with open(_BASE) as fh:
        doc = json.load(fh)
    if contributions:
        doc['registered_contributions'] = copy.deepcopy(list(contributions))
    return doc


def _arm(account, *, source='savings', beneficiary=None, **over):
    arm = {
        'id': 'lump', 'contributor': 'p1', 'account': account,
        'date': DATE, 'amount': AMOUNT, 'source': source,
    }
    if account in ('p1_rrsp', 'spousal_rrsp_p2'):
        arm['deduction_timing'] = 'contribution_year'
    if beneficiary is not None:
        arm['beneficiary'] = beneficiary
    arm.update(over)
    return arm


def _non_reg_strategy():
    return AllocationStrategy(
        name='non_reg_only', rrsp_pct=0.0, spousal_rrsp_pct=0.0,
        tfsa_pct=0.0, fhsa_pct=0.0, resp_pct=0.0, non_reg_pct=1.0,
        spousal_splitting=False)


def _run(doc, strategy=None):
    cfg = SimulationConfig.from_dict(to_internal_config(doc))
    sim = FamilySimulation(cfg, strategy=strategy or _non_reg_strategy())
    return cfg, sim, sim.run()


def test_rrsp_savings_contribution_replaces_savings_instead_of_adding_cash():
    _, _, baseline = _run(_doc())
    _, _, rows = _run(_doc(_arm('p1_rrsp')))
    year = rows[YEAR_INDEX]
    assert year.contributions['primary_rrsp'] == pytest.approx(
        baseline[YEAR_INDEX].contributions['primary_rrsp'] + AMOUNT)
    assert year.contributions_total == pytest.approx(
        baseline[YEAR_INDEX].contributions_total)


def test_spousal_rrsp_savings_contribution_keeps_the_deduction_election():
    _, _, baseline = _run(_doc())
    cfg, _, rows = _run(_doc(_arm('spousal_rrsp_p2')))
    entry = cfg.registered_contributions[0]
    assert (entry['role'], entry['deduct_from_year']) == ('spousal', 2027)
    year = rows[YEAR_INDEX]
    assert year.contributions['spousal_rrsp'] == pytest.approx(
        baseline[YEAR_INDEX].contributions['spousal_rrsp'] + AMOUNT)
    assert year.contributions_total == pytest.approx(
        baseline[YEAR_INDEX].contributions_total)


def test_tfsa_savings_contribution_lands_without_a_deduction():
    _, _, baseline = _run(_doc())
    _, _, rows = _run(_doc(_arm('p1_tfsa')))
    year = rows[YEAR_INDEX]
    assert year.contributions['primary_tfsa'] == pytest.approx(
        baseline[YEAR_INDEX].contributions['primary_tfsa'] + AMOUNT)
    # A TFSA contribution takes no deduction: its own amount never adds RRSP
    # tax savings (the pre-existing annual-allocation rebalance can move the
    # other slots, so the exact baseline figure is not the invariant here).
    assert year.rrsp_tax_savings <= baseline[YEAR_INDEX].rrsp_tax_savings
    assert year.contributions_total == pytest.approx(
        baseline[YEAR_INDEX].contributions_total)


def test_non_reg_external_contribution_adds_fmv_and_acb_at_book_value():
    _, _, baseline = _run(_doc())
    _, _, rows = _run(_doc(_arm('joint_nonreg', source='external')))
    year = rows[YEAR_INDEX]
    assert year.contributions['non_reg'] == pytest.approx(
        baseline[YEAR_INDEX].contributions['non_reg'] + AMOUNT)
    assert year.contributions_total == pytest.approx(
        baseline[YEAR_INDEX].contributions_total + AMOUNT)
    assert year.non_reg_acb >= baseline[YEAR_INDEX].non_reg_acb + AMOUNT
    assert year.non_reg_balance >= baseline[YEAR_INDEX].non_reg_balance + AMOUNT


def test_non_reg_savings_contribution_is_carved_not_added():
    _, _, baseline = _run(_doc())
    _, _, savings = _run(_doc(_arm('joint_nonreg')))
    _, _, external = _run(_doc(_arm('joint_nonreg', source='external')))
    assert savings[YEAR_INDEX].contributions_total == pytest.approx(
        baseline[YEAR_INDEX].contributions_total)
    assert external[YEAR_INDEX].contributions_total == pytest.approx(
        baseline[YEAR_INDEX].contributions_total + AMOUNT)
    assert savings[YEAR_INDEX].non_reg_acb >= baseline[YEAR_INDEX].non_reg_acb


def test_resp_names_one_beneficiary_and_honours_declared_grant_history():
    doc = _doc(_arm('family_resp', source='external', beneficiary='cb'))
    account = next(a for a in doc['accounts'] if a['id'] == 'family_resp')
    account['balance']['amount'] = 70000
    account['resp']['cesg_received'] = 14000
    account['resp']['qesi_received'] = 7000
    for history in account['resp']['beneficiary_history']:
        history['grants'] = [{
            'year': 2025, 'cesg_received': 7000,
            'qesi_received': 3500, 'clb_received': 0,
        }]

    cfg, sim, rows = _run(doc)
    children = {c['id']: i for i, c in enumerate(cfg.children)}
    target = sim.resp_children[children['cb']]
    sibling = sim.resp_children[children['ca']]

    assert rows[YEAR_INDEX].contributions['resp'] == pytest.approx(AMOUNT)
    # The existing pooled opening history keeps its existing even split; the
    # dated contribution is added only to its named beneficiary.
    assert target.total_contributions == pytest.approx(16000 + AMOUNT)
    assert sibling.total_contributions == pytest.approx(16000)
    # With $7,000 already received, only the $200/$100 lifetime remainders pay.
    assert target.total_cesg_received == pytest.approx(7200)
    assert target.total_qesi_received == pytest.approx(3600)
    assert sibling.total_cesg_received == pytest.approx(7000)
    assert sibling.total_qesi_received == pytest.approx(3500)


def test_loan_principal_is_an_arm_of_the_same_savings_funded_declaration():
    doc = _doc(_arm('heloc_main'))
    liability = next(x for x in doc['liabilities'] if x['id'] == 'heloc_main')
    liability['balance']['amount'] = 60000
    _, _, baseline = _run(_doc())
    cfg, _, rows = _run(doc)
    assert cfg.registered_contributions == []
    assert [(p['id'], p['amount'], p['source'])
            for p in cfg.loan_prepayments] == [('lump', AMOUNT, 'savings')]
    year = rows[YEAR_INDEX]
    assert year.loan_prepayment == pytest.approx(AMOUNT)
    assert year.contributions_total == pytest.approx(
        baseline[YEAR_INDEX].contributions_total - AMOUNT)


@pytest.mark.parametrize('arm, error, match', [
    (_arm('family_resp'), ContractAdaptationError, 'beneficiary'),
    (_arm('family_resp', beneficiary='p1'), ContractAdaptationError,
     'not a declared beneficiary'),
    (_arm('family_resp', contributor='ca', beneficiary='cb'), ContractAdaptationError, 'subscriber'),
    (_arm('p1_tfsa', beneficiary='cb'), ContractAdaptationError, 'beneficiary'),
    (_arm('joint_nonreg', contributor='ca'), ContractAdaptationError, 'owned by'),
    (_arm('joint_nonreg', beneficiary='cb'), ContractAdaptationError, 'beneficiary'),
    (_arm('joint_nonreg', deduction_timing='contribution_year'),
     ContractAdaptationError, 'not deductible'),
    (_arm('heloc_main', source='external'), ContractAdaptationError, 'savings'),
    (_arm('heloc_main', deduction_timing='contribution_year'),
     ContractAdaptationError, 'inert field'),
])
def test_unbookable_or_ambiguous_arms_are_refused(arm, error, match):
    doc = _doc(arm)
    if arm['account'] == 'heloc_main':
        liability = next(x for x in doc['liabilities'] if x['id'] == 'heloc_main')
        liability['balance']['amount'] = 60000
    validate_contract(doc)
    with pytest.raises(error, match=match):
        to_internal_config(doc)


def test_a_resp_beneficiary_nobody_declares_is_refused():
    with pytest.raises(ContractValidationError) as refusal:
        to_internal_config(_doc(_arm('family_resp', beneficiary='nobody')))
    assert ("registered_contributions/0/beneficiary: names 'nobody', but no person with that id "
            "is declared in people[].") in str(refusal.value)


def test_resp_amount_above_the_lifetime_limit_is_refused():
    doc = _doc(_arm('family_resp', beneficiary='cb'))
    account = next(a for a in doc['accounts'] if a['id'] == 'family_resp')
    account['balance']['amount'] = 120000
    account['resp']['contributions_total'] = 99000
    for history in account['resp']['beneficiary_history']:
        history['contributions'] = [{'year': 2025, 'amount': 49500}]
    with pytest.raises(ValueError, match='lifetime contribution room'):
        _run(doc)


def test_savings_shortfall_across_destinations_is_refused_once():
    with pytest.raises(ValueError, match='declared savings uses'):
        _run(_doc(_arm('joint_nonreg', amount=60000)))


def test_internal_sources_outside_the_contract_are_refused():
    from contract_contributions import SOURCES
    from declared_contributions import declared_for_year
    from loan_prepayment import carve_from_savings

    assert SOURCES == ('savings', 'external')
    with pytest.raises(ValueError, match='only savings and external'):
        declared_for_year([{
            'id': 'x', 'year': 2027, 'plan': 'non_reg',
            'role': 'household', 'amount': 1.0, 'source': 'gift'}], 2027, 2026)
    with pytest.raises(ValueError, match='only savings and external'):
        carve_from_savings(100.0, [], 2027, [{
            'id': 'x', 'year': 2027, 'amount': 1.0, 'source': 'gift'}])


def test_funding_source_is_explicitly_required():
    arm = _arm('p1_tfsa')
    del arm['source']
    with pytest.raises(ContractValidationError, match='source'):
        validate_contract(_doc(arm))


def _adapter_defence_doc(**over):
    arm = {
        'id': 'x', 'contributor': 'p1', 'account': 'a',
        'date': '2027-01-01', 'amount': 1, 'source': 'external',
    }
    arm.update(over)
    return arm


def test_adapter_defence_refuses_an_unknown_source_without_the_schema():
    from contract_contributions import map_registered_contributions
    doc = _doc(_adapter_defence_doc(source='gift'))
    with pytest.raises(ContractAdaptationError, match='every amount must state'):
        map_registered_contributions(doc, 'p1', 'p2', None)


def test_adapter_defence_refuses_an_external_or_unrelated_loan_payer():
    from contract_contributions import map_registered_contributions
    doc = _doc(_adapter_defence_doc(account='heloc_main'))
    with pytest.raises(ContractAdaptationError, match='savings only'):
        map_registered_contributions(doc, 'p1', 'p2', None)
    doc = _doc(_adapter_defence_doc(account='heloc_main', contributor='ca', source='savings'))
    with pytest.raises(ContractAdaptationError, match='neither the primary'):
        map_registered_contributions(doc, 'p1', 'p2', None)


def test_adapter_defence_refuses_a_beneficiary_missing_from_people_or_birth_date():
    from contract_contributions import map_registered_contributions
    arm = _arm('family_resp', beneficiary='cb')
    doc = _doc(arm)
    doc['people'] = [p for p in doc['people'] if p['id'] != 'cb']
    with pytest.raises(ContractAdaptationError, match='not a declared person'):
        map_registered_contributions(doc, 'p1', 'p2', None)

    doc = _doc(arm)
    child = next(p for p in doc['people'] if p['id'] == 'cb')
    child['birth_date'] = None
    with pytest.raises(ContractAdaptationError, match='no birth_date'):
        map_registered_contributions(doc, 'p1', 'p2', None)


def _resp_strategy():
    return AllocationStrategy(
        name='resp_only', rrsp_pct=0.0, spousal_rrsp_pct=0.0,
        tfsa_pct=0.0, fhsa_pct=0.0, resp_pct=1.0, non_reg_pct=0.0,
        spousal_splitting=False)


def test_an_over_declared_resp_amount_does_not_zero_a_siblings_grant_room():
    def sibling_after(amount):
        doc = _doc(_arm('family_resp', source='external', beneficiary='cb',
                        amount=amount))
        child_a = next(p for p in doc['people'] if p['id'] == 'ca')
        child_a['birth_date'] = '2015-04-22'
        cfg, sim, _ = _run(doc, strategy=_resp_strategy())
        index = next(i for i, c in enumerate(cfg.children) if c['id'] == 'ca')
        return sim.resp_children[index]

    sibling_at_cap = sibling_after(5000)
    sibling_after_overdeclaration = sibling_after(10000)
    assert sibling_after_overdeclaration.total_cesg_received == pytest.approx(
        sibling_at_cap.total_cesg_received)
    assert sibling_after_overdeclaration.total_cesg_received > 3200


def test_resp_child_models_must_stay_aligned_with_config_children():
    cfg = SimulationConfig.from_dict(to_internal_config(
        _doc(_arm('family_resp', beneficiary='cb'))))
    sim = FamilySimulation(cfg, strategy=_resp_strategy())
    sim._lazy_resp_children = sim.resp_children[:-1]
    with pytest.raises(ValueError, match='must stay aligned'):
        sim.run()


def _sweep_arms():
    return [
        _arm('p1_rrsp'),
        _arm('spousal_rrsp_p2'),
        _arm('p1_tfsa'),
        _arm('family_resp', beneficiary='cb'),
        _arm('joint_nonreg'),
        _arm('heloc_main'),
    ]


@pytest.mark.parametrize('objective_name', ['max_after_tax_estate', 'max_net_benefit'])
def test_one_sweep_ranks_every_destination_and_names_each_one(objective_name):
    arms = _sweep_arms()
    doc = _doc(arms[0])
    liability = next(x for x in doc['liabilities'] if x['id'] == 'heloc_main')
    liability['balance']['amount'] = 60000
    axis = 'registered_contributions.0'
    doc['sensitivity']['sweeps'] = {axis: copy.deepcopy(arms)}
    validate_contract(doc)

    rows = sweep.run_axis_sweep(doc, axis, arms,
                                objective=get_objective(objective_name))
    assert [row['value'] for row in rows] == arms
    assert [row['value']['account'] for row in rows] == [
        'p1_rrsp', 'spousal_rrsp_p2', 'p1_tfsa', 'family_resp',
        'joint_nonreg', 'heloc_main']
    assert all(row['winner_objective_score'] is not None for row in rows)
    assert rows[0]['winner_objective_score'] != pytest.approx(
        rows[4]['winner_objective_score'])
