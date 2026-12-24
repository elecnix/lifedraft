"""Issue #530: the projection charges the engine's own income tax.

The annual loop priced each adult with ``tax_calculator.tax_on_income``, which
applies the combined brackets and nothing else -- no basic personal amount, no
Quebec abatement, no non-refundable credits. Measured on this repository
(Quebec 2026) that over-taxed every taxed adult, every year, by roughly the
personal amount: $2,303 at $60k and at $100k, $2,249 at $200k.

These tests pin the four things the fix has to be true about:

1. the loop's tax IS ``compute_total_tax``'s (not a second, cruder formula);
2. the engine's ``YearResult.after_tax_income`` reflects it, not just a helper;
3. the gap against the old bracket-only behaviour is the NON-REFUNDABLE
   CREDITS -- the personal amount plus the Canada Employment Amount -- so a
   future regression that drops them again is visible as a number;
4. the blocks the fold already prices elsewhere (the AMT surcharge,
   ``rules_amt``; the Quebec refundable-credit/payroll block, #745 and
   ``_self_employed_contribution_stack``) are NOT double-charged here.

Every fixture is the fabricated, round-numbered golden household (DP#4/DP#15).
"""
import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from countries.canada.tax_calc import (  # noqa: E402
    compute_total_tax,
    federal_tax_before_abatement,
    quebec_abatement_amount,
    quebec_tax,
)
from simulation import (  # noqa: E402
    _income_tax_by_adult,
    _projected_income_tax,
)
from tax_calculator import tax_on_income  # noqa: E402
from tax_data import default_tax_provider  # noqa: E402

from test_golden_trajectory_581 import (  # noqa: E402
    golden_household_config,
    _run,
)

PROVIDER = default_tax_provider()
PROVINCE = 'quebec'
YEAR = 2026

# The golden household's own two incomes, and the frozen-bracket year its
# assumptions declare (``frozen_brackets: True`` -> every projected year is
# priced in the 2026 tax system).
PRIMARY_INCOME = 120_000
SPOUSE_INCOME = 80_000
GOLDEN_TERMINAL = 11_621_510.459504452


def _combined(income: float) -> list:
    return PROVIDER.get_combined_brackets(YEAR, PROVINCE)


def _total_tax(income: float, employment: float = 0.0,
               self_employment: float = 0.0) -> dict:
    return compute_total_tax(
        income, employment_income=employment,
        self_employment_income=self_employment,
        year=YEAR, province=PROVINCE, provider=PROVIDER,
    )


def _worker_deduction_saving(income: float) -> float:
    """Quebec tax the deduction for workers removes (issue #341)."""
    base = _total_tax(income, employment=income)['breakdown']['qc_taxable_income']
    return (quebec_tax(income, YEAR, PROVIDER)
            - quebec_tax(base, YEAR, PROVIDER))


def _loop_tax(income: float, employment: float = 0.0,
              self_employment: float = 0.0) -> float:
    """The tax the projection's per-adult loop charges one adult."""
    return _projected_income_tax(
        income, employment, self_employment,
        tax_year=YEAR, province=PROVINCE, provider=PROVIDER)


class _StubConfig:
    province = PROVINCE

    def __init__(self, roles):
        self._roles = roles

    def adults(self):
        return [{'role': r} for r in self._roles]


# ---------------------------------------------------------------------------
# 1. The loop charges compute_total_tax's regular income tax.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('income', [60_000, 100_000, 120_000, 200_000])
def test_loop_tax_is_the_tax_calculator_tax(income):
    """The loop's figure is compute_total_tax's, on the SAME base.

    The component is asserted by name: the regular income tax after the
    abatement and the non-refundable credits, federal + provincial. The AMT
    surcharge and the Quebec refundable/payroll block are deliberately NOT part
    of it (see the double-charge test below).
    """
    result = _total_tax(income, employment=income)

    assert _loop_tax(income, employment=income) == (
        result['breakdown']['combined_before_quebec_credits'])
    # The credits really are being computed on this income, not skipped.
    assert result['non_refundable_credits']['basic_personal_amount'] > 0
    assert result['non_refundable_credits']['canada_employment'] > 0


def test_both_adults_are_taxed_individually_with_the_real_tax():
    """Canada has no joint filing: each adult's tax is their OWN income's."""
    incomes = {'primary': PRIMARY_INCOME, 'spouse': SPOUSE_INCOME}
    result = _income_tax_by_adult(
        _StubConfig(list(incomes)), incomes,
        {role: (0.0, 0.0) for role in incomes},
        _combined(PRIMARY_INCOME),
        employment_by_role=dict(incomes),
        self_employment_by_role={role: 0.0 for role in incomes},
        tax_year=YEAR, provider=PROVIDER)

    for role, income in incomes.items():
        assert result[role]['tax_before'] == _loop_tax(income, employment=income)
        # Strictly cheaper than taxing the pooled income as one return.
    pooled = _loop_tax(sum(incomes.values()),
                       employment=sum(incomes.values()))
    assert sum(result[role]['tax_before'] for role in incomes) < pooled


# ---------------------------------------------------------------------------
# 2. The engine's YEAR RESULT carries it -- not just the helper.
# ---------------------------------------------------------------------------

def test_engine_year_result_charges_the_full_income_tax():
    """Drive the fold and read ``YearResult.after_tax_income``.

    A helper test proves the helper; this proves the number the engine reports
    (and every solvency decision built on it) is the corrected one. The
    golden household declares no living-cost budget, so its cash-flow identity
    -- the only consumer of ``after_tax_income`` in the trajectory -- never
    engages; adding the budget is what makes the figure observable on the year
    result (and is the input a "can I retire at 55" question actually carries).
    """
    cfg = golden_household_config()
    cfg['household_budget'] = {'living_costs': 60_000}
    results = _run(cfg)

    # Year 0 is start_year with no salary growth: exactly the declared incomes.
    expected = (
        PRIMARY_INCOME + SPOUSE_INCOME
        - _loop_tax(PRIMARY_INCOME, employment=PRIMARY_INCOME)
        - _loop_tax(SPOUSE_INCOME, employment=SPOUSE_INCOME)
    )
    assert results[0].year == 1
    assert results[0].after_tax_income == expected
    # And the figure is the POST-tax one, not gross income mislabelled.
    assert results[0].after_tax_income < PRIMARY_INCOME + SPOUSE_INCOME


# ---------------------------------------------------------------------------
# 3. The gap against the OLD behaviour is the non-refundable credits.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('income', [60_000, 100_000, 200_000])
def test_gap_against_the_old_bracket_only_tax_is_exactly_the_credits(income):
    """Old (brackets) minus new (brackets - credits) == the credits, to the cent.

    Both sides are computed from the SAME provider, so this is an identity:
    ``combined_before_quebec_credits`` is literally
    ``federal_before_abatement - abatement - credits + provincial``.
    """
    result = _total_tax(income, employment=income)
    # Issue #341: Quebec's brackets apply to income net of the deduction for
    # workers, so both sides use that base.
    brackets_only = (
        federal_tax_before_abatement(income, YEAR, PROVINCE, PROVIDER)
        - quebec_abatement_amount(income, YEAR, PROVINCE, PROVIDER)
        + quebec_tax(result['breakdown']['qc_taxable_income'], YEAR, PROVIDER))
    credits = result['non_refundable_credits']['total']

    assert brackets_only - _loop_tax(income, employment=income) == pytest.approx(
        credits, abs=0.005)
    # The personal amount is the bulk of it -- the issue's "roughly the
    # personal amount's worth of tax", stated as a share rather than a vibe.
    assert result['non_refundable_credits']['basic_personal_amount'] > (
        0.9 * credits)


@pytest.mark.parametrize('income', [60_000, 100_000, 200_000])
def test_gap_against_the_combined_bracket_table_is_about_the_personal_amount(income):
    """Against the table the loop actually used: the credits, within rounding.

    ``tax_calculator.tax_on_income`` walks the MERGED combined bracket table,
    a rounded view of the same federal + provincial brackets; it differs from
    the exact sum by a few cents to a few dollars (it is a construction of the
    table, not of this change). The gap is therefore the credits up to that
    rounding -- never a silent extra.
    """
    old = tax_on_income(income, _combined(income))
    new = _loop_tax(income, employment=income)
    credits = _total_tax(income, employment=income)['non_refundable_credits']['total']

    assert old - new == pytest.approx(
        credits + _worker_deduction_saving(income), abs=5.0)
    # The personal amount alone, in 2026 Quebec dollars: > $2,000 per adult.
    assert new < old - 2_000


def test_engine_gap_is_the_credits_not_a_guess():
    """The same gap, measured on the ENGINE's reported after-tax income.

    This is the regression guard: if the loop ever goes back to the brackets
    alone, the engine's after-tax income loses the credit total and this fails
    by ~$4,600 for a two-earner household.
    """
    cfg = golden_household_config()
    cfg['household_budget'] = {'living_costs': 60_000}
    results = _run(cfg)

    brackets_only_after_tax = (
        PRIMARY_INCOME + SPOUSE_INCOME
        - tax_on_income(PRIMARY_INCOME, _combined(PRIMARY_INCOME))
        - tax_on_income(SPOUSE_INCOME, _combined(SPOUSE_INCOME)))
    credits = (_total_tax(PRIMARY_INCOME, employment=PRIMARY_INCOME)
               ['non_refundable_credits']['total']
               + _total_tax(SPOUSE_INCOME, employment=SPOUSE_INCOME)
               ['non_refundable_credits']['total'])

    assert results[0].after_tax_income > brackets_only_after_tax
    saving = (_worker_deduction_saving(PRIMARY_INCOME)
              + _worker_deduction_saving(SPOUSE_INCOME))
    assert (results[0].after_tax_income - brackets_only_after_tax
            == pytest.approx(credits + saving, abs=10.0))


# ---------------------------------------------------------------------------
# 4. Nothing is charged twice.
# ---------------------------------------------------------------------------

def test_amt_and_quebec_payroll_are_not_taken_from_the_tax_calculator():
    """The loop takes the REGULAR income tax only.

    ``rules_amt.apply_amt`` assesses the year's minimum tax at year end over
    every realized gain (a base this seam never sees), and the Quebec payroll
    premium is charged by ``_self_employed_contribution_stack`` (#978) as its
    own pre-savings outflow. Taking ``total_tax`` here would charge both twice,
    so the loop takes ``combined_before_quebec_credits``.
    """
    income = 60_000
    result = _total_tax(income, employment=income, self_employment=income)
    taken = _loop_tax(income, employment=income, self_employment=income)

    assert taken == result['breakdown']['combined_before_quebec_credits']
    # What the loop deliberately leaves to the other two mechanisms:
    left_out = result['total_tax'] - result['breakdown']['combined_before_quebec_credits']
    assert left_out == (
        result['amt_surcharge']
        + result['quebec_refundable_credits']['qpip_premium']
        + result['quebec_refundable_credits']['fss_contribution']
        - result['quebec_refundable_credits']['solidarity_credit'])
    # At $60k of self-employment income the payroll premium is non-zero, so the
    # two figures genuinely differ -- this is not a vacuous assertion.
    assert left_out > 0


def test_a_self_employed_adult_is_not_charged_qpip_twice():
    """The #978 stack stays the ONE charge for the self-employed premium."""
    income = 90_000
    taken = _loop_tax(income, employment=0.0, self_employment=income)
    result = _total_tax(income, employment=0.0, self_employment=income)

    # The projection's tax is the income tax component, with no premium inside.
    assert taken == result['breakdown']['combined_before_quebec_credits']
    assert result['quebec_refundable_credits']['qpip_premium'] > 0
    assert taken < result['total_tax']


# ---------------------------------------------------------------------------
# 5. The trajectory: unmoved for the golden household, moved where it bites.
# ---------------------------------------------------------------------------

def test_golden_household_is_unmoved_by_construction():
    """The golden household's terminal assets do NOT move, and that is measured.

    #530 anticipated a deliberate break here. It is not one: the prologue's tax
    reaches the trajectory ONLY through the cash-flow identity
    (``rules_solvency``), and the golden household declares no living-cost
    budget, so the identity never engages. Its savings are a declared fraction
    of GROSS income (``annual_savings = total_income * savings_rate``), which
    the tax never touches -- so the corrected tax changes no allocation.
    """
    results = _run(golden_household_config())

    assert results[-1].total_assets == GOLDEN_TERMINAL
    assert [r.after_tax_income for r in results[:5]] == [0.0] * 5


def test_the_fix_reaches_the_trajectory_where_the_identity_engages():
    """Same household, same declared budget -> the corrected tax compounds.

    Measured before/after this change on ``household_budget.living_costs =
    60,000``: 8,867,438.642692935 (brackets alone) -> 8,894,729.295253903
    (the engine's tax). The extra after-tax income funds the budget instead of
    being waterfall-funded out of the assets, so the terminal figure rises by
    $27,290.65 over 46 years. Issue #306 later moved the absolute figure to
    10,015,463.607122667 by booking the RRSP refund as TFSA and non-registered cash;
    issue #576 moves it to 10,716,126.736362115 by keeping study-year RESP
    withdrawals in the projection; issue #341 to 10,719,410.9534867 by deducting
    the Quebec deduction for workers. The mechanism under test (the corrected tax
    reaching the trajectory) is unchanged.
    """
    cfg = golden_household_config()
    cfg['household_budget'] = {'living_costs': 60_000}
    results = _run(cfg)

    assert results[-1].total_assets == 10_719_410.9534867
