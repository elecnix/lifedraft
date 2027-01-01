#!/usr/bin/env python3
"""Epic #795 bite 1 characterization test (DP#26 -- behavior-preserving refactor).

The retirement transition was extracted from the fold's prologue (two inline
call sites: ``simulate_year`` and ``_run_monthly``) into a single registered
``retirement_income`` rule. This test guards the case the golden terminal
invariant cannot: a fabricated household that RETIRES mid-projection must
reproduce its full year-by-year trajectory (CPP, OAS, pension, drawdown,
drawdown_net_target, total_assets) byte-for-byte against the origin/main
baseline captured BEFORE the refactor -- for BOTH the yearly and the monthly
time-step folds (the monthly path is the second spelling the bite unifies).

The baseline below was captured on origin/main (commit 2ebaa05) by running
this exact fabricated household. It is embedded here as a regression pin: if
the extraction changes any number in any retirement year, this file goes red
with the year + field that moved. Round numbers, role-based names (DP#4/DP#15)
-- no real data.

Issue #825 INTENTIONALLY moved the forced-RRIF-minimum years (22-28): the
mandatory minimum's tax is now priced through the same progressive re-bracketing
+ per-spouse OAS-clawback machinery as the discretionary drawdown, not a flat
placeholder rate. The forced GROSS (``drawdown_income``) is unchanged; only the
after-tax reinvestment (``total_assets``) and, in the highest-income years, the
recovered ``oas_income`` move. Those years were repinned to the post-#825 engine;
every pre-forced-RRIF year is still the original origin/main capture.

Issue #1001 INTENTIONALLY moved the same years (22-28) again: the forced RRIF
minimum's after-tax proceeds now fund the net spending shortfall BEFORE the
discretionary drawdown is sized, so ``drawdown_net_target`` drops to 0 (the RRIF
covers it) and ``drawdown_income`` is the RRIF gross only (no discretionary TFSA
draw). ``total_assets`` rises (tax-free TFSA is preserved instead of drawn while
taxed RRIF cash is reinvested). Years 1-21 are still the original capture.

Issue #306 INTENTIONALLY moved ``total_assets`` in every year: the RRSP refund
now lands in the non-registered pot in the year it is received instead of
reaching no balance when no personal HELOC is drawn, so it compounds from the
next year on. No other column moved (CPP, OAS, pension, drawdown and the
drawdown target are unchanged), and the repin was regenerated from the engine.

Issue #616 INTENTIONALLY moved ``total_assets`` in every MONTHLY year, and the
later drawdown and OAS figures with it: the monthly run used to compound the
declared yearly return monthly. This household's allocations are the same in both
time steps, so both now reproduce one trajectory, the yearly one, which did not
move.

Run: uv run pytest tests/test_epic795_bite1_retirement_income_characterization.py -q
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from simulation_config import SimulationConfig
from simulation import FamilySimulation
from countries.canada.adapter import CanadaAdapter


def _char_household_config(time_step='yearly'):
    """A fabricated couple that retires mid-projection (primary born 1976,
    retirement_age 65 -> retires 2041 = projection year 16; spouse born 1980
    -> retires 2045 = year 20). Carries RRSP/TFSA balances + a pension so the
    drawdown the rule sizes and the RRIF minimum (age 71, year 26) both
    exercise the rule's full output path. Ontario, frozen brackets."""
    return {
        'family': {
            'members': [
                {'role': 'primary', 'birth_year': 1976, 'gross_income': 110_000,
                 'retirement_age': 65, 'cpp_monthly_estimated': 1_100,
                 'rrsp_room_accumulated': 35_000, 'tfsa_room_accumulated': 18_000,
                 'rrsp_balance': 250_000, 'tfsa_balance': 35_000,
                 'pension_income_annual': 9_000},
                {'role': 'spouse', 'birth_year': 1980, 'gross_income': 70_000,
                 'retirement_age': 65, 'cpp_monthly_estimated': 900,
                 'rrsp_room_accumulated': 20_000, 'tfsa_room_accumulated': 18_000,
                 'rrsp_balance': 120_000, 'tfsa_balance': 28_000},
            ],
            'children': [],
        },
        'accounts': {'resp_current_balance': 0, 'rrsp_annual_max': 31_000},
        'assumptions': {
            'start_year': 2026, 'projection_years': 28,
            'investment_return': 0.06, 'salary_growth': 0.02,
            'inflation': 0.02, 'frozen_brackets': True, 'time_step': time_step,
        },
        'portfolio': {
            'accounts': {
                'non_reg': {'balance': 0, 'cost_basis': 0,
                            'composition': {'cdn_equity_pct': 0.6, 'fixed_income_pct': 0.4},
                            'yield': {'eligible_dividends': 0.015, 'interest': 0.01}},
            },
        },
        'property': {
            'house_value': 750_000, 'mortgage_balance': 350_000,
            'mortgage_rate': 0.045, 'amortization_years': 20,
            'margin_available': 0, 'ltv_max': 0.80, 'heloc_readvance': False,
        },
        'savings': {'rate': 0.18},
        'retirement': {'spending_target': 62_000, 'rrif_conversion_age': 71,
                       'drawdown_order': ['tfsa', 'non_reg', 'rrsp']},
        'tax': {'province': 'ontario'},
    }


def _run_char(time_step):
    cfg = SimulationConfig.from_dict(_char_household_config(time_step))
    sim = FamilySimulation(cfg, adapter=CanadaAdapter(cfg),
                           use_readvanceable=False, deduct_later=False)
    return sim.run()


# Captured on origin/main (2ebaa05) BEFORE the refactor, then moved once by the
# Ontario corrections (#788, #303): the dividend credit rate, and Ontario's own
# brackets instead of Quebec's for the RRSP deduction, the investment income and
# the withdrawals. Year 1 is 833.52 lower: -870.47 for the RRSP deduction, +37.17
# for the tax on investments, -0.21 for the dividend credit. Each tuple is
# (year, cpp_income, oas_income, pension_income, drawdown_income,
#  drawdown_net_target, total_assets) for one projected year, in either time step.
CHARACTERIZATION_BASELINE = [
    (1, 0.0, 0.0, 0.0, 0.0, 0.0, 497201.0849071229),
    (2, 0.0, 0.0, 0.0, 0.0, 0.0, 566000.6538562156),
    (3, 0.0, 0.0, 0.0, 0.0, 0.0, 639653.9294246258),
    (4, 0.0, 0.0, 0.0, 0.0, 0.0, 718451.9423731217),
    (5, 0.0, 0.0, 0.0, 0.0, 0.0, 802699.9652136737),
    (6, 0.0, 0.0, 0.0, 0.0, 0.0, 892850.8013522716),
    (7, 0.0, 0.0, 0.0, 0.0, 0.0, 989195.2212105542),
    (8, 0.0, 0.0, 0.0, 0.0, 0.0, 1092060.6931679156),
    (9, 0.0, 0.0, 0.0, 0.0, 0.0, 1201847.1000958453),
    (10, 0.0, 0.0, 0.0, 0.0, 0.0, 1318978.1574986158),
    (11, 0.0, 0.0, 0.0, 0.0, 0.0, 1443902.8223730032),
    (12, 0.0, 0.0, 0.0, 0.0, 0.0, 1577096.785215587),
    (13, 0.0, 0.0, 0.0, 0.0, 0.0, 1719064.0500870685),
    (14, 0.0, 0.0, 0.0, 0.0, 0.0, 1870338.6079332584),
    (15, 0.0, 0.0, 0.0, 0.0, 0.0, 2031486.208669736),
    (16, 13200.0, 8908.0, 9000.0, 0.0, 0.0, 2172458.880588416),
    (17, 13200.0, 8908.0, 9000.0, 0.0, 0.0, 2322233.476328991),
    (18, 13200.0, 8908.0, 9000.0, 0.0, 0.0, 2481342.768794886),
    (19, 13200.0, 8908.0, 9000.0, 0.0, 0.0, 2650351.4618027313),
    (20, 24000, 17816.0, 9000, 11184.0, 11184.0, 2797318.384734498),
    (21, 24000, 17816.0, 9000, 11184.0, 11184.0, 2953052.7708194866),
    # Years 22-28: forced RRIF minimum priced progressively + OAS clawback
    # (#825), and #1001 nets the RRIF after-tax into the discretionary
    # drawdown target -- the mandatory minimum's after-tax proceeds fund
    # the net spending shortfall first, so drawdown_net_target drops to 0
    # (the RRIF covers it) and drawdown_income is the RRIF gross only (no
    # discretionary TFSA draw). total_assets rises (TFSA preserved).
    (22, 24000, 17816.0, 9000, 55729.29382836383, 0.0, 3105214.3213954023),
    (23, 24000, 17816.0, 9000, 57406.23894265369, 0.0, 3265891.400289412),
    (24, 24000, 17816.0, 9000, 59140.97043722077, 0.0, 3435568.7639127867),
    (25, 24000, 17816.0, 9000, 60923.209783042184, 0.0, 3614762.6989286346),
    (26, 24000, 17816.0, 9000, 113231.82819817538, 0.0, 3793921.5859271246),
    (27, 24000, 17760.92209999802, 9000, 116592.01989151147, 0.0, 3982599.9509798996),
    (28, 24000, 17483.5372912493, 9000, 120012.91207843159, 0.0, 4181332.8816640703),
]


_FIELDS = ('year', 'cpp_income', 'oas_income', 'pension_income',
           'drawdown_income', 'drawdown_net_target', 'total_assets')


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_retiring_household_trajectory_matches_origin_main(time_step):
    """Both time-step folds reproduce the origin/main trajectory for a
    household that retires mid-projection -- CPP/OAS/pension onset, drawdown
    sizing, RRIF minimum at 71, and total_assets, every year."""
    results = _run_char(time_step)
    baseline = CHARACTERIZATION_BASELINE
    assert len(results) == len(baseline), (
        f"{time_step}: projected {len(results)} years, baseline has "
        f"{len(baseline)} -- the household's projection_years changed")
    for res, base in zip(results, baseline):
        actual = (res.year, res.cpp_income, res.oas_income, res.pension_income,
                  res.drawdown_income, res.drawdown_net_target, res.total_assets)
        for i, (got, exp) in enumerate(zip(actual, base)):
            if isinstance(exp, float):
                assert got == pytest.approx(exp), (
                    f"{time_step} year {res.year} {_FIELDS[i]}: got {got!r}, "
                    f"expected {exp!r} (origin/main baseline moved -- the "
                    f"retirement_income extraction changed a number)")
            else:
                assert got == exp, (
                    f"{time_step} year {res.year} {_FIELDS[i]}: got {got!r}, "
                    f"expected {exp!r}")


def test_characterization_household_actually_retires():
    """Guard on the test's own premise: the household must reach retirement
    within the projection (else the trajectory pin is vacuous)."""
    results = _run_char('yearly')
    retired_years = [r for r in results if r.any_retired]
    assert retired_years, "the characterization household never retired -- the pin is vacuous"
    # Primary retires at 2041 (year 16); CPP/OAS must be nonzero from then.
    assert any(r.cpp_income > 0 for r in retired_years)
    assert any(r.oas_income > 0 for r in retired_years)
