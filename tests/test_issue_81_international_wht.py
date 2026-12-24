#!/usr/bin/env python3
"""Issue #81: the international-equity withholding rate is portfolio input.

The 15% treaty-rate fallback stays named and explicit, while a declared rate
(including 0.0) reaches the same registered-growth path that compounds the
portfolio. The annual dollar cost is surfaced instead of existing only as an
invisible reduction of the net return.
"""

import copy
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_golden_trajectory_581 import _run, golden_household_config
from test_issue_859_cross_member_asset_location import (
    FOREIGN,
    HIGH,
    LOW,
    _cfg,
)
from test_issue_917_adapter_registered_composition import (
    FOREIGN_PRODUCT,
    _example_couple,
    _set_holdings,
)

import contract_schema
import input_contract as ic
from asset_location_optimize import rank_member_placements
from countries.canada.portfolio import PortfolioConfig
from countries.canada.tax_calc import WHT_TREATY_RATE, withholding_tax_drag
from output_plugins import YEAR_COLUMNS
from simulation_config import SimulationConfig
from simulation_state import SimState, _build_year_inputs, simulate_year_pure


def _portfolio_data(rate=None):
    data = {
        "accounts": {
            "rrsp": {
                "composition": {"intl_equity_pct": 1.0},
                "yield": {"foreign_income": 0.02},
            },
        },
    }
    if rate is not None:
        data["wht_rate_international"] = rate
    return data


def _run_one_year(portfolio):
    config = SimulationConfig(
        investment_return=0.07,
        family_members=[
            {"role": "primary", "gross_income": 130000,
             "rrsp_room_accumulated": 50000, "tfsa_room_accumulated": 40000},
            {"role": "spouse", "gross_income": 50000,
             "rrsp_room_accumulated": 20000, "tfsa_room_accumulated": 30000},
        ],
    )
    state = SimState.initial(config)
    state.jurisdiction_state["canada"]["adult_rrsp"]["primary"]["own"] = 100000
    allocations = {
        "primary_rrsp": 0, "spousal_rrsp": 0, "spouse_rrsp": 0,
        "primary_tfsa": 0, "spouse_tfsa": 0, "fhsa": 0,
        "non_reg": 0, "resp": 0,
        "_primary_income": 130000, "_spouse_income": 50000,
        "_annual_savings": 0,
    }
    result, _ = simulate_year_pure(
        state=state,
        year=0,
        inputs=_build_year_inputs(
            allocations=allocations,
            config=config,
            investment_return=0.07,
            registered_wht_drag=portfolio.registered_wht_drag(),
            use_readvanceable=False,
            mortgage_data={"end_balance": 0},
        ),
    )
    return result


def test_default_is_the_named_treaty_rate():
    portfolio = PortfolioConfig.from_dict(_portfolio_data())

    assert portfolio.wht_rate_international == WHT_TREATY_RATE
    assert portfolio.registered_wht_drag()["rrsp"] == pytest.approx(
        WHT_TREATY_RATE * 0.02 * 0.4
    )


def test_declared_zero_is_not_replaced_by_the_default():
    portfolio = PortfolioConfig.from_dict(_portfolio_data(rate=0.0))

    assert portfolio.wht_rate_international == 0.0
    assert "rrsp" not in portfolio.registered_wht_drag()


def test_null_rate_is_refused_instead_of_defaulted():
    data = _portfolio_data()
    data["wht_rate_international"] = None

    with pytest.raises(ValueError, match="is null"):
        PortfolioConfig.from_dict(data)


def test_contract_declares_one_portfolio_level_rate():
    doc = _example_couple()
    _set_holdings(doc, "rrsp", FOREIGN_PRODUCT)
    doc["assumptions"]["wht_rate_international"] = 0.25

    contract_schema.validate_contract(doc)
    cfg = ic.to_internal_config(doc)

    assert cfg["portfolio"]["wht_rate_international"] == 0.25
    portfolio = PortfolioConfig.from_dict(cfg["portfolio"])
    assert portfolio.wht_rate_international == 0.25
    assert portfolio.registered_wht_drag()["rrsp"] == pytest.approx(
        0.25 * 0.02 * 0.4
    )


def test_tax_calc_uses_the_same_named_default_and_declared_override():
    assert withholding_tax_drag('tfsa', 'international', 0.02) == pytest.approx(
        WHT_TREATY_RATE * 0.02 * 10000
    )
    assert withholding_tax_drag(
        'tfsa', 'international', 0.02, wht_rate_international=0.25
    ) == pytest.approx(50.0)


def test_growth_output_identifies_the_annual_withholding_cost():
    portfolio = PortfolioConfig.from_dict(_portfolio_data(rate=0.25))

    result = _run_one_year(portfolio)

    # Only the 40% international share of the 2% foreign yield is withheld in
    # this RRSP: $100,000 x 40% x 2% x 25% = $200.
    assert result.foreign_withholding_tax == pytest.approx(200.0)
    assert result.primary_rrsp == pytest.approx(100000 * 1.068)
    assert any(key == "foreign_withholding_tax" for key, _, _ in YEAR_COLUMNS)


def test_equal_gross_portfolios_diverge_with_international_withholding():
    low = golden_household_config()
    high = copy.deepcopy(low)
    for cfg, rate in ((low, 0.05), (high, 0.30)):
        cfg["portfolio"]["accounts"]["rrsp"] = _portfolio_data()["accounts"]["rrsp"]
        cfg["portfolio"]["wht_rate_international"] = rate

    low_run = _run(low)
    high_run = _run(high)

    assert low_run[-1].total_assets > high_run[-1].total_assets
    assert sum(r.foreign_withholding_tax for r in low_run) < sum(
        r.foreign_withholding_tax for r in high_run
    )


def test_cross_member_optimizer_uses_the_declared_portfolio_rate():
    base = _cfg([HIGH, LOW], FOREIGN,
                {"member": "high", "kind": "rrsp"})
    no_withholding = copy.deepcopy(base)
    high_withholding = copy.deepcopy(base)
    no_withholding["portfolio"] = {"wht_rate_international": 0.0}
    high_withholding["portfolio"] = {"wht_rate_international": 0.30}

    no_wht_scores = [row["objective_score"]
                     for row in rank_member_placements(no_withholding)]
    high_wht_scores = [row["objective_score"]
                       for row in rank_member_placements(high_withholding)]

    assert no_wht_scores[0] > high_wht_scores[0]
