"""Issue #610, first part: loan interest lowers the income that the minimum tax compares.

Each case calls the ``amt`` rule for an adult with 150,000 of pay and a gain of 600,000,
in Quebec in 2026. The expected figures are worked out from the brackets, not from the rule.
"""

import pytest

import simulation_rules  # noqa: F401 -- fills RULES
from rule_registry import RULES, YearWorkingState
from test_issue_710_wire_amt import _amt_ctx

GAIN = 600_000.0


def _assess(interest=0.0, *, pay=150_000.0, gain=GAIN, loss=0.0):
    """No investment income besides the gain, so all of the interest waits in Quebec until
    ``quebec_gains_limit`` releases it, as ``sm_interest`` leaves it (issue #834)."""
    ws = YearWorkingState(year=0)
    ws.drawdown_realized_capital_gain = gain
    ws.drawdown_taxable_primary = gain / 2
    ws.sm_interest_deduction = interest
    ws.new_qc_carry_forward = interest
    ws.qc_minimum_tax_income_by_owner = {'primary': 0.0}
    ws.federal_non_capital_loss_deducted = loss
    ws.new_nonreg_bal = ws.new_nonreg_acb = 1_000_000.0
    ctx = _amt_ctx(primary_income_pre=pay, primary_retired=False)
    for name in ('quebec_gains_limit', 'quebec_minimum_tax_expenses', 'amt'):
        RULES[name](ws, ctx)
    return ws


def test_the_interest_is_taken_off_the_income():
    assert _assess(20_000.0).amt_taxable_income == 430_000.0


def test_quebec_loses_the_deduction_at_25_75_and_gets_half_of_it_back_at_19():
    more = _assess(20_000.0).qc_imr_surcharge - _assess().qc_imr_surcharge
    assert more == pytest.approx(20_000 * 0.2575 - 10_000 * 0.19)


def test_quebec_counts_only_the_interest_it_allows():
    """Quebec's regular tax limits the interest to the investment income: 500,000 of
    1,200,000, the taxable half of a gain of 1,000,000. It's then on 150,000. The minimum
    tax counts the whole gain and half of the interest: 1,150,000 - 600,000."""
    regular = (54_345 * 0.14 + 54_335 * 0.19 + 23_565 * 0.24
               + (150_000 - 132_245) * 0.2575 - 18_952 * 0.14)
    minimum = 0.19 * (550_000 - 183_680) - 18_952 * 0.14 / 2
    assert _assess(1_200_000.0, gain=1_000_000.0).qc_imr_surcharge == pytest.approx(
        minimum - regular)


def test_the_federal_side_loses_the_deduction_too():
    """At 300,000 of income the top rate, 33%, applies to all of the 20,000. The federal
    minimum tax is 20.5% and Quebec residents pay 83.5% of the difference."""
    low, high = _assess(pay=0.0), _assess(20_000.0, pay=0.0)
    assert low.amt_surcharge > 0
    assert high.amt_surcharge - low.amt_surcharge == pytest.approx(
        0.835 * (20_000 * 0.33 - 10_000 * 0.205))


def test_interest_above_the_income_isnt_added_back():
    """On the federal side only what lowered the income comes back, so more interest than
    income changes nothing further. Quebec's minimum tax still deducts half of all of it, up
    to the gain: 75,000 of 150,000, then 200,000 of 400,000."""
    enough, more = (_assess(i, pay=0.0, gain=300_000.0) for i in (150_000.0, 400_000.0))
    assert enough.amt_taxable_income == more.amt_taxable_income == 0.0
    assert enough.amt_surcharge == more.amt_surcharge
    assert enough.qc_imr_surcharge == pytest.approx(
        0.19 * (300_000 - 75_000 - 183_680) - 18_952 * 0.14 / 2)
    assert more.qc_imr_surcharge == 0.0


def test_the_interest_comes_before_the_loss_of_another_year():
    """Together they can't take off more than the income."""
    ws = _assess(100_000.0, pay=0.0, gain=300_000.0, loss=80_000.0)
    assert ws.amt_taxable_income == 0.0
