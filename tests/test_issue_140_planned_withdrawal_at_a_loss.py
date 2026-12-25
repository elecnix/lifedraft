"""Issue #140: a planned withdrawal from investments worth less than they cost makes a loss.

It is recorded like the loss of any other sale. Every amount is invented."""
import pytest

from test_issue_140_pool_falls_only_with_tax import MODES, run
from trajectory_invariants import run_invariant


def retired(mode, investments, **more):
    """Two adults of 71 who receive nothing and spend 60,000 a year from their investments."""
    return run(mode, investments=investments, born=1955, spending_target=60_000, **more)


@MODES
def test_the_loss_is_held_a_year_then_joins_the_pool(mode):
    """Investments of 300,000 that cost 600,000: each 60,000 sold loses 60,000."""
    rows = retired(mode, (300_000, 600_000), years=3)
    assert [r.realized_capital_loss for r in rows] == pytest.approx([60_000] * 3, abs=0.01)
    assert [r.capital_loss_carryforward for r in rows] == pytest.approx([0, 30_000, 60_000], abs=0.01)
    assert [r.non_reg_acb for r in rows] == pytest.approx([480_000, 360_000, 240_000], abs=0.01)
    assert run_invariant('capital_losses_accounted', rows) == []


@MODES
def test_investments_that_a_withdrawal_empties_keep_no_cost(mode):
    """Investments of 100,000 that cost 1,100,000, all sold within two years."""
    rows = retired(mode, (100_000, 1_100_000), years=3)
    assert [r.non_reg_balance for r in rows] == pytest.approx([40_000, 0, 0], abs=0.01)
    assert [r.non_reg_acb for r in rows] == pytest.approx([440_000, 0, 0], abs=0.01)
    assert sum(r.realized_capital_loss for r in rows) == pytest.approx(1_000_000, abs=0.01)
    assert rows[-1].capital_loss_carryforward == pytest.approx(500_000, abs=0.01)


@MODES
def test_the_loss_does_not_change_the_years_reported_gains_or_minimum_tax(mode):
    """The loss is held. The minimum tax can't count it yet."""
    year = retired(mode, (300_000, 600_000))[0]
    assert year.realized_capital_gains == 0
    assert year.amt_surcharge == year.qc_imr_surcharge == 0
