"""Issue #695: a sale takes away the cost of what was sold, and no more.

Selling half of a non-registered pot used to take the whole amount received off
its cost base, in a retirement withdrawal and in a sale that covers a shortfall.
The rest of the pot then looked more profitable than it was, and a later sale
taxed part of the same gain again. The average cost of identical properties
doesn't change when some of them are sold (CRA guide T4037, "Identical
properties"), so the cost base falls in proportion.

At a return of 0, the gain on the opening pot is fixed. Whatever is sold, and
when, the gains already taxed plus the gain still in the pot equal it. Figures
are fabricated round numbers (DP#4/DP#15).
"""
import dataclasses
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import simulation_rules  # noqa: F401 -- registers the rules
from canada_state_accessors import _default_canada_state
from countries.canada.adapter import CanadaAdapter
from objective import compute_after_tax_estate, objective_cfg
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from simulation_state import SimState, _build_year_inputs, simulate_year_pure
from tax_data import default_tax_provider

POT = 300_000
TIME_STEPS = ['yearly', 'monthly']


def _run(*, cost, time_step, living_costs, born=1959, spending=60_000, years=12,
         rate=0.0, locked=None, mortgage=0.0):
    """A couple whose only savings are one pot of 300,000."""
    config = SimulationConfig.from_dict({
        'family': {'members': [
            {'role': 'primary', 'birth_year': born, 'gross_income': 60_000,
             'retirement_age': 67, 'cpp_monthly_estimated': 500},
            {'role': 'spouse', 'birth_year': born, 'gross_income': 40_000,
             'retirement_age': 67, 'cpp_monthly_estimated': 500}]},
        'assumptions': {'start_year': 2026, 'projection_years': years, 'investment_return': rate,
                        'salary_growth': 0.0, 'inflation': 0.0, 'frozen_brackets': True},
        'portfolio': {'accounts': {'non_reg': {'balance': POT, 'cost_basis': cost}}},
        'savings': {'rate': 0.0},
        'retirement': {'spending_target': spending, 'rrif_conversion_age': 71},
        'tax': {'province': 'qc'},
    })
    config = dataclasses.replace(config, time_step=time_step, living_costs=living_costs,
                                 non_reg_yield_rate=0.0,
                                 house_value=400_000.0 if mortgage else 0.0,
                                 mortgage_balance=mortgage, mortgage_rate=0.05,
                                 account_locked={'non_reg': [locked]} if locked else {})
    return FamilySimulation(config, adapter=CanadaAdapter(config)).run()


def _sold_by(results):
    """Which of the two sales happened: (a retirement withdrawal, a shortfall sale)."""
    forced = [any(e['source'] == 'non_reg' for e in r.forced_liquidation_events) for r in results]
    planned = [r.realized_capital_gains != 0 and not f for r, f in zip(results, forced)]
    return any(planned), any(forced)


# (which sales, options): the couple is 67 in 2026, or stays at work throughout,
# or works for three years with bills it can't pay and then retires.
SALES = {
    'retirement': ((True, False), dict(born=1959, living_costs=1.0)),
    'shortfall': ((False, True), dict(born=1975, living_costs=130_000)),
    'both': ((True, True), dict(born=1962, living_costs=105_000)),
}


@pytest.mark.parametrize('time_step', TIME_STEPS)
@pytest.mark.parametrize('sales', SALES)
def test_the_gain_taxed_over_every_sale_is_the_proceeds_minus_the_cost(sales, time_step):
    kinds, options = SALES[sales]
    results = _run(cost=120_000, time_step=time_step, **options)
    assert _sold_by(results) == kinds

    taxed = 0.0
    for result in results:
        taxed += result.realized_capital_gains
        assert result.non_reg_acb >= -0.01
        assert taxed + result.non_reg_balance - result.non_reg_acb == pytest.approx(180_000)
    assert results[-1].non_reg_balance == pytest.approx(0, abs=0.01), 'the pot was never emptied'
    assert taxed == pytest.approx(POT - 120_000)


@pytest.mark.parametrize('time_step', TIME_STEPS)
def test_a_shortfall_sale_reports_the_loss_once(time_step):
    results = _run(cost=400_000, time_step=time_step, **SALES['shortfall'][1])
    assert sum(r.realized_capital_gains for r in results) == pytest.approx(-100_000)
    assert sum(r.forced_liquidation_realized_loss for r in results) == pytest.approx(-100_000)


@pytest.mark.parametrize('time_step', TIME_STEPS)
@pytest.mark.parametrize('sales, cost', [
    ('retirement', 120_000), ('retirement', 300_000),
    ('shortfall', 120_000), ('shortfall', 300_000), ('shortfall', 400_000)])
def test_what_is_left_keeps_its_average_cost(sales, cost, time_step):
    results = _run(cost=cost, time_step=time_step, **SALES[sales][1])
    left = [r for r in results if r.non_reg_balance > 1]
    assert len({round(r.non_reg_balance) for r in left}) > 1, 'nothing was sold in parts'
    for result in left:
        assert result.non_reg_acb / result.non_reg_balance == pytest.approx(cost / POT)


@pytest.mark.parametrize('time_step', TIME_STEPS)
def test_a_withdrawal_below_cost_leaves_the_whole_loss_in_the_pot(time_step):
    """A withdrawal reports no loss (#140), so none may leave the cost base.
    This held before #695 and must still hold."""
    results = _run(cost=400_000, time_step=time_step, **SALES['retirement'][1])
    assert any(r.drawdown_net_delivered > 1 for r in results)
    for result in results:
        assert result.realized_capital_gains == 0
        assert result.non_reg_acb - result.non_reg_balance == pytest.approx(100_000)


@pytest.mark.parametrize('time_step', TIME_STEPS)
def test_two_sales_in_one_year_share_the_gain(time_step):
    """A withdrawal pays for the spending, and a shortfall sale pays the mortgage."""
    results = _run(cost=120_000, time_step=time_step, born=1959, living_costs=1.0, mortgage=100_000.0)
    assert any(r.drawdown_net_delivered > 1 and any(e['source'] == 'non_reg' for e in r.forced_liquidation_events)
               for r in results), 'the two sales never fell in the same year'
    taxed = 0.0
    for result in results:
        taxed += result.realized_capital_gains
        assert taxed + result.non_reg_balance - result.non_reg_acb == pytest.approx(180_000)


@pytest.mark.parametrize('time_step', TIME_STEPS)
@pytest.mark.parametrize('sales', ['retirement', 'shortfall'])
def test_the_cost_is_shared_on_the_value_at_the_sale(sales, time_step):
    """The pot grows before the sale, so its opening value is the wrong divisor.

    What was sold and what is left have the same gain for each dollar of cost.
    """
    results = _run(cost=120_000, time_step=time_step, rate=0.06, **SALES[sales][1])
    checked = 0
    for before, after in zip(results, results[1:]):
        if after.realized_capital_gains and after.non_reg_balance > 1:
            sold = after.realized_capital_gains / (before.non_reg_acb - after.non_reg_acb)
            assert sold == pytest.approx(after.non_reg_unrealized_gains / after.non_reg_acb)
            checked += 1
    assert checked > 1


@pytest.mark.parametrize('time_step', TIME_STEPS)
def test_a_locked_part_keeps_its_share_of_the_cost(time_step):
    """200,000 can't be sold. Its cost is the average, not whatever is left over."""
    locked = {'balance': 200_000, 'unlock_age': 99, 'owner_birth_year': 1975}
    last = _run(cost=120_000, time_step=time_step, locked=locked, **SALES['shortfall'][1])[-1]
    assert last.non_reg_balance == pytest.approx(200_000)
    assert last.non_reg_acb == pytest.approx(80_000)


def _flat_tax(rate):
    """One bracket, so the tax on a sale can be worked out by hand."""
    return [{'min': 0, 'max': None, 'rate': rate}]


def _withdraw(state, year, *, target, growth=0.0):
    """One year of a retired couple that lives on the pot alone."""
    config = SimulationConfig(
        projection_years=5, start_year=2026, margin_available=0.0, house_value=0.0,
        mortgage_balance=0.0, mortgage_rate=0.05, frozen_brackets=True, non_reg_yield_rate=0.0,
        family_members=[{'role': 'primary', 'birth_year': 1955, 'gross_income': 0},
                        {'role': 'spouse', 'birth_year': 1955, 'gross_income': 0}])
    return simulate_year_pure(state=state, year=year, inputs=_build_year_inputs(
        allocations={'non_reg': 0.0, '_annual_savings': 0.0}, config=config,
        investment_return=growth, primary_marginal_rate=0.30, any_retired=True,
        year_brackets=_flat_tax(0.30), drawdown_net_target=target, retirement_spending_target=target,
        drawdown_order=['non_reg'], calendar_year=2026 + year))


@pytest.mark.parametrize('cost, gains', [
    (400_000, [0, 50_000]),        # sold below cost, then above it: the loss waits in the pot
    (120_000, [90_000, 240_000]),  # half of the gain of 180,000, then the rest and the growth
])
def test_half_is_sold_and_the_rest_doubles(cost, gains):
    """300,000: 150,000 is withdrawn, the rest grows to 300,000 and is sold.
    The gains add up to 450,000 less the cost."""
    state = SimState(non_reg_balance=POT, non_reg_acb=cost,
                     jurisdiction_state={'canada': _default_canada_state()})
    assert sum(gains) == 450_000 - cost
    # Net of tax, so the first target is what 150,000 leaves.
    first, state = _withdraw(state, 0, target=150_000 - 0.30 * 0.5 * gains[0])
    second, state = _withdraw(state, 1, target=1_000_000, growth=1.0)
    assert [first.realized_capital_gains, second.realized_capital_gains] == pytest.approx(gains)


def test_a_negative_cost_stays_in_the_total_gain():
    """50,000 at a cost of -5,000: the gain is 55,000, over two shortfall sales and the estate.

    A sale's gain is capped at its proceeds, so the two sales report 50,000 and the
    cost stays at -5,000. The estate taxes the other 5,000 on the empty pot: that tax
    comes late, and none of it is lost.

    Only issue #645 can make the cost negative: a property sold for less than its
    debt takes the difference off the pot and off its cost. Whoever fixes #645
    removes this test and the next one.
    """
    config = SimulationConfig(
        projection_years=5, start_year=2026, margin_available=0.0, house_value=0.0,
        mortgage_balance=0.0, mortgage_rate=0.05, frozen_brackets=True, non_reg_yield_rate=0.0,
        family_members=[{'role': 'primary', 'birth_year': 1985, 'gross_income': 0},
                        {'role': 'spouse', 'birth_year': 1985, 'gross_income': 0}])
    state = SimState(non_reg_balance=50_000, non_reg_acb=-5_000,
                     jurisdiction_state={'canada': _default_canada_state()})
    years = []
    for year, bills in enumerate([10_000, 40_000]):  # no income, and a tax rate of 0
        result, state = simulate_year_pure(state=state, year=year, inputs=_build_year_inputs(
            allocations={'non_reg': 0.0, '_annual_savings': 0.0}, config=config,
            investment_return=0.0, primary_marginal_rate=0.0, year_brackets=_flat_tax(0.0),
            after_tax_income=0.0, living_costs=bills, calendar_year=2026 + year))
        years.append(result)
    assert [r.non_reg_balance for r in years] == pytest.approx([40_000, 0])
    assert [r.non_reg_acb for r in years] == pytest.approx([-5_000, -5_000])
    assert [r.realized_capital_gains for r in years] == pytest.approx([10_000, 40_000])
    taxed = 0.0
    for result in years:
        taxed += result.realized_capital_gains
        assert taxed + result.non_reg_balance - result.non_reg_acb == pytest.approx(55_000)
    # Half of the last 5,000 is income on the last returns, all of it in the lowest bracket.
    lowest = default_tax_provider().get_combined_brackets(2027, 'quebec')[0]['rate']
    estate = compute_after_tax_estate(years, objective_cfg(config))
    assert estate.non_reg_tax == pytest.approx(0.5 * 5_000 * lowest)


def test_a_withdrawal_never_raises_a_negative_cost():
    """The withdrawal's gain is capped at the proceeds, so 10,000 sold reports
    10,000 and not 11,000. The other 1,000 must stay in the pot (#645, as above)."""
    state = SimState(non_reg_balance=50_000, non_reg_acb=-5_000,
                     jurisdiction_state={'canada': _default_canada_state()})
    # Net of tax: half of the 10,000 is taxed at 30%.
    result, _ = _withdraw(state, 0, target=8_500)
    assert result.realized_capital_gains == pytest.approx(10_000)
    assert result.non_reg_balance == pytest.approx(40_000)
    assert result.non_reg_acb == pytest.approx(-5_000)
