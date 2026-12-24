"""Issue #568: an unused RESP's AIP can be transferred to an RRSP.

The integration tests drive ``FamilySimulation.run`` and compare the engine's
observable balances and taxes. Figures are fabricated round numbers and every
person has a role-based name (DP#4/DP#15).
"""

import pytest

from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig

START_YEAR = 2026
AIP_PENALTY_RATE = 0.20


def _config(*, primary_room=0.0, spouse_room=0.0, children=None,
            resp_balance=100_000, earnings=40_000, primary_overrides=None,
            spouse_overrides=None, retirement=None):
    """One unused RESP with its composition stated explicitly (DP#19)."""
    primary = {
        'role': 'primary', 'birth_year': 1985, 'gross_income': 100_000,
        'retirement_age': 65, 'rrsp_room_accumulated': primary_room,
        'rrsp_balance': 0.0, 'tfsa_room_accumulated': 0.0,
    }
    if primary_overrides:
        primary.update(primary_overrides)
    members = [primary, {
        'role': 'spouse', 'birth_year': 1985, 'gross_income': 50_000,
        'retirement_age': 65, 'rrsp_room_accumulated': spouse_room,
        'rrsp_balance': 0.0, 'tfsa_room_accumulated': 0.0,
    }]
    if spouse_overrides:
        members[1].update(spouse_overrides)
    if children is None:
        children = [{'name': 'child_a', 'birth_year': 2008}]
    contributions = resp_balance - earnings - 10_000
    return {
        'family': {'members': members, 'children': children},
        'accounts': {
            'resp_current_balance': resp_balance,
            'resp_used_for_education': False,
            'resp_composition': {
                'total_contributions': contributions,
                'total_cesg_received': 5_000,
                'total_qesi_received': 5_000,
                'investment_earnings': earnings,
            },
            # Isolate the collapse from annual room accrual and savings.
            'rrsp_annual_max': 0,
            'tfsa_annual_room_per_person': 0,
        },
        'assumptions': {
            'start_year': START_YEAR, 'projection_years': 3,
            'investment_return': 0.0, 'salary_growth': 0.0,
            'inflation': 0.0, 'frozen_brackets': True,
        },
        'property': {
            'house_value': 0, 'mortgage_balance': 0, 'mortgage_rate': 0.05,
            'amortization_years': 25, 'margin_available': 0, 'ltv_max': 0.80,
        },
        'savings': {'rate': 0.0},
        'retirement': retirement or {},
        'tax': {'province': 'qc'},
    }


def _run(cfg):
    sim_cfg = SimulationConfig.from_dict(cfg)
    sim = FamilySimulation(
        sim_cfg, adapter=CanadaAdapter(sim_cfg),
        use_readvanceable=False, deduct_later=False)
    return sim.run()


def _aip_tax_without_transfer(row, earnings):
    """Independent statutory hand-calc: regular tax plus the 20% surtax."""
    return earnings * (row.primary_marginal + AIP_PENALTY_RATE)


def test_collapse_with_spouse_room_defers_exactly_the_aip_tax():
    """The same collapse with room keeps the gross AIP in the spouse's RRSP.

    Without room, that same amount is ordinary tax plus penalty. The balance
    sheet difference is therefore derived from the no-room run's tax, not a
    hard-coded benefit constant.
    """
    without_room = _run(_config())[0]
    with_room = _run(_config(spouse_room=40_000))[0]

    expected_no_room_tax = _aip_tax_without_transfer(without_room, 40_000)
    assert without_room.resp_aip_tax == pytest.approx(expected_no_room_tax)
    assert without_room.resp_aip_rrsp_transfer == 0
    assert without_room.total_rrsp == 0

    assert with_room.resp_aip_tax == 0
    assert with_room.resp_aip_rrsp_transfer == pytest.approx(40_000)
    assert with_room.primary_rrsp == 0
    assert with_room.spouse_rrsp == pytest.approx(40_000)
    assert with_room.total_assets - without_room.total_assets == pytest.approx(
        expected_no_room_tax)


def test_rrsp_room_caps_transfer_and_only_the_remainder_is_taxed():
    row = _run(_config(primary_room=25_000))[0]

    assert row.primary_rrsp == pytest.approx(25_000)
    assert row.spouse_rrsp == 0
    assert row.resp_aip_rrsp_transfer == pytest.approx(25_000)
    assert row.resp_aip_tax == pytest.approx(
        _aip_tax_without_transfer(row, 15_000))


def test_second_collapse_cannot_spend_the_lifetime_limit_twice():
    """Two $40k AIPs in successive years share one $50k lifetime allowance."""
    cfg = _config(
        primary_room=100_000,
        resp_balance=160_000,
        earnings=80_000,
        children=[
            {'name': 'child_a', 'birth_year': 2008},
            {'name': 'child_b', 'birth_year': 2009},
        ],
    )
    rows = _run(cfg)

    assert rows[0].resp_aip_tax == 0
    assert rows[0].resp_aip_rrsp_transfer == pytest.approx(40_000)
    assert rows[0].total_rrsp == pytest.approx(40_000)
    # Only $10k of the second $40k AIP fits under the lifetime cap. The other
    # $30k bears ordinary tax plus the additional tax.
    assert rows[1].resp_aip_rrsp_transfer == pytest.approx(10_000)
    assert rows[1].total_rrsp == pytest.approx(50_000)
    assert rows[1].resp_aip_tax == pytest.approx(
        _aip_tax_without_transfer(rows[1], 30_000))
    assert rows[2].total_rrsp == pytest.approx(50_000)


def test_transferred_aip_is_taxed_through_an_ordinary_rrsp_withdrawal():
    retirement = {
        'spending_target': 10_000,
        'net_replacement_rate': 0.0,
        'drawdown_order': ['rrsp'],
        # Isolate the deferred RRSP withdrawal from public pensions.
        'oas_annual_max': 0,
    }
    cfg = _config(
        primary_room=40_000,
        primary_overrides={
            'birth_year': 1956, 'gross_income': 0, 'retirement_age': 65,
            'cpp_monthly_estimated': 0, 'cpp_start_age': 65,
            'oas_start_age': 65, 'oas_defer_months': 0,
        },
        spouse_overrides={
            'birth_year': 1956, 'gross_income': 0, 'retirement_age': 65,
            'cpp_monthly_estimated': 0, 'cpp_start_age': 65,
            'oas_start_age': 65, 'oas_defer_months': 0,
        },
        retirement=retirement,
    )
    row = _run(cfg)[0]

    assert row.resp_aip_tax == 0
    assert row.resp_aip_rrsp_transfer == pytest.approx(40_000)
    assert row.drawdown_income > 0
    assert row.drawdown_taxable == pytest.approx(row.drawdown_income)
    assert row.drawdown_net_delivered < row.drawdown_income
    assert row.primary_rrsp == pytest.approx(40_000 - row.drawdown_income)
