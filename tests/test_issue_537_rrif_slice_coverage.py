"""Issue #537: what a partially covered forced-RRIF slice costs the household.

``drawdown_shortfall_surfaced`` compares the recorded field against
``(target - delivered) + rrif_slice_unfunded``. That expectation is gross of
whatever the remaining drawable balance can still pay: when a balance is left,
liquidating it funds part of the slice, that part reaches spending, and the
household went without only the difference. The engine prices the liquidation
through the solvency waterfall's own sources and carries the after-tax proceeds
as ``rrif_slice_covered``, and the invariant subtracts it.

These tests pin both sides of that threshold, because a one-sided test here
would be satisfied by deleting the subtraction and sizing the field to whatever
the invariant then expects:

* the net field passes;
* the same year with the GROSS gap recorded fails, since that over-states unmet
  spending by the tax on the liquidation;
* the same year with the covered part dropped fails, which is precisely what the
  guard would do if it stopped subtracting.
"""


from trajectory_invariants import run_invariant
from year_result import YearResult

from test_issue_491_499_solvency_flags import _PARTIAL_SPEND, _truncated_at_first_ruin


def _year(**overrides):
    """A year with a 5,000 drawdown gap and a 9,000 netted-RRIF slice."""
    row = dict(year=1, drawdown_net_target=50_000.0, drawdown_net_delivered=45_000.0,
               rrif_slice_netted=9_000.0, rrif_slice_unfunded=9_000.0,
               rrif_slice_covered=0.0, drawdown_shortfall=0.0)
    row.update(overrides)
    return YearResult(**row)


def test_a_real_partially_covered_terminal_year_passes_the_invariant():
    """The end-to-end wiring: the year carries the covered part, and the
    invariant, subtracting it, finds the recorded shortfall correctly sized."""
    truncated = _truncated_at_first_ruin(_PARTIAL_SPEND, with_cash=True)
    terminal = truncated[-1]

    assert terminal.rrif_slice_unfunded > 1.0
    assert terminal.rrif_slice_covered > 0.0, (
        "the remaining balance paid part of the slice; the year must say so")
    assert terminal.rrif_slice_covered < terminal.rrif_slice_unfunded, (
        "the fixture must be PARTIALLY covered, not exhausted")
    assert run_invariant('drawdown_shortfall_surfaced', truncated, {}) == []


def test_the_invariant_accepts_a_shortfall_that_names_what_no_liquidation_closes():
    # 5,000 of the target and 9,000 of the slice went unfunded, but liquidating
    # the remaining balance delivered 4,000 of the slice, so the household went
    # without 10,000. That is the number the engine records.
    row = _year(rrif_slice_covered=4_000.0, drawdown_shortfall=10_000.0)
    assert run_invariant('drawdown_shortfall_surfaced', [row], {}) == []


def test_the_invariant_rejects_the_gross_gap_once_the_balance_covers_part_of_it():
    # The #537 defect in the other direction: recording the whole slice as unmet
    # although 4,000 of it reached spending. The finding must name the net gap.
    row = _year(rrif_slice_covered=4_000.0, drawdown_shortfall=14_000.0)
    violations = run_invariant('drawdown_shortfall_surfaced', [row], {})
    assert len(violations) == 1, violations
    assert '14000.00' in violations[0].message and '10000.00' in violations[0].message, (
        violations[0].message)


def test_the_same_year_fails_if_the_invariant_stops_subtracting_the_covered_part():
    # The covered part dropped is the pre-#537 view of this year: the guard then
    # expects the gross 14,000 and calls the correctly-sized 10,000 wrong. This
    # is the regression a future "simplification" of the invariant would cause.
    row = _year(rrif_slice_covered=0.0, drawdown_shortfall=10_000.0)
    violations = run_invariant('drawdown_shortfall_surfaced', [row], {})
    assert len(violations) == 1, violations
    assert '14000.00' in violations[0].message, violations[0].message


def test_a_year_with_no_covered_part_keeps_the_491_arithmetic():
    # Covered 0.0 (nothing left to liquidate) is the exhausted year #491
    # describes, and the gross gap is then exactly right.
    row = _year(rrif_slice_covered=0.0, drawdown_shortfall=14_000.0)
    assert run_invariant('drawdown_shortfall_surfaced', [row], {}) == []
