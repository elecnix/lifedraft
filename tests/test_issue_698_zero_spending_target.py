"""Issue #698: a declared retirement spending of 0 is charged as 0, not as the default."""
import json
from pathlib import Path

import pytest

import input_contract
from countries.canada.retirement_transition import (
    DEFAULT_NET_REPLACEMENT_RATE, retirement_spending_target)
from liquidation_waterfall import assumed_spending
from simulation import FamilySimulation
from simulation_config import SimulationConfig

EXAMPLE = (Path(__file__).resolve().parents[1]
           / 'examples' / 'lifedraft' / 'minimal-two-adult' / 'input.json')


def _retired_years(target):
    """The first example's retired years, with this declared target (None: not declared)."""
    document = json.loads(EXAMPLE.read_text(encoding='utf-8'))
    document['assumptions']['retirement'].update(
        spending_target=target, net_replacement_rate=None)
    config = SimulationConfig.from_dict(input_contract.to_internal_config(document))
    results = FamilySimulation(config).run()
    retired = [r for r in results if r.any_retired]
    assert retired
    return config, results, retired


@pytest.mark.parametrize('target', [0, 1_000])
def test_a_declared_target_is_what_retirement_charges(target):
    config, results, retired = _retired_years(target)
    assert {r.retirement_spending_target for r in retired} == {target}
    assert all(r.living_costs_known for r in retired)
    assert assumed_spending(results, config.start_year) is None


def test_a_missing_target_still_uses_the_default():
    config, results, retired = _retired_years(None)
    assert all(r.retirement_spending_target > 1_000 for r in retired)
    assert {r.assumed_replacement_rate for r in retired} == {DEFAULT_NET_REPLACEMENT_RATE}
    assert "is an assumption" in assumed_spending(results, config.start_year)


def test_a_negative_target_is_refused():
    with pytest.raises(ValueError, match="spending_target"):
        retirement_spending_target(100_000, 0.65, -1)
