"""A search refuses a dated declaration no candidate could apply (#376).

A normal run already refuses a contribution (#488) or a loan prepayment (#513)
dated outside the projection. The searches hid it: Monte Carlo and SciPy scored
the refused run as a failed candidate, and dynamic programming ran without it.
"""
import json
import math
from pathlib import Path

import pytest

from countries.canada.strategies import STRATEGY_BALANCED
import simulate
from dp_optimizer import DPOptimizer
from monte_carlo_optimizer import MonteCarloOptimizer
from scipy_optimizer import ScipyOptimizer
from simulation_config import SimulationConfig

LATE_CONTRIBUTION = {'registered_contributions': [{
    'id': 'bonus', 'plan': 'tfsa', 'role': 'primary', 'year': 2050,
    'amount': 1_000.0, 'source': 'savings'}]}
LATE_PREPAYMENT = {'loan_prepayments': [{
    'id': 'lump', 'target': 'car', 'target_kind': 'consumer_loan',
    'on': '2050-06-30', 'amount': 1_000.0, 'source': 'savings'}]}


def _config(declared):
    return SimulationConfig.from_dict({
        'family': {'members': [{
            'role': 'primary', 'id': 'p1', 'birth_year': 1980,
            'retirement_age': 65, 'gross_income': 90_000,
            'rrsp_room_accumulated': 20_000, 'tfsa_room_accumulated': 20_000,
        }], 'children': []},
        'consumer_loans': [{
            'id': 'car', 'kind': 'car_loan', 'owner_shares': {'p1': 1.0},
            'balance': 10_000.0, 'rate': 0.05, 'payment_monthly': 100.0,
            'amortization_years': 10}],
        'assumptions': {'start_year': 2026, 'projection_years': 3,
                        'investment_return': 0.05, 'salary_growth': 0.0,
                        'inflation': 0.0, 'frozen_brackets': True},
        'savings': {'rate': 0.10},
        'tax': {'province': 'qc'},
        'household_budget': {'living_costs': 50_000.0},
        **declared,
    })


SEARCHES = {
    'dp': lambda c: DPOptimizer(c),
    'monte_carlo': lambda c: MonteCarloOptimizer(c, n_simulations=1),
    'scipy': lambda c: ScipyOptimizer(c),
}


@pytest.mark.parametrize('declared, message', [
    (LATE_CONTRIBUTION,
     r"registered_contributions\['bonus'\] is in 2050, outside the projection "
     r"2026-2028; it would never be booked"),
    (LATE_PREPAYMENT,
     r"loan prepayment 'lump' is dated 2050-06-30, outside the projection "
     r"2026-2028: it would never be applied"),
], ids=['contribution', 'prepayment'])
@pytest.mark.parametrize('search', SEARCHES)
def test_a_search_says_why_it_refuses(search, declared, message):
    with pytest.raises(ValueError, match=message):
        SEARCHES[search](_config(declared)).optimize([STRATEGY_BALANCED])


@pytest.mark.parametrize('search', SEARCHES)
def test_a_search_still_runs_what_it_can_apply(search):
    """The same declarations, dated inside the projection."""
    contribution = {**LATE_CONTRIBUTION['registered_contributions'][0], 'year': 2027}
    prepayment = {**LATE_PREPAYMENT['loan_prepayments'][0], 'on': '2027-06-30'}
    results = SEARCHES[search](_config({
        'registered_contributions': [contribution],
        'loan_prepayments': [prepayment],
    })).optimize([STRATEGY_BALANCED])
    score = results[0].total_score if search == 'dp' else results[0].score
    assert math.isfinite(score)


EXAMPLE = (Path(__file__).resolve().parents[1]
           / 'examples/lifedraft/single-run-two-adult/input.json')


def test_the_optimize_command_refuses_before_it_recommends(
        tmp_path, monkeypatch, capsys):
    """``simulate.py --optimize`` on a document whose contribution is too late.

    The loader refuses the date itself when it can date the horizon. It can't
    when the horizon names a person the document doesn't declare: the run then
    covers ten years, and only the search can see that 2090 is outside them.
    On main the command printed a refinancing recommendation scored -inf, and
    only then stopped with this message, in the Monte Carlo step after it."""
    doc = json.loads(EXAMPLE.read_text())
    # The route past the loader is issue #550: contract_people._horizon_end_year
    # returns None for a horizon person who isn't the primary, so the loader
    # skips its own date check. Once #550 refuses that person, this test needs
    # another document that loads with a date outside the projection.
    doc['decisions']['horizon']['person'] = 'p1_typo'
    doc['registered_contributions'] = [{
        'id': 'bonus', 'contributor': 'p1', 'account': 'p1_tfsa',
        'date': '2090-06-30', 'amount': 1_000, 'source': 'savings'}]
    path = tmp_path / 'input.json'
    path.write_text(json.dumps(doc))
    monkeypatch.setattr(
        'sys.argv', ['simulate.py', '--input', str(path), '--optimize'])
    with pytest.raises(ValueError, match=(
            r"registered_contributions\['bonus'\] is in 2090, outside the "
            r"projection 2026-2035; it would never be booked")):
        simulate.main()
    assert 'OPTIMIZER SAYS' not in capsys.readouterr().out
