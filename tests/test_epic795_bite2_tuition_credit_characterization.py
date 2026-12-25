#!/usr/bin/env python3
"""Epic #795 bite 2 characterization test (DP#9 -- behavior-preserving refactor).

The per-member tuition tax credit wiring was spelled TWICE in the fold's
prologue (``simulate_year`` and ``_run_monthly``); bite 2 collapses it into a
single shared helper (``simulation._tuition_credits_for``) both time-steps
call. This test guards the NON-ZERO path the golden fixture cannot: the
golden household declares NO tuition, so its credit is 0 everywhere and it
exercises only the zero path. A fabricated household that DOES declare
tuition (both taxed members, overlapping years, Quebec so the provincial
credit fires too) must reproduce its year-by-year trajectory byte-for-byte
against the origin/main baseline captured BEFORE the refactor -- for BOTH
the yearly and monthly time-step folds (the monthly path is the second
spelling the bite unifies).

The tuition credit's observable effect is on ``after_tax_income`` (the credit
is subtracted from each member's ``tax_on_income``, floored at 0): the
baseline's after_tax_income varies by year as the declared tuition_by_year
changes, then stabilizes once no more tuition is declared. ``total_assets`` is
0 here (no investment return, no savings) -- the signal is the tax/after-tax
figures, not the balance sheet.

The baseline below was captured on origin/main (d9a6283, which includes bite 1)
by running this exact fabricated household, and RE-CAPTURED after issue #530
(the projection now charges ``compute_total_tax``'s regular income tax instead
of the combined brackets alone). #530 moved every year's ``after_tax_income``
by the SAME $5,028.303 -- the two adults' non-refundable credits (personal
amounts plus the Canada Employment Amount) -- so the year-to-year SHAPE this
test guards (which is the tuition credit's own effect) is unchanged; only the
level moved. Issue #350 moved every year again, by -829.4286: those same credits
lower the federal abatement by 16.5% of themselves. Issue #348 did the same to
the federal tuition credit: 14% x 16.5% = 2.31% of the tuition less in each year
that declares some, so 277.20, 392.70, 369.60 and 138.60 in years 1 to 4. Round numbers, role-based
names (DP#4/DP#15) -- no real data.

Run: uv run pytest tests/test_epic795_bite2_tuition_credit_characterization.py -q
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from simulation_config import SimulationConfig
from simulation import FamilySimulation
from countries.canada.adapter import CanadaAdapter


def _tuition_household_config(time_step='yearly'):
    """A fabricated couple where BOTH taxed members declare tuition in
    overlapping years (primary 2026-2028, spouse 2027-2029) -- exercises the
    per-member credit wiring for both, with the non-refundable floor mattering
    once the credit exceeds a low bracket. Quebec (so the QC provincial
    tuition credit fires too). Round numbers, role-based names (DP#4/DP#15)."""
    members = [
        {'role': 'primary', 'birth_year': 1980, 'gross_income': 120_000,
         'retirement_age': 95, 'rrsp_balance': 0, 'tfsa_balance': 0,
         'tuition_by_year': {2026: 12_000, 2027: 8_000, 2028: 5_000}},
        {'role': 'spouse', 'birth_year': 1982, 'gross_income': 45_000,
         'retirement_age': 95, 'rrsp_balance': 0, 'tfsa_balance': 0,
         'tuition_by_year': {2027: 9_000, 2028: 11_000, 2029: 6_000}},
    ]
    return {
        'family': {'members': members, 'children': []},
        'accounts': {},
        'assumptions': {'start_year': 2026, 'projection_years': 8,
                        'investment_return': 0.0, 'salary_growth': 0.0,
                        'inflation': 0.0, 'frozen_brackets': True,
                        'time_step': time_step},
        'portfolio': {'accounts': {}},
        'property': {'house_value': 0, 'mortgage_balance': 0,
                     'mortgage_rate': 0.0, 'amortization_years': 25,
                     'margin_available': 0, 'ltv_max': 0.80, 'heloc_readvance': False},
        'savings': {'rate': 0.0},
        'retirement': {'spending_target': 0, 'rrif_conversion_age': 71},
        'tax': {'province': 'qc'},
        # living_costs so the solvency identity + after_tax_income observable fire.
        'household_budget': {'living_costs': 50_000},
    }


def _run_tuition(time_step):
    cfg = SimulationConfig.from_dict(_tuition_household_config(time_step))
    sim = FamilySimulation(cfg, adapter=CanadaAdapter(cfg),
                           use_readvanceable=False, deduct_later=False)
    return sim.run()
TUITION_CHARACTERIZATION_BASELINE = {
    'yearly': [
        (1, 120000.0, 45000.0, 121850.58885, 165000.0, 0.0),
        (2, 120000.0, 45000.0, 122835.08885, 165000.0, 0.0),
        (3, 120000.0, 45000.0, 122638.18885, 165000.0, 0.0),
        (4, 120000.0, 45000.0, 120669.18885, 165000.0, 0.0),
        (5, 120000.0, 45000.0, 119487.78885, 165000.0, 0.0),
        (6, 120000.0, 45000.0, 119487.78885, 165000.0, 0.0),
        (7, 120000.0, 45000.0, 119487.78885, 165000.0, 0.0),
        (8, 120000.0, 45000.0, 119487.78885, 165000.0, 0.0),
    ],
    'monthly': [
        (1, 120000.0, 45000.0, 121850.58885, 165000.0, 0.0),
        (2, 120000.0, 45000.0, 122835.08885, 165000.0, 0.0),
        (3, 120000.0, 45000.0, 122638.18885, 165000.0, 0.0),
        (4, 120000.0, 45000.0, 120669.18885, 165000.0, 0.0),
        (5, 120000.0, 45000.0, 119487.78885, 165000.0, 0.0),
        (6, 120000.0, 45000.0, 119487.78885, 165000.0, 0.0),
        (7, 120000.0, 45000.0, 119487.78885, 165000.0, 0.0),
        (8, 120000.0, 45000.0, 119487.78885, 165000.0, 0.0),
    ],
}


_FIELDS = ('year', 'primary_income', 'spouse_income', 'after_tax_income',
           'total_family_income', 'total_assets')


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
def test_tuition_household_trajectory_matches_the_characterization_baseline(time_step):
    """Both time-step folds reproduce the captured trajectory for a household
    that declares tuition -- the per-member credit's effect on
    after_tax_income, every year.

    The baseline was captured on origin/main and re-captured after #530 moved
    the LEVEL of every year's tax (see the module docstring); what this pins is
    the tuition credit's year-to-year SHAPE, which #530 leaves untouched."""
    results = _run_tuition(time_step)
    baseline = TUITION_CHARACTERIZATION_BASELINE[time_step]
    assert len(results) == len(baseline), (
        f"{time_step}: projected {len(results)} years, baseline has "
        f"{len(baseline)} -- the household's projection_years changed")
    for res, base in zip(results, baseline):
        actual = (res.year, res.primary_income, res.spouse_income,
                  res.after_tax_income, res.total_family_income, res.total_assets)
        for i, (got, exp) in enumerate(zip(actual, base)):
            if isinstance(exp, float):
                assert got == pytest.approx(exp), (
                    f"{time_step} year {res.year} {_FIELDS[i]}: got {got!r}, "
                    f"expected {exp!r} (the characterization baseline moved: "
                    f"the tuition-credit extraction, or the level of tax it "
                    f"is subtracted from, changed a number)")
            else:
                assert got == exp, (
                    f"{time_step} year {res.year} {_FIELDS[i]}: got {got!r}, "
                    f"expected {exp!r}")


def test_characterization_household_actually_claims_tuition():
    """Guard on the test's own premise: the household's after_tax_income must
    DIFFER from a no-tuition baseline (else the trajectory pin is vacuous --
    the credit never fired). The credit reduces tax, so after_tax_income with
    tuition declared must be HIGHER than without it in the years tuition is
    declared."""
    with_tuition = _run_tuition('yearly')
    # Build the no-tuition control by stripping tuition_by_year.
    cfg_dict = _tuition_household_config('yearly')
    for m in cfg_dict['family']['members']:
        m.pop('tuition_by_year', None)
    cfg = SimulationConfig.from_dict(cfg_dict)
    sim = FamilySimulation(cfg, adapter=CanadaAdapter(cfg),
                           use_readvanceable=False, deduct_later=False)
    without_tuition = sim.run()
    # Year 1 (2026): primary declares 12000 tuition -> credit reduces primary
    # tax -> after_tax_income rises vs the no-tuition control.
    assert with_tuition[0].after_tax_income > without_tuition[0].after_tax_income, (
        "declared tuition did not raise after_tax_income vs the no-tuition "
        "control -- the credit is not wired, so the characterization pin is "
        "vacuous")
    # Years with no tuition declared (year 5+, i.e. 2030+) must match the
    # control exactly (the credit is 0 there in both).
    assert with_tuition[4].after_tax_income == pytest.approx(without_tuition[4].after_tax_income)
