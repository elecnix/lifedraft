"""Issue #586: every household total counts every owner's FHSA.

A second owner's FHSA was funded, grown and carried forward, but the cash check
and ``total_assets`` read only the first owner's. A couple could be shown as
solvent in a year it was short of cash, and its FHSA savings were missing from
its assets, its net benefit and its ranking.

The control beside each case is the same couple with one FHSA owner, which was
always counted. Figures are fabricated round numbers (DP#4/DP#15).
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import countries.canada  # noqa: F401 -- registers the Canada jurisdiction providers

import simulation_state
from objective import compute_net_benefit, objective_cfg
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy
from trajectory_invariants import assert_invariant

TIME_STEPS = ['yearly', 'monthly']


def _strategy(**pcts):
    zero = dict.fromkeys(('rrsp_pct', 'spousal_rrsp_pct', 'tfsa_pct', 'fhsa_pct',
                          'resp_pct', 'non_reg_pct'), 0.0)
    return AllocationStrategy(name='fhsa_first', spousal_splitting=False,
                              **{**zero, 'fhsa_pct': 1.0, **pcts})


def _config(*, spouse_fhsa, time_step='yearly', years=5, living_costs=1.0,
            annual_return=0.0, primary=None, **overrides):
    """A couple that saves 12% of 180,000 and puts it in the FHSA first."""
    adult = {'birth_year': 1985, 'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0}
    spouse = {'role': 'spouse', 'gross_income': 80_000, **adult}
    if spouse_fhsa is not None:
        spouse.update(spouse_fhsa)
    members = [{'role': 'primary', 'gross_income': 100_000, 'fhsa_room_accumulated': 8_000,
                **adult, **(primary or {})}, spouse]
    kwargs = dict(
        projection_years=years, start_year=2026, savings_rate=0.12, time_step=time_step,
        living_costs=living_costs, investment_return=annual_return, margin_available=0.0,
        house_value=0.0, mortgage_balance=0.0, mortgage_rate=0.05, family_members=members)
    if not annual_return:
        kwargs['non_reg_yield_rate'] = 0.0
    return SimulationConfig(**{**kwargs, **overrides})


TWO_OWNERS = {'fhsa_room_accumulated': 8_000}


@pytest.fixture
def states(monkeypatch):
    """The carried-forward state after each year of the run."""
    seen = []
    real_step = simulation_state.simulate_year_pure

    def recording_step(*args, **kwargs):
        result, state = real_step(*args, **kwargs)
        seen.append(state)
        return result, state

    monkeypatch.setattr(simulation_state, 'simulate_year_pure', recording_step)
    return seen


def _run(config, **pcts):
    return FamilySimulation(config, strategy=_strategy(**pcts), use_readvanceable=False).run()


def _balances(state):
    return [e['balance'] for e in state.jurisdiction_state['canada']['adult_fhsa'].values()]


@pytest.mark.parametrize('time_step', TIME_STEPS)
def test_a_couple_short_of_cash_is_reported_short_whoever_owns_the_fhsa(time_step):
    """Income minus living costs minus the money contributed is the shortfall."""
    def shortfalls(spouse_fhsa):
        results = _run(_config(spouse_fhsa=spouse_fhsa, time_step=time_step, living_costs=118_000.0))
        for r in results:
            gap = (r.solvency_spending_outflow + r.debt_service + sum(r.contributions.values())
                   - r.after_tax_income)
            assert r.solvency_shortfall == pytest.approx(max(0.0, gap)), f'year {r.year}'
        return [r.solvency_shortfall for r in results]

    control = shortfalls(None)
    assert all(s > 0 for s in control[:4]), 'non-vacuity: the couple is short of cash'
    assert shortfalls(TWO_OWNERS)[0] > 0


def test_a_shortfall_the_couple_cannot_cover_is_reported_as_ruin():
    first = _run(_config(spouse_fhsa=TWO_OWNERS, living_costs=130_000.0, years=1))[0]
    assert first.ruined
    assert first.solvency_shortfall > first.solvency_covered


@pytest.mark.parametrize('time_step', TIME_STEPS)
@pytest.mark.parametrize('annual_return', [0.0, 0.05])
@pytest.mark.parametrize('spouse_fhsa', [
    pytest.param(None, id='one_owner'),
    pytest.param(TWO_OWNERS, id='two_owners'),
    pytest.param({'fhsa_room_accumulated': 0, 'fhsa_balance': 25_000}, id='two_owners_opening_balance'),
])
def test_total_assets_match_the_accounts_every_year(states, spouse_fhsa, annual_return, time_step):
    results = _run(_config(spouse_fhsa=spouse_fhsa, annual_return=annual_return,
                           time_step=time_step, years=50))
    assert len(states) == 50
    for r, state in zip(results, states, strict=True):
        assert r.total_assets == pytest.approx(state.total_assets()), f'year {r.year}'
    if spouse_fhsa is not None:
        # Late in life the yearly check may cash it to pay the bills (#720).
        assert any(_balances(state)[1] > 0 for state in states), (
            'non-vacuity: the second FHSA holds money')


@pytest.mark.parametrize('time_step', TIME_STEPS)
@pytest.mark.parametrize('spouse_fhsa', [None, TWO_OWNERS], ids=['one_owner', 'two_owners'])
def test_every_contribution_is_booked(states, spouse_fhsa, time_step):
    results = _run(_config(spouse_fhsa=spouse_fhsa, time_step=time_step))
    assert_invariant('contributions_booked_or_refused', results, {'start_year': 2026})
    # Independent of the total: with no return, year 1 holds what was booked.
    assert results[0].contributions_total == pytest.approx(states[0].total_assets())


@pytest.mark.parametrize('spouse_fhsa', [None, TWO_OWNERS], ids=['one_owner', 'two_owners'])
def test_net_benefit_counts_every_owner(spouse_fhsa):
    """The ranking score. After one year with no return, debt or RRSP, it is the
    couple's savings, less the tax each FHSA owes when it goes to an heir (#774):
    25.69% of 8,000, the lowest combined rate in Quebec in 2026, for each owner."""
    config = _config(spouse_fhsa=spouse_fhsa, years=1)
    results = _run(config)
    assert results[0].contributions['fhsa'] == (8_000.0 if spouse_fhsa is None else 16_000.0)
    tax = 0.2569 * results[0].contributions['fhsa']
    assert compute_net_benefit(results, objective_cfg(config)) == pytest.approx(21_600.0 - tax)


def test_the_management_fee_is_charged_on_every_owners_fhsa():
    def outflow(rate):
        config = _config(
            spouse_fhsa={'fhsa_room_accumulated': 0, 'fhsa_balance': 25_000}, years=1,
            primary={'fhsa_balance': 10_000},
            account_management_fee_rate={'fhsa': {'management_fee_rate': rate}})
        return _run(config)[0].solvency_spending_outflow
    assert outflow(0.01) - outflow(0.0) == pytest.approx(350.0)


def test_a_first_home_purchase_leaves_the_other_owners_fhsa_in_the_total(states):
    """The buyer's FHSA becomes cash for the home; the other owner's stays."""
    results = _run(_config(
        spouse_fhsa={'fhsa_room_accumulated': 0, 'fhsa_balance': 25_000}, years=3,
        primary={'id': 'p1', 'fhsa_balance': 10_000},
        first_home_purchases=[{'buyer': 'p1', 'year': 2027}]))
    assert _balances(states[1])[0] == 0.0 and _balances(states[1])[1] > 25_000.0 - 0.01
    for r, state in zip(results, states, strict=True):
        assert r.total_assets == pytest.approx(state.total_assets()), f'year {r.year}'


@pytest.mark.parametrize('time_step', TIME_STEPS)
def test_the_second_owner_receives_only_what_the_first_left(states, time_step):
    """21,600 of savings, 8,000 of room for the first owner and 16,000 for the second."""
    results = _run(_config(spouse_fhsa={'fhsa_room_accumulated': 16_000}, years=1,
                           time_step=time_step))
    assert _balances(states[0]) == pytest.approx([8_000.0, 13_600.0])
    assert results[0].contributions_total == pytest.approx(21_600.0)


def test_the_second_owners_fhsa_grows_at_the_household_return(states):
    _run(_config(spouse_fhsa={'fhsa_room_accumulated': 0, 'fhsa_balance': 25_000},
                 annual_return=0.05, years=2))
    # Year 2 adds the 8,000 of room that opened in year 1: (26,250 + 8,000) * 1.05.
    assert [_balances(s)[1] for s in states] == pytest.approx([26_250.0, 35_962.5])
