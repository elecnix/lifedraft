"""Issue #857: what leaves a TFSA comes back as contribution room on 1 January of the next year, to its owner.

Source: https://www.canada.ca/en/revenue-agency/services/tax/individuals/topics/tax-free-savings-account/withdraw.html
Every test runs the engine. Three rules take money out: the planned withdrawal of a retired year, the sale that
covers a shortfall, and the emergency reserve.
"""
import pytest

from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy

START = 2026
LIMIT = 7_000  # what 2026 adds for the next year
MODES = pytest.mark.parametrize('mode', ['yearly', 'monthly'])
TFSA_ONLY = AllocationStrategy(name='tfsa only', rrsp_pct=0.0, spousal_rrsp_pct=0.0, tfsa_pct=1.0, resp_pct=0.0,
                               non_reg_pct=0.0, fhsa_pct=0.0)


def _adult(role, tfsa, *, pay=60_000, retired=False, room=0.0):
    return {'role': role, 'id': role, 'gross_income': 0 if retired else pay, 'birth_year': 1950 if retired else 1986,
            'retirement_age': 65, 'cpp_monthly_estimated': 0, 'tfsa_balance': tfsa, 'tfsa_room_accumulated': room}


def _run(mode, adults, spending, *, years=1, flows=(), growth=0.0, **config):
    """The years, and each adult's TFSA room and balance at the end."""
    settings = dict(
        projection_years=years, start_year=START, investment_return=growth, non_reg_yield_rate=0.0, inflation=0.0,
        salary_growth=0.0, province='quebec', house_value=0, mortgage_balance=0, mortgage_rate=0.05,
        amortization_years=25, margin_available=0, children=[], time_step=mode, savings_rate=0.0,
        living_costs=spending, family_members=adults, cash_flows=[{'year': y, 'amount': a} for y, a in flows],
        portfolio_data={'accounts': {'non_reg': {'balance': 0, 'cost_basis': 0}}},
        retirement_data={'spending_target': spending, 'oas_annual_max': 0.0})
    sim = FamilySimulation(SimulationConfig(**{**settings, **config}), strategy=TFSA_ONLY, use_readvanceable=False,
                           deduct_later=False)
    results = sim.run()
    return results, list(sim._state.jurisdiction_state['canada']['adult_tfsa'].values())


@MODES
def test_money_taken_out_for_a_bill_can_be_put_back_the_next_year(mode):
    """A bill of 50,000 in 2026, then a gift of 30,000 in 2027.

    The plan sends all of the gift to TFSAs, and the engine gives each adult's half of it: 15,000.
    The yearly limit alone would let in 7,000.
    """
    years, _ = _run(mode, [_adult('primary', 100_000)], 40_000, years=2, flows=[(2026, -50_000), (2027, 30_000)])
    bill, gift = years
    assert 100_000 - bill.primary_tfsa > 30_000 / 2
    assert bill.contributions['primary_tfsa'] == 0
    assert gift.contributions['primary_tfsa'] == pytest.approx(30_000 / 2)
    assert gift.primary_tfsa - bill.primary_tfsa == pytest.approx(30_000 / 2)


@MODES
def test_the_room_waits_for_the_next_january(mode):
    """A gift that arrives in the year of the bill goes in no TFSA: that year's room is still 0."""
    (year,), (tfsa,) = _run(mode, [_adult('primary', 100_000)], 40_000, flows=[(2026, -90_000), (2026, 30_000)])
    taken = 100_000 - tfsa['balance']
    assert taken > 30_000 and year.contributions['primary_tfsa'] == 0
    assert tfsa['room'] == pytest.approx(LIMIT + taken)


@MODES
@pytest.mark.parametrize('retired', [True, False])
def test_each_adult_gets_the_room_of_their_own_withdrawal(mode, retired):
    """The planned withdrawal of a retired couple, or the sale that covers a working couple's bill."""
    opening = 50_000, 30_000
    adults = [_adult(role, tfsa, retired=retired, pay=40_000)
              for role, tfsa in zip(('primary', 'spouse'), opening)]
    flows = [] if retired else [(2026, -60_000)]
    _, closing = _run(mode, adults, 65_000, flows=flows)
    taken = [before - after['balance'] for before, after in zip(opening, closing)]
    assert sum(taken) > 55_000 and all(taken) and taken[0] != taken[1]
    assert [a['room'] for a in closing] == pytest.approx([LIMIT + t for t in taken])


@MODES
def test_growth_that_is_taken_out_counts_too(mode):
    """50,000 grows by 10% in the year, and the retired owner takes everything out."""
    _, (tfsa,) = _run(mode, [_adult('primary', 50_000, retired=True)], 80_000, growth=0.10)
    assert tfsa['balance'] == pytest.approx(0)
    assert tfsa['room'] == pytest.approx(LIMIT + 55_000)


@MODES
@pytest.mark.parametrize('held_in, owner', [('tfsa', 0), ('tfsa_spouse', 1), (None, None)])
def test_the_reserve_and_a_sale_of_the_same_year_each_give_their_room_back_once(mode, held_in, owner):
    """A bill of 80,000 takes the whole reserve of 30,000, then part of the TFSAs. A reserve held in no account
    gives no room."""
    opening = 40_000
    (year,), closing = _run(mode, [_adult('primary', opening), _adult('spouse', opening)], 60_000,
                            flows=[(2026, -80_000)], emergency_reserve_target_months=6, emergency_reserve_rate=0.0,
                            emergency_reserve_instrument='cash', emergency_reserve_held_in=held_in)
    assert year.emergency_reserve_balance == 0
    # The balance of the account that holds the reserve leaves the reserve out from the start.
    assert sum(opening - tfsa['balance'] for tfsa in closing) > (0 if owner is None else 30_000) + 1_000
    assert [tfsa['room'] for tfsa in closing] == pytest.approx([LIMIT + opening - tfsa['balance'] for tfsa in closing])


@MODES
def test_a_planned_withdrawal_and_a_sale_of_the_same_year_both_count(mode):
    """A retired adult draws on the TFSA to live, then sells more of it for a bill of 20,000."""
    (year,), (tfsa,) = _run(mode, [_adult('primary', 100_000, retired=True)], 40_000, flows=[(2026, -20_000)])
    assert year.drawdown_net_delivered > 1_000 and year.solvency_covered > 1_000
    taken = 100_000 - tfsa['balance']
    assert taken == pytest.approx(year.drawdown_net_delivered + year.solvency_covered)
    assert tfsa['room'] == pytest.approx(LIMIT + taken)


@MODES
def test_regression_a_declared_room_only_gains_the_yearly_limit_without_a_withdrawal(mode):
    _, (tfsa,) = _run(mode, [_adult('primary', 50_000, room=12_345)], 40_000)
    assert tfsa['balance'] == 50_000
    assert tfsa['room'] == pytest.approx(12_345 + LIMIT)
