"""Issue #140: each adult has their own capital losses.

A loss belongs to the adult who would be taxed on a gain from the same sale. For a planned
withdrawal while only one adult is retired, that is the retired one. For any other sale from
the couple's account, it is the first adult (#602). Every amount is invented."""
import dataclasses

import pytest

from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from trajectory_invariants import run_invariant

MODES = pytest.mark.parametrize('mode', ['yearly', 'monthly'])
CHECKS = ('capital_loss_pool_conserved', 'capital_losses_accounted')


def adult(role, retired):
    return {'role': role, 'id': role, 'gross_income': 0 if retired else 60_000, 'retirement_age': 65,
            'birth_year': 1955 if retired else 1985, 'cpp_monthly_estimated': 0,
            'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0}


def run(mode, cost, *, retired=(), past=None, held=(), spending=0, living_costs=None, years=1, **config):
    """A Quebec couple with 400,000 of investments and no return. A working adult is paid 60,000."""
    built = SimulationConfig(
        projection_years=years, start_year=2026, investment_return=0.0, inflation=0.0, salary_growth=0.0,
        non_reg_yield_rate=0.0, house_value=0, mortgage_balance=0, margin_available=0, savings_rate=0.0,
        children=[], time_step=mode, living_costs=living_costs,
        family_members=[adult(role, role in retired) for role in ('primary', 'spouse')],
        portfolio_data={'accounts': {'non_reg': {'balance': 400_000.0, 'cost_basis': cost}}},
        retirement_data={'spending_target': spending, 'oas_annual_max': 0}, **config)
    simulation = FamilySimulation(built, adapter=CanadaAdapter(built))
    canada = simulation._state.jurisdiction_state['canada']
    canada['capital_loss_carryforward'] = dict(past or {})
    canada['superficial_loss_pending'] = [{'year': 2025, 'account': 'non_reg', **entry} for entry in held]
    return simulation.run()


def of(row, figure):
    """One figure of each adult who has losses, without the zeros."""
    return {who: losses[figure] for who, losses in row.capital_losses_by_owner.items() if losses[figure]}


@MODES
@pytest.mark.parametrize('retired, owner', [
    (['primary'], 'primary'), (['spouse'], 'spouse'), (['primary', 'spouse'], 'primary')])
def test_a_planned_withdrawals_loss_goes_to_who_its_gain_is_taxed_to(mode, retired, owner):
    at_a_loss = run(mode, 800_000.0, retired=retired, spending=120_000, years=2)
    sold = at_a_loss[0].realized_capital_loss
    assert sold > 10_000
    assert of(at_a_loss[0], 'realized') == of(at_a_loss[0], 'held') == {owner: pytest.approx(sold)}
    assert of(at_a_loss[1], 'carried_forward') == {owner: pytest.approx(sold / 2)}
    # The same sale at a gain uses that adult's past losses, and not the other's.
    at_a_gain = run(mode, 0.0, retired=retired, spending=120_000, past={'primary': 5_000.0, 'spouse': 7_000.0})[0]
    assert of(at_a_gain, 'used') == {owner: {'primary': 5_000.0, 'spouse': 7_000.0}[owner]}
    other = 'spouse' if owner == 'primary' else 'primary'
    assert of(at_a_gain, 'carried_forward') == {other: {'primary': 5_000.0, 'spouse': 7_000.0}[other]}


@MODES
def test_an_emergency_sales_loss_is_the_first_adults_even_when_only_the_second_is_retired(mode):
    """A roof of 150,000 is paid once, and nothing is planned from the savings."""
    year = run(mode, 800_000.0, retired=['spouse'],
               cash_flows=[{'year': 2026, 'amount': -150_000}])[0]
    assert year.forced_liquidation_realized_loss < -50_000
    assert of(year, 'held') == {'primary': pytest.approx(-year.forced_liquidation_realized_loss)}


@MODES
def test_a_held_loss_stays_with_its_owner(mode):
    """Nothing is bought this year, so both are allowed. Half of each joins its owner's balance."""
    year = run(mode, 400_000.0, past={'spouse': 1_000.0}, living_costs=1.0,
               held=[{'owner': 'primary', 'amount': 10_000.0, 'sold': 5_000.0},
                     {'owner': 'spouse', 'amount': 30_000.0, 'sold': 9_000.0}])[0]
    assert of(year, 'released') == {'primary': 10_000, 'spouse': 30_000}
    assert of(year, 'carried_forward') == {'primary': 5_000, 'spouse': 16_000}
    assert year.capital_loss_carryforward == 21_000


@MODES
def test_the_yearly_checks_follow_each_adult(mode):
    """Moving 1,000 from one adult to the other changes no total."""
    rows = run(mode, 800_000.0, retired=['spouse'], spending=120_000, past={'primary': 5_000.0}, years=3)
    assert [run_invariant(check, rows) for check in CHECKS] == [[], []]
    for check, figure in zip(CHECKS, ('carried_forward', 'held')):
        moved = {who: dict(losses) for who, losses in rows[1].capital_losses_by_owner.items()}
        moved['primary'][figure] += 1_000
        moved['spouse'][figure] -= 1_000
        broken = [rows[0], dataclasses.replace(rows[1], capital_losses_by_owner=moved)]
        assert {v.year for v in run_invariant(check, broken)} == {1}


@MODES
def test_a_couple_without_losses_reports_none(mode):
    assert run(mode, 0.0, retired=['primary'], spending=60_000)[0].capital_losses_by_owner == {}
