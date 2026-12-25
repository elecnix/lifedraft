"""Issue #654: a plan's percentages apply to the whole of the year's savings.

A monthly projection applied them to what the FHSA left, so every other account got less
than the plan says. The amounts here are worked out by hand from the percentages.
"""
import pytest

from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy

STEPS = pytest.mark.parametrize('step', ['yearly', 'monthly'])


def adult(role='primary', income=100_000, fhsa_room=8_000, **room):
    room = {'rrsp_room_accumulated': 100_000, 'tfsa_room_accumulated': 100_000, **room}
    return {'role': role, 'id': role, 'birth_year': 1990, 'gross_income': income,
            'retirement_age': 65, 'fhsa_room_accumulated': fhsa_room,
            'fhsa_lifetime_limit': 40_000, **room}


def paid_in(step, members, plan, savings_rate=0.20, children=(), **kw):
    cfg = SimulationConfig.from_dict({
        'family': {'members': members, 'children': list(children)},
        'accounts': {'resp_current_balance': 0},
        'assumptions': {'start_year': 2026, 'projection_years': 1, 'investment_return': 0.0,
                        'salary_growth': 0.0, 'inflation': 0.0, 'frozen_brackets': True,
                        'time_step': step},
        'property': {'house_value': 0, 'mortgage_balance': 0, 'mortgage_rate': 0.0,
                     'amortization_years': 1, 'margin_available': 0, 'ltv_max': 0.8,
                     'heloc_readvance': False},
        'savings': {'rate': savings_rate},
        'tax': {'province': 'qc'},
    })
    shares = dict.fromkeys(('rrsp_pct', 'spousal_rrsp_pct', 'tfsa_pct', 'resp_pct',
                            'fhsa_pct', 'non_reg_pct'), 0.0)
    strategy = AllocationStrategy(name='plan', **{**shares, **plan})
    result = FamilySimulation(cfg, strategy=strategy, adapter=CanadaAdapter(cfg),
                              use_readvanceable=False, deduct_later=False, **kw).run()[0]
    return {name: amount for name, amount in result.contributions.items() if amount}


@STEPS
def test_the_plan_of_the_issue(step):
    """20,000 of savings: 8% to the FHSA, 25% to the RRSP, the rest non-registered."""
    assert paid_in(step, [adult()], {
        'fhsa_pct': 0.08, 'rrsp_pct': 0.25, 'non_reg_pct': 0.67,
    }) == pytest.approx({'fhsa': 1_600, 'primary_rrsp': 5_000, 'non_reg': 13_400})


@STEPS
def test_a_couple_with_a_child_and_every_account(step):
    """40,000 of savings. The spouse's own RRSP takes 30% of what the RESP, the spousal
    RRSP, the first adult's RRSP and the FHSA leave: 24,000. The TFSA share is split in two."""
    members = [adult(income=150_000), adult('spouse', income=50_000, fhsa_room=0)]
    assert paid_in(step, members, {
        'resp_pct': 0.05, 'spousal_rrsp_pct': 0.10, 'rrsp_pct': 0.15, 'fhsa_pct': 0.10,
        'tfsa_pct': 0.20, 'non_reg_pct': 0.40, 'spousal_splitting': True,
    }, children=[{'name': 'child_a', 'birth_year': 2020}]) == pytest.approx({
        'resp': 2_000, 'spousal_rrsp': 4_000, 'primary_rrsp': 6_000, 'fhsa': 4_000,
        'spouse_rrsp': 7_200, 'primary_tfsa': 4_000, 'spouse_tfsa': 4_000, 'non_reg': 8_800})


@STEPS
def test_the_fhsa_stops_at_its_room(step):
    """30% of 40,000 is 12,000. The room is 8,000, and the rest stays in the plan."""
    assert paid_in(step, [adult(income=200_000)], {
        'fhsa_pct': 0.30, 'rrsp_pct': 0.25, 'tfsa_pct': 0.20, 'non_reg_pct': 0.25,
    }) == pytest.approx({
        'fhsa': 8_000, 'primary_rrsp': 10_000, 'primary_tfsa': 4_000, 'non_reg': 18_000})


@STEPS
def test_withdrawn_money_and_savings_share_one_fhsa_room(step):
    """5,000 of withdrawn money fills the room first, so the savings find 3,000 left."""
    amounts = paid_in(step, [adult(rrsp_room_accumulated=0, tfsa_room_accumulated=0)], {
        'fhsa_pct': 0.50, 'non_reg_pct': 0.50}, free_cash=5_000)
    assert amounts == pytest.approx({'fhsa': 8_000, 'non_reg': 17_000})
