"""Issue #140: past capital losses are used up only by a sale whose tax they lowered.

The pool of past losses was compared with the year's total gain after every
sale had paid its tax. A sale that paid full tax still used up the pool. Now the
end of the year gives that tax back (#828). The pool counts half of each loss,
the part that reduces taxable gains.
"""

import dataclasses

import pytest

import superficial_loss
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from trajectory_invariants import InvariantBreachedError, run_invariant

MODES = pytest.mark.parametrize('mode', ['yearly', 'monthly'])


def run(mode, *, investments=(0, 0), pool=0.0, held=0.0, borrowed=None, born=1985, pay=0, savings_rate=0.0,
        living_costs=1.0, spending_target=0, years=1, **config):
    """Two adults in Quebec, with no return and no room in a registered account."""
    balance, cost = investments
    built = SimulationConfig.from_dict({
        'family': {'members': [
            {'role': role, 'birth_year': born, 'gross_income': pay, 'retirement_age': 65, 'cpp_monthly_estimated': 0,
             'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0} for role in ('primary', 'spouse')]},
        'assumptions': {'start_year': 2026, 'projection_years': years, 'investment_return': 0.0,
                        'salary_growth': 0.0, 'inflation': 0.0, 'frozen_brackets': True, 'time_step': mode},
        'portfolio': {'accounts': {'non_reg': {'balance': balance, 'cost_basis': cost}}},
        'savings': {'rate': savings_rate}, 'tax': {'province': 'qc'},
        'retirement': {'spending_target': spending_target, 'oas_annual_max': 0, 'liquidate_to_target': borrowed is not None}})
    built = dataclasses.replace(built, living_costs=living_costs, non_reg_yield_rate=0.0, time_step=mode, **config)
    simulation = FamilySimulation(built, adapter=CanadaAdapter(built), use_readvanceable=borrowed is not None)
    canada = simulation._state.jurisdiction_state['canada']
    canada['capital_loss_carryforward'] = {'primary': pool}
    if held:
        canada['superficial_loss_pending'] = [{'year': 2025, 'owner': 'primary', 'amount': held, 'sold': 1_000.0,
                                                'account': 'non_reg'}]
    if borrowed is not None:
        canada['sm_investment_balance'], canada['sm_investment_cost_basis'] = borrowed
        canada['readvance_heloc_balance'] = 0.0
    return simulation.run()


@MODES
def test_a_forced_sale_uses_the_pool_in_its_price(mode):
    sale = dict(investments=(200_000, 100_000), living_costs=60_000)
    without, with_pool = run(mode, **sale)[0], run(mode, pool=50_000, **sale)[0]
    gain = with_pool.realized_capital_gains / 2
    assert gain == pytest.approx(15_000, abs=0.01)
    assert with_pool.forced_liquidation_tax == 0 < without.forced_liquidation_tax
    assert with_pool.capital_loss_carryforward == pytest.approx(50_000 - gain)
    assert with_pool.capital_loss_refund == 0


@MODES
def test_a_sale_of_the_borrowed_portfolio_gets_its_tax_back(mode):
    sale = dict(borrowed=(400_000, 200_000), born=1955, spending_target=100_000, house_value=1_000_000.0)
    without, with_pool = run(mode, **sale)[0], run(mode, pool=200_000, **sale)[0]
    gain = with_pool.realized_capital_gains / 2
    assert gain > 25_000
    assert with_pool.sm_unwind_tax == without.sm_unwind_tax > 0
    assert with_pool.capital_loss_refund == pytest.approx(with_pool.sm_unwind_tax)
    assert with_pool.capital_loss_carryforward == pytest.approx(200_000 - gain)


@MODES
def test_a_held_loss_that_is_denied_leaves_the_pool(mode):
    """Last year's loss is denied because the household buys again. Nothing is sold this year."""
    year = run(mode, investments=(100_000, 150_000), pool=40_000, held=50_000, pay=100_000, savings_rate=0.10)[0]
    assert year.superficial_loss_denied == 50_000
    assert year.realized_capital_gains == 0
    assert year.capital_loss_carryforward == 40_000


@MODES
def test_a_withdrawal_that_the_pool_shelters_uses_what_it_sheltered(mode):
    """A loss of 100,000 joins the pool a year late. The end of that year gives back the tax of its
    withdrawal, and the next withdrawals use the rest in their price."""
    rows = run(mode, investments=(300_000, 100_000), held=100_000, born=1955, spending_target=60_000, years=3)
    first, second = rows[0], rows[1]
    assert first.capital_loss_refund > 0
    assert first.capital_loss_carryforward == pytest.approx(50_000 - first.capital_loss_offset_priced, abs=0.01)
    assert first.capital_loss_carryforward > 1_000
    assert second.capital_loss_offset_priced > 0
    assert second.capital_loss_carryforward == pytest.approx(
        first.capital_loss_carryforward - second.capital_loss_offset_priced, abs=0.01)


@MODES
def test_a_forced_sales_loss_is_held_a_year_then_joins_the_pool(mode):
    """Investments of 200,000 that cost 300,000: a sale of 100,000 loses 50,000. Nothing is bought back."""
    first, second = run(mode, investments=(200_000, 300_000), living_costs=100_000, years=2)
    assert first.forced_liquidation_realized_loss == pytest.approx(-50_000, abs=0.01)
    assert (first.superficial_loss_pended, first.capital_loss_carryforward) == (pytest.approx(50_000, abs=0.01), 0)
    assert second.superficial_loss_released == first.superficial_loss_pended
    assert second.capital_loss_carryforward == second.capital_loss_added == pytest.approx(25_000, abs=0.01)


@MODES
def test_the_yearly_check_follows_the_pool(mode):
    """A loss held since last year joins the pool, and later withdrawals use it."""
    rows = run(mode, investments=(300_000, 100_000), held=100_000, pool=5_000, born=1955, spending_target=60_000, years=4)
    assert run_invariant('capital_loss_pool_conserved', rows) == []
    rows[2] = dataclasses.replace(rows[2], capital_loss_carryforward=rows[2].capital_loss_carryforward - 1_000)
    broken = run_invariant('capital_loss_pool_conserved', rows)
    assert [v.year for v in broken] == [2, 3]


@MODES
def test_the_yearly_check_accounts_for_every_loss(mode):
    """The first sale's loss of 50,000 is held, then allowed. The second year's sale loses 50,000 more."""
    rows = run(mode, investments=(200_000, 300_000), living_costs=100_000, years=2)
    assert [r.realized_capital_loss for r in rows] == pytest.approx([50_000, 50_000], abs=0.01)
    assert run_invariant('capital_losses_accounted', rows) == []
    lost = [rows[0], dataclasses.replace(rows[1], capital_loss_allowed=0.0)]
    twice = [rows[0], dataclasses.replace(rows[1], superficial_loss_denied=50_000.0)]
    assert [[v.year for v in run_invariant('capital_losses_accounted', broken)] for broken in (lost, twice)] == [[1], [1]]


@MODES
def test_a_run_stops_when_no_rule_reads_the_loss_of_a_sale(mode, monkeypatch):
    """The rule that sorts the losses forgets a forced sale, from the first year."""
    sort = superficial_loss.classify_window
    monkeypatch.setattr(superficial_loss, 'classify_window', lambda **given: sort(**{**given, 'losses': []}))
    with pytest.raises(InvariantBreachedError, match='capital losses of 50000.00 had to be denied, held or allowed, but 0.00 were'):
        run(mode, investments=(200_000, 300_000), living_costs=100_000)
