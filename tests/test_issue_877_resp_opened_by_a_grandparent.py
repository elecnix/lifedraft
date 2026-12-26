"""Issue #877: an RESP that a grandparent opened isn't the couple's money.

A grandparent keeps the contributions they paid in, so the plan stays out of the couple's figures.
The limits are the child's, whoever opened the plan: 50,000 of contributions, 7,200 of federal
grants, and the test at 16 and 17. So its history still counts.
"""

import copy
from datetime import date

import pytest

import input_contract
import model_fidelity
from contract_errors import ContractAdaptationError
from next_action import cesg_eligibility_actions
from test_issue_295_resp_beneficiary_history import _equal_history_doc
from test_issue_549_lump_sum_destinations import _run

GRANDPARENT = {'id': 'gm', 'relationship': 'grandparent'}
FORMER_SPOUSE = {'id': 'xs', 'relationship': 'former spouse'}


def plan(doc, account_id='family_resp'):
    return next(account for account in doc['accounts'] if account['id'] == account_id)


def held_by(account, *people):
    account['owner'] = (people[0] if len(people) == 1 else
                        {'joint': [{'person': who, 'pct': 1 / len(people)} for who in people]})
    account['resp']['subscribers'] = list(people)


def grandparents_plan(own_plan=True):
    """The plan of #295's test, 54,000 with 22,500 paid in for each child, now a grandparent's.

    The couple's own plan is new and empty. It receives the 5,000 paid in for the younger child.
    """
    doc = _equal_history_doc()
    doc['outside_people'] = [GRANDPARENT, FORMER_SPOUSE]
    theirs = plan(doc)
    ours = copy.deepcopy(theirs)
    theirs['id'] = 'gm_resp'
    held_by(theirs, 'gm')
    if own_plan:
        ours['balance']['amount'] = 0
        ours['resp'].update(contributions_total=0, cesg_received=0, qesi_received=0,
                            clb_received=0, beneficiary_history=[
                                {'beneficiary': child, 'contributions': [], 'grants': []}
                                for child in ('ca', 'cb')])
        doc['accounts'].append(ours)
    else:
        doc['registered_contributions'] = []
    return doc


def test_the_money_of_the_plan_stays_out_of_the_couples_figures():
    accounts = input_contract.to_internal_config(grandparents_plan())['accounts']
    assert accounts['resp_current_balance'] == 0
    assert {part: amount for part, amount in accounts['resp_composition'].items()
            if part != 'beneficiary_history'} == {
        'total_contributions': 0, 'total_cesg_received': 0, 'total_qesi_received': 0,
        'investment_earnings': 0}

    theirs, couples = _run(grandparents_plan())[2], _run(_equal_history_doc())[2]
    assert couples[0].total_assets - theirs[0].total_assets > 54_000
    assert sum(row.resp_pse_paid for row in couples) == pytest.approx(50_000, abs=0.01)
    assert sum(row.resp_pse_paid for row in theirs) == pytest.approx(5_000, abs=0.01)


def test_only_the_couples_plan_is_counted_when_both_exist():
    doc = grandparents_plan()
    ours = plan(doc)
    ours['balance']['amount'] = 1_300
    ours['resp'].update(contributions_total=1_000, cesg_received=200)
    ours['resp']['beneficiary_history'][1].update(
        contributions=[{'year': 2024, 'amount': 1_000}],
        grants=[{'year': 2024, 'cesg_received': 200, 'qesi_received': 0, 'clb_received': 0}])
    accounts = input_contract.to_internal_config(doc)['accounts']
    assert accounts['resp_current_balance'] == 1_300
    composition = accounts['resp_composition']
    assert (composition['total_contributions'], composition['total_cesg_received'],
            composition['investment_earnings']) == (1_000, 200, 100)
    younger = composition['beneficiary_history']['cb']
    assert (younger['total_contributions'], younger['total_cesg_received']) == (23_500, 4_700)


def counters(doc):
    config, sim, _ = _run(doc)
    return {child['id']: (state.total_contributions, state.total_cesg_received)
            for child, state in zip(config.children, sim.resp_children)}


def test_each_childs_limits_are_the_same_as_when_the_couple_held_the_plan():
    """The 5,000 earns 1,000: the test at 16 passes on the grandparent's contributions."""
    assert counters(grandparents_plan()) == counters(_equal_history_doc()) == {
        'ca': (22_500, 4_500), 'cb': (27_500, 5_500)}


def test_a_child_whose_grandparent_used_every_grant_gets_none_from_the_couples_plan():
    doc = grandparents_plan()
    theirs = plan(doc, 'gm_resp')
    for grant in theirs['resp']['beneficiary_history'][1]['grants']:
        grant['cesg_received'] = 800
    theirs['resp']['cesg_received'] = 4_500 + 7_200
    assert counters(doc)['cb'] == (27_500, 7_200)


def test_a_household_whose_only_plan_is_a_grandparents_can_be_loaded():
    """Leaving the plan out was refused: a child of 16 needs a declared history."""
    doc = grandparents_plan(own_plan=False)
    accounts = input_contract.to_internal_config(doc)['accounts']
    assert accounts['resp_current_balance'] == 0
    assert set(accounts['resp_composition']['beneficiary_history']) == {'ca', 'cb'}
    assert all(row.resp_balance == 0 for row in _run(doc)[2])


def test_two_people_outside_the_household_can_hold_the_plan_together():
    doc = grandparents_plan()
    doc['outside_people'].append({'id': 'gf', 'relationship': 'grandparent'})
    held_by(plan(doc, 'gm_resp'), 'gm', 'gf')
    assert input_contract.to_internal_config(doc)['accounts']['resp_current_balance'] == 0


# ── What is refused ───────────────────────────────────────────────────────

def refusal(doc):
    with pytest.raises(ContractAdaptationError) as caught:
        input_contract.to_internal_config(doc)
    return str(caught.value)


def test_a_plan_held_with_somebody_of_the_household_is_refused():
    doc = grandparents_plan()
    held_by(plan(doc, 'gm_resp'), 'p1', 'xs')
    assert refusal(doc) == (
        "Account 'gm_resp' is partly or wholly held by 'xs' (former spouse), who is in "
        "outside_people[]. It is also held by 'p1', who is in people[]. The program can't divide "
        "one RESP between the household and somebody outside it (issue #877).")


def test_a_plan_without_its_history_is_refused():
    doc = grandparents_plan()
    del plan(doc, 'gm_resp')['resp']['beneficiary_history']
    assert refusal(doc) == (
        "Account 'gm_resp' is partly or wholly held by 'gm' (grandparent), who is in "
        "outside_people[]. Its money stays out of the couple's figures, but its contributions "
        "and grants count toward each child's limits. Add `resp.beneficiary_history` to it, with "
        "each child's amounts by year (issue #877).")


def test_the_couple_cannot_pay_into_the_plan():
    doc = grandparents_plan()
    doc['registered_contributions'][0]['account'] = 'gm_resp'
    assert "contributor 'p1' is not a declared subscriber of RESP 'gm_resp'" in refusal(doc)


# ── What the person reads ─────────────────────────────────────────────────

LINES = [
    "An RESP opened by somebody outside the household is left out of the couple's assets, and its "
    "payments don't lower the cost of studies",
    "gm_resp: left out of the couple's assets; its contributions and grants still count toward "
    "each child's limits"]


@pytest.mark.parametrize('doc, named', [(grandparents_plan, True), (_equal_history_doc, False)])
def test_the_report_says_that_the_plan_is_left_out(doc, named):
    text = ' '.join(' '.join(model_fidelity.render_text(
        input_contract.to_internal_config(doc()))).split())
    assert [line in text for line in LINES] == [named, named]


def test_the_couple_is_still_told_about_each_childs_last_grant_year():
    def advice(doc):
        return [(action.what, action.deadline, action.value)
                for action in cesg_eligibility_actions(doc, date(2026, 1, 1))]
    theirs = advice(grandparents_plan(own_plan=False))
    assert theirs == advice(_equal_history_doc())
    assert [deadline for _, deadline, _ in theirs] == [date(2026, 12, 31), date(2027, 12, 31)]
