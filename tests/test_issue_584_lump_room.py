"""Issue #584: the year's savings never claim room the year-0 lump sum filled.

``simulate_year`` placed the lump sum, then allocated the year's savings from
the room as it stood BEFORE the lump. The year step clamps each account to its
real room and moves the overlap nowhere, so those savings were in no account at
the end of the year.

Every test drives ``FamilySimulation.run()``, or the optimizer that calls it
(DP#11). Figures are fabricated round numbers (DP#4/DP#15).
"""
import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import countries.canada  # noqa: F401 -- registers the Canada jurisdiction providers

import optimize
import simulation
from countries.canada.rate_model import build_rate_path
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy
from test_golden_trajectory_581 import golden_household_config
from trajectory_invariants import assert_invariant

LUMP = 50_000.0
INCOME = 100_000.0
SAVINGS = 12_000.0
CHILD = {'name': 'child_a', 'birth_year': 2020}
RESP_CEILING = 2_500.0
PCTS = ('rrsp_pct', 'spousal_rrsp_pct', 'tfsa_pct', 'fhsa_pct', 'resp_pct', 'non_reg_pct')


def _strategy(spousal_splitting=False, **pcts):
    return AllocationStrategy(name='issue_584', spousal_splitting=spousal_splitting,
                              **(dict.fromkeys(PCTS, 0.0) | pcts))


def _config(*, primary=None, spouse=None, children=(), years=1, annual_return=0.0,
            time_step='yearly', **extra):
    def adult(role, room):
        return {'role': role, 'birth_year': 1985, 'gross_income': 0.0,
                'rrsp_room_accumulated': 0.0, 'tfsa_room_accumulated': 0.0} | room
    members = [adult('primary', {'gross_income': INCOME} | (primary or {}))]
    if spouse is not None:
        members.append(adult('spouse', spouse))
    # A one-dollar budget engages the solvency rule, the one that reports
    # ``contributions_total``: what was booked after the room clamp.
    return SimulationConfig(**({
        'projection_years': years, 'start_year': 2026, 'time_step': time_step,
        'savings_rate': SAVINGS / INCOME, 'living_costs': 1.0,
        'investment_return': annual_return, 'non_reg_yield_rate': 0.0,
        'house_value': 0.0, 'mortgage_balance': 0.0, 'mortgage_rate': 0.05,
        'margin_available': 0.0, 'family_members': members,
        'children': list(children)} | extra))


def _first_year(strategy, *, line_draw=0.0, free_cash=0.0, **config):
    """The lump is a refinance of ``LUMP``, unless ``config`` states another."""
    return FamilySimulation(_config(**({'cash_out': LUMP} | config)), strategy=strategy,
                            use_readvanceable=False, line_draw=line_draw,
                            free_cash=free_cash).run()[0]


TFSA = _strategy(tfsa_pct=1.0)
RRSP = _strategy(rrsp_pct=1.0)
FHSA = _strategy(fhsa_pct=1.0)
RESP = _strategy(resp_pct=1.0)


@pytest.mark.parametrize('strategy, household, filled', [
    pytest.param(TFSA, {'primary': {'tfsa_room_accumulated': LUMP}},
                 {'primary_tfsa': LUMP}, id='tfsa'),
    pytest.param(TFSA, {'primary': {'tfsa_room_accumulated': 25_000.0},
                        'spouse': {'tfsa_room_accumulated': 25_000.0}},
                 {'primary_tfsa': 25_000.0, 'spouse_tfsa': 25_000.0}, id='tfsa_couple'),
    pytest.param(RRSP, {'primary': {'rrsp_room_accumulated': LUMP}},
                 {'primary_rrsp': LUMP}, id='rrsp'),
    # With no other target, 30% of the savings goes to the spouse's own RRSP.
    pytest.param(_strategy(non_reg_pct=1.0),
                 {'spouse': {'rrsp_room_accumulated': LUMP}},
                 {'spouse_rrsp': LUMP}, id='rrsp_of_the_spouse'),
    pytest.param(FHSA, {'primary': {'fhsa_room_accumulated': 8_000.0}},
                 {'fhsa': 8_000.0}, id='fhsa'),
])
def test_savings_go_elsewhere_when_the_lump_filled_the_room(strategy, household, filled):
    first = _first_year(strategy, **household)
    assert first.contributions_total == pytest.approx(LUMP + SAVINGS)
    placed = {k: v for k, v in first.contributions.items() if v}
    assert placed == pytest.approx(
        filled | {'non_reg': LUMP + SAVINGS - sum(filled.values())})


def test_the_spousal_rrsp_shares_the_room_the_lump_used():
    splitting = _strategy(spousal_splitting=True, rrsp_pct=0.5, spousal_rrsp_pct=0.5)
    first = _first_year(splitting, primary={'rrsp_room_accumulated': LUMP}, spouse={})
    assert first.contributions['primary_rrsp'] == pytest.approx(LUMP / 2)
    assert first.contributions['spousal_rrsp'] == pytest.approx(LUMP / 2)
    assert first.contributions['non_reg'] == pytest.approx(SAVINGS)
    assert first.contributions_total == pytest.approx(LUMP + SAVINGS)


def test_the_lump_and_the_savings_share_one_resp_ceiling():
    first = _first_year(RESP, children=[CHILD])
    assert first.contributions['resp'] == pytest.approx(RESP_CEILING)
    assert first.contributions['non_reg'] == pytest.approx(
        LUMP + SAVINGS - RESP_CEILING)
    assert first.contributions_total == pytest.approx(LUMP + SAVINGS)


@pytest.mark.parametrize('room, tfsa', [
    pytest.param(LUMP + 20_000.0, LUMP + 6_000.0, id='room_for_all'),
    pytest.param(LUMP + 6_000.0, LUMP + 6_000.0, id='room_for_the_savings_exactly'),
    pytest.param(LUMP + 1_000.0, LUMP + 1_000.0, id='room_for_part_of_the_savings'),
    pytest.param(LUMP, LUMP, id='filled_exactly'),
    pytest.param(LUMP - 1_000.0, LUMP - 1_000.0, id='lump_larger_than_the_room'),
    pytest.param(0.0, 0.0, id='no_room'),
])
def test_savings_use_only_the_room_the_lump_leaves(room, tfsa):
    """One adult, so the strategy aims half of the 12,000 at the primary's TFSA."""
    first = _first_year(TFSA, primary={'tfsa_room_accumulated': room})
    assert first.contributions['primary_tfsa'] == pytest.approx(tfsa)
    assert first.contributions['non_reg'] == pytest.approx(LUMP + SAVINGS - tfsa)
    assert first.contributions_total == pytest.approx(LUMP + SAVINGS)


@pytest.mark.parametrize('case, filled, non_reg', [
    # The withdrawn cash and the lump fill the room together.
    pytest.param(dict(strategy=TFSA, cash_out=30_000.0, free_cash=20_000.0,
                      primary={'tfsa_room_accumulated': 50_000.0}),
                 {'primary_tfsa': 50_000.0}, SAVINGS, id='after_free_cash'),
    # The lifetime limit, not the yearly room, is what the lump fills.
    pytest.param(dict(strategy=FHSA, primary={'fhsa_room_accumulated': 8_000.0,
                                              'fhsa_lifetime_limit': 5_000.0}),
                 {'fhsa': 5_000.0}, 57_000.0, id='fhsa_lifetime_limit'),
    # Costs shrink what the lump invests, and the room it takes with it.
    pytest.param(dict(strategy=TFSA, transaction_cost_year0=10_000.0,
                      primary={'tfsa_room_accumulated': 50_000.0}),
                 {'primary_tfsa': 46_000.0}, 6_000.0, id='lump_net_of_costs'),
    # The household sends 30,000 of the lump to the non-registered account first.
    pytest.param(dict(strategy=TFSA, refinance_advance_deductible_non_reg=30_000.0,
                      primary={'tfsa_room_accumulated': 50_000.0}),
                 {'primary_tfsa': 26_000.0}, 36_000.0, id='declared_split'),
])
def test_savings_see_the_room_the_deployed_cash_really_took(case, filled, non_reg):
    first = _first_year(**case)
    placed = {k: v for k, v in first.contributions.items() if v}
    assert placed == pytest.approx(filled | {'non_reg': non_reg})
    assert first.contributions_total == pytest.approx(sum(placed.values()))


def test_the_lump_takes_its_room_before_the_savings():
    """The totals are the same in either order, so the order is read off the
    borrowed money: a lump that went first is all in the TFSA, and none of its
    interest is deductible."""
    borrowed = dict(house_value=600_000.0, mortgage_balance=100_000.0,
                    margin_available=LUMP, line_draw=LUMP, cash_out=0.0,
                    annual_return=0.05, non_reg_yield_rate=0.02)
    first = _first_year(TFSA, primary={'tfsa_room_accumulated': LUMP}, **borrowed)
    assert first.margin_deductible_interest == pytest.approx(0.0)
    assert _first_year(TFSA, **borrowed).margin_deductible_interest > 0, "non-vacuity"


def test_the_optimizer_scores_a_run_that_books_every_dollar(monkeypatch):
    runs = []
    real_run = simulation.FamilySimulation.run

    def recording_run(self):
        runs.append(real_run(self))
        return runs[-1]

    monkeypatch.setattr(simulation.FamilySimulation, 'run', recording_run)
    config = _config(primary={'tfsa_room_accumulated': LUMP}, house_value=600_000.0,
                     mortgage_balance=100_000.0, margin_available=LUMP)
    evaluated = optimize.evaluate_strategy_with_simulation(
        name='tfsa', strategy=TFSA, config=config, line_draw=LUMP,
        use_readvanceable=False,
        rate_path=build_rate_path('flat', 0.05, 5, 'fixed', [0.05], projection_years=1))
    assert runs, "non-vacuity: the optimizer must run the engine"
    assert runs[0][0].contributions_total == pytest.approx(LUMP + SAVINGS)
    assert evaluated['year_by_year'][0]['contributions']['non_reg'] == pytest.approx(SAVINGS)


# ── The class of defect: every allocated dollar is booked or reported ───────

def _golden(time_step, line_draw):
    d = copy.deepcopy(golden_household_config())
    d['assumptions']['time_step'] = time_step
    d['household_budget'] = {'annual_living_costs': 1.0}
    cfg = SimulationConfig.from_dict(d)
    cfg.living_costs = 1.0
    return FamilySimulation(cfg, use_readvanceable=False, line_draw=line_draw).run()


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('line_draw', [0.0, 100_000.0])
def test_the_golden_household_books_or_reports_every_allocated_dollar(time_step, line_draw):
    results = _golden(time_step, line_draw)
    assert any(r.contributions_total > 0 for r in results), "non-vacuity"
    assert_invariant('contributions_booked_or_refused', results, {'start_year': 2026})


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('strategy', [
    pytest.param(s, id=i) for i, s in
    (('tfsa', TFSA), ('rrsp', RRSP), ('fhsa', FHSA), ('resp', RESP))])
def test_every_allocated_dollar_is_booked_or_reported_every_year(time_step, strategy):
    config = _config(
        years=10, annual_return=0.05, time_step=time_step, children=[CHILD],
        cash_out=LUMP,
        primary={'tfsa_room_accumulated': 10_000.0, 'rrsp_room_accumulated': 10_000.0,
                 'fhsa_room_accumulated': 8_000.0},
        spouse={'tfsa_room_accumulated': 5_000.0, 'rrsp_room_accumulated': 5_000.0})
    results = FamilySimulation(config, strategy=strategy, use_readvanceable=False,
                               line_draw=0.0).run()
    assert any(r.contributions_total > 0 for r in results), "non-vacuity"
    assert_invariant('contributions_booked_or_refused', results, {'start_year': 2026})


def _three_years():
    return FamilySimulation(_config(years=3, salary_growth=0.0), strategy=TFSA,
                            use_readvanceable=False).run()


@pytest.mark.parametrize('extra, booked, gap', [
    pytest.param(-700.0, r'11,300\.00', r'\+700\.00', id='a_dollar_reached_no_account'),
    pytest.param(700.0, r'12,700\.00', r'-700\.00', id='a_dollar_was_booked_twice')])
def test_the_check_reports_a_booking_that_differs(extra, booked, gap):
    results = _three_years()
    results[1].contributions_total += extra
    with pytest.raises(AssertionError, match=(
            rf'2027.*\$12,000\.00 was allocated, \${booked} booked and \$0\.00 '
            rf'reported as refused; \${gap} is unaccounted for')):
        assert_invariant('contributions_booked_or_refused', results, {'start_year': 2026})


@pytest.mark.parametrize('field', ['own', 'spousal', 'spouse_own'])
def test_the_check_accepts_a_refusal_that_is_reported(field):
    results = _three_years()
    results[1].contributions_total -= 700.0
    setattr(results[1], f'rrsp_contribution_refused_{field}', 700.0)
    assert_invariant('contributions_booked_or_refused', results, {'start_year': 2026})


def test_the_check_reports_a_year_without_a_booking():
    """No year is skipped (#648): a booking of 0 beside an allocation is lost money."""
    results = _three_years()
    results[1].contributions_total = 0.0
    with pytest.raises(AssertionError, match=(
            r'2027.*\$12,000\.00 was allocated, \$0\.00 booked')):
        assert_invariant('contributions_booked_or_refused', results, {'start_year': 2026})


def test_a_household_without_living_costs_books_its_contributions():
    results = FamilySimulation(_config(years=2, living_costs=0.0), strategy=TFSA,
                               use_readvanceable=False).run()
    assert all(r.contributions_total > 0 for r in results)
    assert_invariant('contributions_booked_or_refused', results, {'start_year': 2026})
