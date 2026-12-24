"""Issue #278: a monthly run deploys year-0 cash inside the one real year 0.

The monthly path used to run a whole extra ``simulate_year_pure(year=0)`` to
place a borrowed lump sum or withdrawn registered cash, discard that step's
result, keep the state it had advanced, and then run year 0 again. Assets ran a
year ahead of the mortgage schedule, and a household with a drawn margin crashed
on an input the extra step never passed.

Every test drives ``FamilySimulation.run()`` (DP#11). Figures are fabricated
round numbers (DP#4/DP#15).

**The tolerance.** The two time steps place the same dollars and differ only in
the gross annual return they apply: ``r`` yearly, ``e = (1 + r/12)**12 - 1``
monthly. A pot grows by ``1 + r - d`` or ``1 + e - d``, where ``d`` is the tax on
its declared yield, the same in both. While ``d <= r`` the ratio of the two is at
most ``g = 1 + e - r``, so after ``n`` years
``yearly <= monthly <= yearly * g**n``. At 6% ``g`` is 1.0017; a run that is one
year ahead is out by about 1.05, some thirty times the band.
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "architecture"))
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import countries.canada  # noqa: F401 -- registers the Canada jurisdiction providers

import contract_schema
import input_contract
import simulation_state
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy
from test_dp_income_scenario_reaches_engine import _two_generation_subset
from trajectory_invariants import assert_invariant, run_path_ctx

START_YEAR = 2026
YEARS = 5
RETURN = 0.06
CASH = 50_000.0
INCOME = 100_000.0
SAVINGS_RATE = 0.12
SAVINGS = INCOME * SAVINGS_RATE
CENT = 0.01


def _config(time_step, *, tfsa_room=200_000.0, rrsp_room=0.0, savings_rate=SAVINGS_RATE,
            annual_return=RETURN, margin=0.0, children=(), spouse=None, **extra):
    if annual_return == 0.0:
        # No yield either, or its tax would shrink a pot that earns nothing.
        extra['non_reg_yield_rate'] = 0.0
    return SimulationConfig(
        projection_years=YEARS, start_year=START_YEAR, time_step=time_step,
        investment_return=annual_return, savings_rate=savings_rate,
        house_value=600_000.0 if margin else 0.0,
        mortgage_balance=100_000.0 if margin else 0.0,
        mortgage_rate=0.05, margin_available=margin,
        family_members=[{
            'role': 'primary', 'gross_income': INCOME, 'birth_year': 1985,
            'rrsp_room_accumulated': rrsp_room,
            'tfsa_room_accumulated': tfsa_room}] + ([spouse] if spouse else []),
        children=list(children), **extra)


def _strategy(**pcts):
    base = dict.fromkeys(('rrsp_pct', 'spousal_rrsp_pct', 'tfsa_pct',
                          'fhsa_pct', 'resp_pct', 'non_reg_pct'), 0.0)
    # tfsa_pct is split evenly between two spouse slots; this household has one
    # adult, so the other half lands in the non-registered residual.
    return AllocationStrategy(name='issue_278', spousal_splitting=False,
                              **(base | (pcts or {'tfsa_pct': 1.0})))


def _run(time_step, *, lump_sum=0.0, free_cash=0.0, strategy=None, **config):
    return FamilySimulation(
        _config(time_step, **config), strategy=strategy or _strategy(),
        use_readvanceable=False, lump_sum=lump_sum, free_cash=free_cash).run()


def _example_config(time_step):
    """The shipped example household, trimmed to its two-generation couple."""
    with open(contract_schema.EXAMPLE_PATH) as fh:
        doc = _two_generation_subset(json.load(fh))
    doc["assumptions"]["time_step"] = time_step
    return SimulationConfig.from_dict(input_contract.to_internal_config(doc))


def _assert_within_monthly_compounding(monthly, yearly):
    growth = 1 + ((1 + RETURN / 12) ** 12 - 1) - RETURN
    for n, (m, y) in enumerate(zip(monthly, yearly, strict=True), start=1):
        low, high = y.total_assets - CENT, y.total_assets * growth ** n + CENT
        assert low <= m.total_assets <= high, (
            f"year index {n - 1}: monthly total_assets {m.total_assets:,.2f} is "
            f"outside [{low:,.2f}, {high:,.2f}], the band monthly compounding "
            f"allows around the yearly {y.total_assets:,.2f}")


CASH_KINDS = [pytest.param({'lump_sum': CASH}, id='lump_sum'),
              pytest.param({'free_cash': CASH}, id='free_cash')]


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('cash', [
    *CASH_KINDS,
    pytest.param({'lump_sum': CASH, 'free_cash': CASH}, id='both'),
    pytest.param({}, id='none')])
def test_the_year_step_runs_once_per_year(monkeypatch, time_step, cash):
    years = []
    real_step = simulation_state.simulate_year_pure

    def counting_step(state, year, *args, **kwargs):
        years.append(year)
        return real_step(state, year, *args, **kwargs)

    monkeypatch.setattr(simulation_state, 'simulate_year_pure', counting_step)
    _run(time_step, **cash)
    assert years == list(range(YEARS))


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_the_example_household_runs_with_a_lump_sum(time_step):
    cfg = _example_config(time_step)
    results = FamilySimulation(cfg, lump_sum=1.0).run()
    assert len(results) == cfg.projection_years


@pytest.mark.parametrize('cash', CASH_KINDS)
def test_monthly_matches_yearly_within_monthly_compounding(cash):
    _assert_within_monthly_compounding(_run('monthly', **cash), _run('yearly', **cash))


@pytest.mark.parametrize('cash', CASH_KINDS)
def test_year_zero_books_the_cash_and_the_savings_once(cash):
    """At a zero return, with no RRSP refund and flat pay, closing assets are
    exactly the dollars that went in: the cash once, the savings once a year."""
    results = _run('monthly', annual_return=0.0, salary_growth=0.0, **cash)
    assert sum(results[0].contributions.values()) == pytest.approx(CASH + SAVINGS)
    for n, r in enumerate(results, start=1):
        assert r.total_assets == pytest.approx(CASH + n * SAVINGS), f"year {r.year}"


@pytest.mark.parametrize('cash', CASH_KINDS)
def test_savings_never_reuse_the_room_the_cash_filled(cash):
    """TFSA room for the cash and nothing more: the year's savings must spill to
    the non-registered account, not be clamped away by a full TFSA."""
    first = _run('monthly', tfsa_room=CASH, annual_return=0.0, **cash)[0]
    assert first.contributions['primary_tfsa'] == pytest.approx(CASH)
    assert first.contributions['non_reg'] == pytest.approx(SAVINGS)
    assert first.total_assets == pytest.approx(CASH + SAVINGS)


def test_free_cash_takes_room_before_the_lump_as_in_the_yearly_path():
    """With room for one of the two, the withdrawn cash keeps the TFSA and the
    borrowed lump, whose interest is then deductible, goes non-registered."""
    kwargs = dict(lump_sum=30_000.0, free_cash=20_000.0, tfsa_room=20_000.0,
                  savings_rate=0.0, margin=30_000.0)
    monthly, yearly = _run('monthly', **kwargs)[0], _run('yearly', **kwargs)[0]
    assert monthly.contributions == pytest.approx(yearly.contributions)
    assert monthly.contributions['primary_tfsa'] == pytest.approx(20_000.0)
    assert monthly.contributions['non_reg'] == pytest.approx(30_000.0)


def _child_run(time_step, *, cash=None, **kwargs):
    """No other room, so the cash's first stop is the RESP."""
    return _run(time_step, **(cash or {'lump_sum': CASH}), tfsa_room=0.0, savings_rate=0.0,
                children=[{'name': 'child_a', 'birth_year': 2020}], **kwargs)


def test_the_lump_reaches_the_resp_and_earns_its_grant():
    monthly, yearly = _child_run('monthly'), _child_run('yearly')
    assert yearly[0].contributions['resp'] > 0, "non-vacuity"
    assert monthly[0].contributions == pytest.approx(yearly[0].contributions)
    _assert_within_monthly_compounding(monthly, yearly)


@pytest.mark.parametrize('cash', CASH_KINDS)
def test_cash_invested_in_the_resp_is_not_a_cash_shortfall(cash):
    """The invested cash is an inflow (``borrowed_investment`` or
    ``free_cash_invested``) as well as an outflow. Leaving out any of it, such
    as the lump's RESP slice, invents a shortfall of that size. Living costs
    take all but 100 dollars of the pay, so any missing inflow shows."""
    probe = _child_run('yearly', cash=cash, living_costs=1.0)[0]
    living_costs = probe.after_tax_income - 100.0
    for time_step in ('yearly', 'monthly'):
        first = _child_run(time_step, cash=cash, living_costs=living_costs)[0]
        assert first.contributions['resp'] > 100.0, "non-vacuity"
        assert first.solvency_engaged
        assert first.solvency_shortfall == pytest.approx(0.0), time_step


@pytest.mark.parametrize('cash', CASH_KINDS)
def test_the_resp_ceiling_is_shared_by_the_cash_and_the_savings(cash):
    """The cash fills this year's RESP capacity, so the savings add nothing."""
    kwargs = dict(tfsa_room=0.0, children=[{'name': 'child_a', 'birth_year': 2020}],
                  strategy=_strategy(resp_pct=1.0))
    alone = _run('monthly', savings_rate=0.0, **kwargs, **cash)[0]
    with_savings = _run('monthly', **kwargs, **cash)[0]
    assert alone.contributions['resp'] > 0, "non-vacuity"
    assert with_savings.contributions['resp'] == pytest.approx(
        alone.contributions['resp'])
    assert sum(with_savings.contributions.values()) == pytest.approx(CASH + SAVINGS)


@pytest.mark.parametrize('cash', CASH_KINDS)
def test_the_fhsa_room_is_shared_by_the_cash_and_the_savings(cash):
    cfg = _config('monthly', tfsa_room=0.0, annual_return=0.0, living_costs=1.0)
    cfg.family_members[0]['fhsa_room_accumulated'] = 8_000.0
    sim = FamilySimulation(cfg, strategy=_strategy(fhsa_pct=1.0),
                           use_readvanceable=False, **cash)
    assert sim.has_fhsa, "non-vacuity"
    first = sim.run()[0]
    assert first.contributions['fhsa'] == pytest.approx(8_000.0)
    # What the step really booked, after its own room clamp.
    assert first.contributions_total == pytest.approx(CASH + SAVINGS)
    assert first.contributions['non_reg'] == pytest.approx(CASH + SAVINGS - 8_000.0)


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('field, declared, amount', [
    ('transaction_cost_year0', {'transaction_cost_year0': 5_000.0}, 5_000.0),
    ('transaction_cost_year0', {'transaction_cost_year0': -5_000.0}, -5_000.0),
    # 50,000 parked at 0% for half a year, instead of earning 6%.
    ('deployment_lag_cost',
     {'cash_out': CASH, 'deployment_lag_months': 6,
      'deployment_lag_parking_rate': 0.0}, 1_500.0),
    # Four yearly tranches: 50,000 x 6% x 3/2.
    ('deployment_schedule_cost',
     {'cash_out': CASH, 'deployment_schedule_years': 4,
      'deployment_schedule_parking_rate': 0.0}, 4_500.0),
])
def test_a_year0_cost_reduces_what_the_lump_deploys(time_step, field, declared, amount):
    """A cost lowers the invested principal; a net credit never raises it above
    what was borrowed."""
    first = _run(time_step, lump_sum=CASH, savings_rate=0.0, **declared)[0]
    assert getattr(first, field) == pytest.approx(amount)
    assert sum(first.contributions.values()) == pytest.approx(CASH - max(amount, 0.0))


SPOUSE = {'role': 'spouse', 'gross_income': 40_000.0, 'birth_year': 1986,
          'rrsp_room_accumulated': 5_000.0, 'tfsa_room_accumulated': 0.0}
SPLITTING = AllocationStrategy(
    name='issue_278_splitting', spousal_splitting=True, rrsp_pct=0.4,
    spousal_rrsp_pct=0.4, tfsa_pct=0.0, fhsa_pct=0.0, resp_pct=0.0, non_reg_pct=0.2)


@pytest.mark.parametrize('cash', CASH_KINDS)
def test_a_couple_splits_the_cash_between_rrsps_as_in_the_yearly_path(cash):
    """Room for the cash and the savings together, so no yearly room is claimed
    twice and the two time steps must agree. Half the room, less than the cash,
    is the primary's own share, so the rest of the cash goes spousal."""
    kwargs = dict(rrsp_room=80_000.0, tfsa_room=0.0, spouse=SPOUSE,
                  strategy=SPLITTING, **cash)
    monthly, yearly = _run('monthly', **kwargs), _run('yearly', **kwargs)
    cash_only = _run('monthly', savings_rate=0.0, **kwargs)
    for name in ('primary_rrsp', 'spousal_rrsp'):
        alone = cash_only[0].contributions[name]
        assert alone > 0, "non-vacuity"
        assert monthly[0].contributions[name] == pytest.approx(
            yearly[0].contributions[name])
        assert monthly[0].contributions[name] > alone
    _assert_within_monthly_compounding(monthly, yearly)


@pytest.mark.parametrize('cash', CASH_KINDS)
def test_savings_never_reuse_the_rrsp_room_the_cash_filled(cash):
    """RRSP room for the cash and nothing more. ``contributions_total`` is what
    the step booked after its own room clamp, so a slice claimed twice shows."""
    first = _run('monthly', rrsp_room=CASH - 5_000.0, tfsa_room=0.0, spouse=SPOUSE,
                 strategy=SPLITTING, living_costs=1.0, **cash)[0]
    savings = (INCOME + SPOUSE['gross_income']) * SAVINGS_RATE
    assert first.contributions['spouse_rrsp'] == pytest.approx(5_000.0)
    assert first.contributions['non_reg'] == pytest.approx(savings)
    assert first.contributions_total == pytest.approx(CASH + savings)


@pytest.mark.parametrize('declared, non_reg', [(None, 20_000.0), (25_000.0, 25_000.0)])
def test_only_the_non_registered_part_of_the_lump_is_deductible(declared, non_reg):
    """30,000 borrowed with 10,000 of TFSA room: the split, declared or not, sets
    the deductible interest, and it is the same in both time steps."""
    kwargs = dict(lump_sum=30_000.0, margin=30_000.0, tfsa_room=10_000.0,
                  savings_rate=0.0, refinance_advance_deductible_non_reg=declared)
    monthly, yearly = _run('monthly', **kwargs), _run('yearly', **kwargs)
    whole = _run('monthly', **(kwargs | {'tfsa_room': 0.0}))
    assert whole[0].margin_deductible_interest > 0, "non-vacuity"
    assert monthly[0].contributions['non_reg'] == pytest.approx(non_reg)
    assert monthly[0].margin_deductible_interest == pytest.approx(
        yearly[0].margin_deductible_interest)
    assert monthly[0].margin_deductible_interest == pytest.approx(
        whole[0].margin_deductible_interest * non_reg / 30_000.0)


def test_the_lump_is_traced_as_borrowed_once():
    """A drawn margin invested non-registered: same debt, same deductible share
    in both time steps."""
    kwargs = dict(lump_sum=30_000.0, margin=30_000.0, tfsa_room=0.0)
    monthly, yearly = _run('monthly', **kwargs), _run('yearly', **kwargs)
    assert yearly[0].margin_deductible_interest > 0, "non-vacuity"
    for m, y in zip(monthly, yearly, strict=True):
        assert m.margin_deductible_interest == pytest.approx(y.margin_deductible_interest)
        assert m.total_debt == pytest.approx(y.total_debt)
        assert m.mortgage_balance == pytest.approx(y.mortgage_balance)


@pytest.mark.parametrize('cash', CASH_KINDS)
@pytest.mark.parametrize('name', [
    'no_nan_or_inf', 'no_negative_balances', 'debt_never_negative', 'acb_le_fmv',
    'mortgage_conserves_principal', 'non_reg_grows_with_positive_return',
    'cash_flow_solvency_identity', 'total_secured_debt_within_charge_limit'])
def test_trajectory_invariants_hold_on_monthly_runs_with_year0_cash(name, cash):
    kwargs = dict(margin=CASH, tfsa_room=20_000.0, living_costs=40_000.0)
    results = _run('monthly', **kwargs, **cash)
    ctx = run_path_ctx(_config('monthly', **kwargs)) | {'gross_return': RETURN}
    assert ctx['opening_mortgage_balance'] and ctx['house_value'], "non-vacuity"
    assert_invariant(name, results, ctx)
