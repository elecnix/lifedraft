"""Issue #509: the target of a partial claim, in the document's dollars.

This can't be tested honestly until #509 is repaired: the optimizer looks for the RRSP
ledger on an attribute that ``SimState`` doesn't have. The test sets that attribute by
hand, which the real program never does, so it proves nothing about a real run yet.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dollars import amounts_of_the_year
from rrsp_ledger import RRSPListLedger
from simulation_config import SimulationConfig
from simulation_state import SimState

START, INFLATION = 2026, 0.02


@pytest.mark.skip(reason="#509: the program never reaches this code")
def test_the_year_by_year_optimizer_states_its_target_in_the_documents_dollars(monkeypatch):
    """It tries to deduct half of 40,000 in 2036, when the pay is 146,279: down to
    126,279 of that year. The year's step converts a declared target, so without the
    correction it stopped at 153,934 and deducted nothing."""
    import dp_optimizer
    from strategy import list_strategies
    config = SimulationConfig(
        projection_years=12, start_year=START, inflation=INFLATION, salary_growth=INFLATION,
        children=[], family_members=[
            {"role": "primary", "id": "primary", "gross_income": 120_000, "birth_year": 1986,
             "retirement_age": 65}])
    tried = []

    def step(state, year, ctx):
        tried.append(amounts_of_the_year(ctx.config, year).deduct_later_bracket_target)
        return None, state
    monkeypatch.setattr(dp_optimizer, "simulate_year", step)
    state = SimState.initial(config)
    state.rrsp_ledger = RRSPListLedger()
    state.rrsp_ledger.add_contribution(0, 40_000)
    dp_optimizer.DPOptimizer(config)._optimize_deduct_later(
        state, 10, list_strategies()['balanced'], dp_optimizer.MAX_NET_BENEFIT, config, False,
        dp_optimizer.Decision(name="half", claim_fractions=[0.5]), 0.0)
    assert tried == [pytest.approx(126_279, abs=1)]
