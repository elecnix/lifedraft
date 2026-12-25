"""Issue #679: the optimizer tries every withdrawal order on every strategy.

It used to rank the strategies with the household's own withdrawal order, then
try the other orders on the winner alone. A strategy that lost that first
ranking could be the best of all with another order, and nobody was told.

Fabricated round numbers and role names only (DP#4, DP#15).
"""
import copy

import pytest

import optimize
from countries.canada import retirement_transition
from countries.canada.retirement_transition import DRAWDOWN_ORDER_CANDIDATES
from objective import MAX_AFTER_TAX_ESTATE, MAX_NET_BENEFIT
from optimize import _scenario_overlay, ranking_key, run_optimization

from test_golden_trajectory_581 import golden_household_config

OWN_ORDER = ['rrsp', 'non_reg', 'tfsa']


def _household():
    """Two earners who spend their RRSP first in retirement, and who can put
    all their savings either in their RRSPs or in their TFSAs.

    With their own order, all-RRSP wins. With the bracket-filling order,
    all-TFSA is better than anything all-RRSP can do.
    """
    cfg = copy.deepcopy(golden_household_config())
    cfg['assumptions'].update(horizon_age=90, investment_return=0.05)
    cfg['retirement'].update(spending_target=120_000, drawdown_order=list(OWN_ORDER))
    for member, income in zip(cfg['family']['members'], (70_000, 50_000)):
        member.update(gross_income=income, rrsp_room_accumulated=150_000,
                      tfsa_room_accumulated=150_000)
    cfg['strategies'] = {
        'all_rrsp': {'rrsp_pct': 1.0, 'tfsa_pct': 0.0, 'non_reg_pct': 0.0},
        'all_tfsa': {'rrsp_pct': 0.0, 'tfsa_pct': 1.0, 'non_reg_pct': 0.0},
    }
    return cfg


def _search(cfg, objective=MAX_NET_BENEFIT, **kwargs):
    return run_optimization(cfg, objective=objective, include_year_by_year=False, **kwargs)


def _own_order_scores(cfg, objective, **kwargs):
    """Each strategy's score when ``cfg``'s order is the household's own.

    These rows never go through the search of the orders, so they check it
    from outside.
    """
    return {(r['strategy'], r['draw_fraction']): r['objective_score']
            for r in _search(cfg, objective, **kwargs)
            if r['drawdown_order_id'] == 'configured'}


@pytest.mark.parametrize('objective', [MAX_NET_BENEFIT, MAX_AFTER_TAX_ESTATE],
                         ids=['net_benefit', 'after_tax_estate'])
def test_the_best_pair_wins_even_when_its_strategy_loses_with_the_own_order(objective):
    cfg = _household()
    results = _search(cfg, objective)

    # The premise: all-RRSP is first with the household's own order.
    own = {r['strategy']: r['objective_score'] for r in results
           if r['drawdown_order_id'] == 'configured'}
    assert max(own, key=own.get) == 'all_rrsp'

    # Every pair, priced by declaring each order as the household's own.
    pairs = {}
    for candidate in DRAWDOWN_ORDER_CANDIDATES:
        declared = copy.deepcopy(cfg)
        declared['retirement']['drawdown_order'] = list(candidate['order'])
        for (strategy, _), score in _own_order_scores(declared, objective).items():
            pairs[(strategy, candidate['id'])] = score
    best_strategy, best_order = max(pairs, key=pairs.get)
    assert best_strategy == 'all_tfsa'
    best_rrsp = max(score for (name, _), score in pairs.items() if name == 'all_rrsp')
    assert pairs[(best_strategy, best_order)] - best_rrsp > 100_000

    winner = results[0]
    assert winner['objective_score'] == pytest.approx(pairs[(best_strategy, best_order)], abs=0.01)
    assert winner['strategy'].startswith('all_tfsa + ')
    assert winner['drawdown_order_id'] == best_order


def test_every_strategy_is_ranked_with_every_order():
    results = _search(_household())
    ids = {'configured'} | {c['id'] for c in DRAWDOWN_ORDER_CANDIDATES}
    strategies = {r['strategy'] for r in results if r['drawdown_order_id'] == 'configured'}
    assert {'all_rrsp', 'all_tfsa'} <= strategies
    ranked = [(r['strategy'].split(' + ')[0], r['drawdown_order_id']) for r in results]
    assert sorted(ranked) == sorted((s, i) for s in strategies for i in ids)
    keys = [ranking_key(r, r['objective_score']) for r in results]
    assert keys == sorted(keys, reverse=True)


def _borrowing_household():
    """A readvanceable mortgage, a refinance that takes cash out, and plans
    that differ by the readvance and by when the RRSP deduction is claimed."""
    cfg = _household()
    cfg['property'].update(heloc_readvance=True, heloc_rate=0.05, margin_available=100_000)
    # A later deduction claims what lowers a 70,000 income to 65,000 each year.
    # The default is the bottom of the tax bracket, and these contributions are
    # too small to reach it, so the later deduction would wait for nothing.
    cfg['assumptions']['deduct_later_bracket_target'] = 65_000
    split = {'rrsp_pct': 0.5, 'tfsa_pct': 0.3, 'non_reg_pct': 0.2}
    cfg['strategies'] = {
        'readvance_now': {**split, 'prioritize_readvanceable': True, 'deduct_later': False},
        'readvance_later': {**split, 'prioritize_readvanceable': True, 'deduct_later': True},
        'plain_later': {**split, 'prioritize_readvanceable': False, 'deduct_later': True},
    }
    return cfg


def test_a_pair_keeps_everything_else_of_its_plan(monkeypatch):
    """Only the withdrawal order changes from one row of a plan to the next.
    The readvance, the deduction timing and the cash-out stay the plan's own."""
    cfg = _borrowing_household()

    def search(document):
        overlay = _scenario_overlay(document, 0.80, label='refinance')
        return _search(document, overlay=overlay)

    ranked = {(r['strategy'].split(' + ')[0], r['drawdown_order_id']):
              (r['objective_score'], r['readvanceable_mortgage'], r['deduct_later'])
              for r in search(cfg)}

    # The same plans, each order declared as the household's own. With no
    # candidate left to try, these runs never enter the search of the orders.
    monkeypatch.setattr(retirement_transition, 'DRAWDOWN_ORDER_CANDIDATES', [])
    expected = {}
    for order_id, order in [('configured', OWN_ORDER)] + [
            (c['id'], c['order']) for c in DRAWDOWN_ORDER_CANDIDATES]:
        declared = copy.deepcopy(cfg)
        declared['retirement']['drawdown_order'] = list(order)
        for r in search(declared):
            assert r['drawdown_order_id'] == 'configured'
            expected[(r['strategy'], order_id)] = (
                r['objective_score'], r['readvanceable_mortgage'], r['deduct_later'])

    # The premise: each part of a plan moves its score, so losing one shows.
    def score(strategy, order='bracket_fill'):
        return expected[(strategy, order)][0]
    assert abs(score('readvance_now') - score('readvance_later')) > 1
    assert abs(score('plain_later') - score('readvance_later')) > 1
    assert abs(score('readvance_now') - score('readvance_now', order='tfsa_first')) > 1

    assert ranked.keys() == expected.keys()
    for plan, (value, readvance, later) in expected.items():
        assert ranked[plan] == (pytest.approx(value, abs=0.01), readvance, later), plan


def test_each_order_draws_what_its_plan_drew(monkeypatch):
    """Half of the 100,000 left on the credit line is 50,000, with any order."""
    drawn = {}
    real = optimize.evaluate_strategy_with_simulation

    def recorded(**kwargs):
        drawn.setdefault(kwargs['name'], []).append(kwargs['line_draw'])
        return real(**kwargs)

    monkeypatch.setattr(optimize, 'evaluate_strategy_with_simulation', recorded)
    results = _search(_borrowing_household(), draw_fraction_options=[0.0, 0.5])
    strategies = {r['strategy'] for r in results if r['drawdown_order_id'] == 'configured'}
    assert len(drawn) == len(strategies) * (1 + len(DRAWDOWN_ORDER_CANDIDATES))
    for plan, amounts in drawn.items():
        assert sorted(amounts) == [0, 50_000], plan


def test_the_own_order_stays_ahead_of_an_order_that_changes_nothing():
    """A candidate that ends on the same figure doesn't replace the
    household's own order as the recommendation."""
    cfg = _household()
    cfg['retirement']['drawdown_order'] = ['tfsa', 'non_reg', 'rrsp']
    rows = [r for r in _search(cfg) if r['strategy'].split(' + ')[0] == 'all_tfsa'
            and r['drawdown_order_id'] in ('configured', 'tfsa_first')]
    assert rows[0]['objective_score'] == rows[1]['objective_score']
    assert [r['drawdown_order_id'] for r in rows] == ['configured', 'tfsa_first']


def test_only_an_identical_order_is_skipped(monkeypatch):
    """Two orders with the same accounts in the same sequence are one plan, so
    it runs once. An order that differs by one account is another plan."""
    same_as_own = {'id': 'same_as_own', 'label': 'Same as own', 'order': list(OWN_ORDER)}
    twin = dict(DRAWDOWN_ORDER_CANDIDATES[0], id='twin', label='Twin')
    longer = {'id': 'longer', 'label': 'Longer', 'order': OWN_ORDER + ['lif']}
    monkeypatch.setattr(retirement_transition, 'DRAWDOWN_ORDER_CANDIDATES',
                        [same_as_own, DRAWDOWN_ORDER_CANDIDATES[0], twin, longer])
    runs = []
    real = optimize.evaluate_strategy_with_simulation

    def counted(**kwargs):
        runs.append(kwargs['name'])
        return real(**kwargs)

    monkeypatch.setattr(optimize, 'evaluate_strategy_with_simulation', counted)
    results = _search(_household())

    assert {r['drawdown_order_id'] for r in results} == {'configured', 'tfsa_first', 'longer'}
    strategies = {r['strategy'] for r in results if r['drawdown_order_id'] == 'configured'}
    assert len(runs) == len(results) == 3 * len(strategies)
