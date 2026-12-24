"""The sale of a home the couple owns half of, when its cost isn't declared (#749).

A missing cost means the home was bought at its value at the start, so only its later
growth is a gain.
"""

import json
from pathlib import Path

import pytest

import input_contract
from simulation import FamilySimulation
from simulation_config import SimulationConfig

EXAMPLE = (Path(__file__).resolve().parent.parent
           / 'examples/lifedraft/single-run-two-adult/input.json')
HOME = 650_000
COSTS = 20_000
SELL = 2031
SOLD_AFTER_FIVE_YEARS = SELL - 2026

WHOLE = {'joint': [{'person': 'p1', 'pct': 0.5}, {'person': 'p2', 'pct': 0.5}]}
HALF = {'joint': [{'person': 'p1', 'pct': 0.25}, {'person': 'p2', 'pct': 0.25},
                  {'person': 'child_a', 'pct': 0.5}]}


def sale_year(owner, cost, growth=None, exempt=True):
    doc = json.loads(EXAMPLE.read_text(encoding='utf-8'))
    doc['liabilities'] = []
    home = next(p for p in doc['properties'] if p['kind'] == 'principal')
    home.update(owner=owner, acb=cost, value={'amount': HOME, 'as_of': '2026-06-30'},
                sale={'year': SELL, 'selling_costs': COSTS})
    if growth is not None:
        home['appreciation_rate'] = growth
    if not exempt:
        # A cottage takes the exemption from 2025 on, so part of the gain is taxed.
        home['designated_principal_residence_years'] = [
            {'from': '2015-01-01', 'to': '2024-12-31'}]
        doc['properties'].append({
            'id': 'cottage', 'kind': 'recreational', 'owner': WHOLE, 'acb': 200_000,
            'value': {'amount': 200_000, 'as_of': '2026-06-30'},
            'designated_principal_residence_years': [
                {'from': '2025-01-01', 'to': None}]})
    cfg = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    cfg.projection_years = SOLD_AFTER_FIVE_YEARS + 1
    return FamilySimulation(cfg).run()[-1]


@pytest.mark.parametrize('exempt', [True, False], ids=['exempt', 'partly taxed'])
@pytest.mark.parametrize('owner, share', [(WHOLE, 1), (HALF, 0.5)], ids=['whole', 'half'])
def test_a_home_sold_at_its_first_value_has_no_gain(owner, share, exempt):
    sold = sale_year(owner, None, exempt=exempt)
    assert sold.principal_sale_realized_gain == 0
    assert sold.principal_sale_disposition_tax == 0
    assert sold.principal_sale_proceeds_invested == pytest.approx((HOME - COSTS) * share)


@pytest.mark.parametrize('cost', [None, HOME, 400_000])
@pytest.mark.parametrize('owner, share', [(WHOLE, 1), (HALF, 0.5)], ids=['whole', 'half'])
def test_the_gain_is_the_couples_share_of_the_whole_gain(owner, share, cost):
    first_cost = HOME if cost is None else cost
    gain = HOME * 1.03 ** SOLD_AFTER_FIVE_YEARS - first_cost
    sold = sale_year(owner, cost, growth=0.03)
    assert sold.principal_sale_realized_gain == pytest.approx(gain * share)
