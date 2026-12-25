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


# Captured on origin/main (2ebaa05) BEFORE the refactor. Issue #788 then moved
# total_assets alone, by -0.21 in year 1 and -250.83 in year 28: this household
# lives in Ontario, whose bracket limits were corrected. Each tuple is
# (year, cpp_income, oas_income, pension_income, drawdown_income,
#  drawdown_net_target, total_assets) for one projected year, in either time step.
CHARACTERIZATION_BASELINE = [
    (1, 0.0, 0.0, 0.0, 0.0, 0.0, 498034.3885995629),
    (2, 0.0, 0.0, 0.0, 0.0, 0.0, 567760.3231372127),
    (3, 0.0, 0.0, 0.0, 0.0, 0.0, 642434.4327096915),
    (4, 0.0, 0.0, 0.0, 0.0, 0.0, 722290.0554932343),
    (5, 0.0, 0.0, 0.0, 0.0, 0.0, 807635.0634453956),
    (6, 0.0, 0.0, 0.0, 0.0, 0.0, 898902.9062942851),
    (7, 0.0, 0.0, 0.0, 0.0, 0.0, 996395.1458520298),
    (8, 0.0, 0.0, 0.0, 0.0, 0.0, 1100447.3556368498),
    (9, 0.0, 0.0, 0.0, 0.0, 0.0, 1211459.1220949066),
    (10, 0.0, 0.0, 0.0, 0.0, 0.0, 1329853.706177824),
    (11, 0.0, 0.0, 0.0, 0.0, 0.0, 1456705.5847210013),
    (12, 0.0, 0.0, 0.0, 0.0, 0.0, 1591962.6022705506),
    (13, 0.0, 0.0, 0.0, 0.0, 0.0, 1736135.1562624327),
    (14, 0.0, 0.0, 0.0, 0.0, 0.0, 1889734.6839556412),
    (15, 0.0, 0.0, 0.0, 0.0, 0.0, 2053314.4531279248),
    (16, 13200.0, 8908.0, 9000.0, 0.0, 0.0, 2195812.2474038596),
    (17, 13200.0, 8908.0, 9000.0, 0.0, 0.0, 2347194.126990938),
    (18, 13200.0, 8908.0, 9000.0, 0.0, 0.0, 2507996.8558622687),
    (19, 13200.0, 8908.0, 9000.0, 0.0, 0.0, 2678789.3083062917),
    (20, 24000, 17816.0, 9000, 11184.0, 11184.0, 2827154.823639022),
    (21, 24000, 17816.0, 9000, 11184.0, 11184.0, 2984354.7885847026),
    # Years 22-28: forced RRIF minimum priced progressively + OAS clawback
    # (#825), and #1001 nets the RRIF after-tax into the discretionary
    # drawdown target -- the mandatory minimum's after-tax proceeds fund
    # the net spending shortfall first, so drawdown_net_target drops to 0
    # (the RRIF covers it) and drawdown_income is the RRIF gross only (no
    # discretionary TFSA draw). total_assets rises (TFSA preserved).
    (22, 24000, 17816.0, 9000, 55729.29382836383, 0.0, 3134365.571932136),
    (23, 24000, 17816.0, 9000, 57406.23894265369, 0.0, 3292620.0503919045),
    (24, 24000, 17816.0, 9000, 59140.97043722077, 0.0, 3459580.407776852),
    (25, 24000, 17816.0, 9000, 60923.209783042184, 0.0, 3635739.508969184),
    (26, 24000, 17816.0, 9000, 114042.859639776, 0.0, 3807861.6983290096),
    (27, 24000, 17760.92209999802, 9000, 117427.45600649116, 0.0, 3988784.8752312623),
    (28, 24000, 17483.5372912493, 9000, 120873.59383512283, 0.0, 4178991.608846979),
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
