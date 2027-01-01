"""Issue #576: study-year RESP withdrawals stay inside the projection.

The EAP and PSE paid during the study window are investable household cash.
They must follow the same room-filling rule as other withdrawn registered
money (#569), rather than disappearing from every account after leaving the
RESP. This integration test drives the real annual fold (DP#11) with
fabricated round numbers and role-based names (DP#4/DP#15).
"""

import pytest

from countries.canada.adapter import CanadaAdapter
from rule_registry import YearWorkingState
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import (
    AllocationResult, AllocationStrategy, FamilyState, state_after_allocation,
)


def _config(tfsa_room, rrsp_room=0.0):
    return {
        'family': {
            'members': [{
                'role': 'primary',
                'birth_year': 1985,
                'gross_income': 100_000.0,
                'retirement_age': 65,
                'rrsp_room_accumulated': rrsp_room,
                'tfsa_room_accumulated': tfsa_room,
            }],
            'children': [{'name': 'child_a', 'birth_year': 2008}],
        },
        'accounts': {
            'resp_current_balance': 60_000.0,
            'resp_used_for_education': True,
            # Isolate the TFSA-room comparison: with RRSP room accruing, the
            # no-room path would land in an RRSP and that is a different
            # destination, not the same withdrawal measured on one surface.
            'rrsp_annual_percent': 0.0,
            'rrsp_annual_max': 0.0,
        },
        'assumptions': {
            'start_year': 2026,
            'projection_years': 6,
            'investment_return': 0.05,
            'salary_growth': 0.0,
            'frozen_brackets': True,
        },
        'property': {
            'house_value': 0.0,
            'mortgage_balance': 0.0,
            'mortgage_rate': 0.05,
            'amortization_years': 20,
            'margin_available': 0.0,
            'ltv_max': 0.80,
        },
        'savings': {'rate': 0.0},
        'tax': {'province': 'qc'},
    }


def _run(tfsa_room, rrsp_room=0.0):
    config = SimulationConfig.from_dict(_config(tfsa_room, rrsp_room))
    strategy = AllocationStrategy(
        name='reinvest_study_withdrawals',
        rrsp_pct=0.0,
        spousal_rrsp_pct=0.0,
        tfsa_pct=1.0,
        fhsa_pct=0.0,
        resp_pct=0.0,
        non_reg_pct=0.0,
        spousal_splitting=False,
    )
    return FamilySimulation(
        config,
        adapter=CanadaAdapter(config),
        strategy=strategy,
        use_readvanceable=False,
        deduct_later=False,
    ).run()


def test_study_year_eap_and_pse_fill_tfsa_room_and_change_terminal_wealth():
    with_room = _run(tfsa_room=100_000.0)
    without_room = _run(tfsa_room=0.0)

    # Issue #894: the beneficiary's tax on the EAP leaves the household before
    # the #569 rule invests what remains, so the amount available to reinvest is
    # the withdrawal NET of that tax -- not the gross.
    available = (with_room[0].resp_eap_paid + with_room[0].resp_pse_paid
                 - with_room[0].resp_eap_tax)
    assert with_room[0].resp_eap_tax > 0.0, (
        "this fixture's beneficiary must owe tax on the EAP, or the net/gross "
        "distinction below proves nothing")
    assert with_room[0].resp_eap_paid > 0.0
    assert with_room[0].resp_pse_paid > 0.0
    assert with_room[0].contributions['primary_tfsa'] == pytest.approx(available)
    assert without_room[0].contributions['primary_tfsa'] == pytest.approx(0.0)
    assert without_room[0].contributions['non_reg'] == pytest.approx(available)
    assert with_room[-1].total_assets > without_room[-1].total_assets


def test_study_year_withdrawal_uses_rrsp_room_through_the_same_rule():
    rows = _run(tfsa_room=0.0, rrsp_room=100_000.0)

    available = (rows[0].resp_eap_paid + rows[0].resp_pse_paid
                 - rows[0].resp_eap_tax)
    assert rows[0].contributions['primary_rrsp'] == pytest.approx(available)
    assert rows[0].contributions['primary_tfsa'] == pytest.approx(0.0)
    assert rows[0].primary_rrsp == pytest.approx(available)
    assert rows[0].rrsp_tax_savings > 0.0


def test_reinvestment_refuses_absent_strategy_rather_than_choosing_a_destination():
    from types import SimpleNamespace

    from rules_registered_plans import _reinvest_study_withdrawals

    ctx = SimpleNamespace(
        strategy=None, allocations={}, primary_marginal_rate=0.0,
        spouse_marginal_rate=0.0)
    with pytest.raises(ValueError, match='strategy'):
        _reinvest_study_withdrawals(YearWorkingState(), ctx, 100.0)


def test_reinvestment_refuses_a_short_allocation_instead_of_dropping_money():
    from types import SimpleNamespace
    from unittest import mock

    from rules_registered_plans import _reinvest_study_withdrawals

    ctx = SimpleNamespace(
        strategy=AllocationStrategy(), allocations={},
        config=SimpleNamespace(member_by_role=lambda role: None),
        primary_marginal_rate=0.0, spouse_marginal_rate=0.0)
    with mock.patch(
            'strategy.allocate_withdrawn_money',
            return_value=(AllocationResult(), None)):
        with pytest.raises(RuntimeError, match='unallocated'):
            _reinvest_study_withdrawals(YearWorkingState(), ctx, 100.0)


def test_deferred_declaration_cannot_absorb_the_resp_rrsp_slice():
    from types import SimpleNamespace

    from rules_contributions import apply_rrsp_ledger

    ws = YearWorkingState(year=0, p_rrsp_actual=10_000.0)
    ws.resp_reinvestment = {'primary_rrsp': 5_000.0}
    ctx = SimpleNamespace(allocations={'_declared_rrsp_deferred': [{
        'role': 'primary', 'amount': 10_000.0,
        'claimable_from': 1, 'claim_in': None,
    }]})

    apply_rrsp_ledger(ws, ctx)

    entries = ws.new_ledger.contributions
    assert [(e['role'], e['amount'], e['deducted'], e.get('claimable_from'))
            for e in entries] == [
        ('primary', 10_000.0, False, 1),
        ('primary', 5_000.0, False, None),
    ]


def test_state_after_allocation_materializes_a_none_resp_ceiling():
    state = FamilyState(
        resp_eligible_children=1, resp_annual_match_cap=750.0,
        resp_contribution_capacity=None)

    after = state_after_allocation(state, AllocationResult(resp=750.0))

    assert after.resp_contribution_capacity == pytest.approx(0.0)
