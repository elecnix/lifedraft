"""Issue #736: the asset-location report shows each score in its own unit, says when the
plans weren't checked, and recommends nothing when placements tie."""
import pytest

import optimize
from asset_location_optimize import (
    format_asset_location, format_cross_member_location, recommend_asset_location,
    recommend_cross_member_location,
)
from objective import (
    MAX_NET_BENEFIT, MAX_PROBABILITY_SUCCESS, MIN_YEARS_TO_MORTGAGE_FREE, OBJECTIVES,
)
from test_issue_473_asset_location_optimization import _household_declaring_foreign_in
from test_issue_859_cross_member_asset_location import DOMESTIC, _cfg

NOT_CHECKED = 'in 9 of 50 projection years, living costs are not declared.'


@pytest.fixture
def report(monkeypatch):
    """``run(objective, declared, other)``: the printed report when the best plan of each
    placement has this ``(score, ruined, reason)``. The foreign funds are declared in the
    TFSA, and the other placement holds them in the RRSP."""
    def run(objective, declared, other):
        plans = iter([declared, other])

        def best_plan(*args, **kwargs):
            score, ruined, reason = next(plans)
            return [{'strategy': 'balanced', 'objective_score': score, 'ruined': ruined,
                     'solvency': {'engaged': ruined or reason is None,
                                  'unchecked_reason': reason}}]
        monkeypatch.setattr(optimize, 'run_optimization', best_plan)
        cfg = _household_declaring_foreign_in('tfsa')
        return format_asset_location(recommend_asset_location(cfg, objective=objective))
    return run


def test_only_an_objective_in_dollars_prints_dollars(report):
    dollars = report(MAX_NET_BENEFIT, (1_000, False, None), (3_500, False, None))
    assert 'over the worst placement: $2,500' in dollars
    assert '$         3,500' in dollars
    success = report(MAX_PROBABILITY_SUCCESS, (0.25, False, None), (0.75, False, None))
    assert '$' not in success
    assert 'over the worst placement: 0.50' in success
    assert '0.75' in success
    years = report(MIN_YEARS_TO_MORTGAGE_FREE, (-12, False, None), (-10, False, None))
    assert '$' not in years and '-10.00' in years


def test_every_other_objective_counts_dollars():
    assert {name for name, objective in OBJECTIVES.items()
            if not objective.counts_dollars} == {
        'max_probability_success', 'min_years_to_mortgage_free'}


def test_a_plan_that_was_not_checked_or_fails_says_so_on_its_row(report):
    text = report(MAX_NET_BENEFIT, (1_000, True, None), (3_500, False, NOT_CHECKED))
    declared = next(line for line in text.splitlines() if 'As declared' in line)
    other = next(line for line in text.splitlines() if 'Foreign equity in RRSP' in line)
    assert declared.endswith('bills unpaid')
    assert other.endswith('not checked')
    assert f'Not checked, for "Foreign equity in RRSP": {NOT_CHECKED}' in text


def test_checked_plans_get_no_mark(report):
    text = report(MAX_NET_BENEFIT, (1_000, False, None), (3_500, False, None))
    assert 'not checked' not in text.lower() and 'bills unpaid' not in text


def test_the_winner_is_recommended_for_its_score(report):
    text = report(MAX_NET_BENEFIT, (1_000, False, None), (3_500, False, None))
    assert 'Hold the foreign-equity sleeve in the RRSP (best score by max_net_benefit)' in text
    assert 'lowest withholding-tax drag' not in text


def test_a_tie_recommends_nothing(report):
    text = report(MAX_PROBABILITY_SUCCESS, (1.0, False, None), (1.0, False, None))
    assert 'The best placements tie by max_probability_success, so none is recommended.' in text
    assert 'Hold the' not in text
    assert 'worst placement' not in text


def test_a_tie_between_members_recommends_nothing():
    # Domestic funds lose no withholding tax, and both members have the same accounts.
    member = {'registered': {'tfsa': 100_000}}
    cfg = _cfg([{'id': 'first', **member}, {'id': 'second', **member}], DOMESTIC,
               {'member': 'first', 'kind': 'tfsa'})
    text = format_cross_member_location(recommend_cross_member_location(cfg))
    assert 'The best placements tie by max_family_after_tax_networth' in text
    assert 'Hold the' not in text
