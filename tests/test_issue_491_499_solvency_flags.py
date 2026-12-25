"""Issues #491 and #499: the drawdown flag and the ruin flag, side by side.

#491: a projection ruined in its FINAL year reported ``exhausted: false`` and
``total_unmet: 0`` while its solvency summary said ``ruined: true`` with a
non-zero ``uncovered_shortfall``. Read from the code, the cause is not the
horizon boundary: both folds treat every year alike, the last one included. It
is the forced-RRIF netting of #1001. ``apply_retirement_income`` subtracts the
forced minimum's after-tax proceeds from ``drawdown_net_target``; the
discretionary draw then empties or draws the RRSP, ``apply_rrif_minimum``
credited that draw against the minimum and forced nothing, and the netted slice
never reached spending. The drawdown compared delivered against the netted
target and recorded no gap; the solvency identity saw the missing slice. In the
year the money ran out, that read as "ruined but not exhausted", and a horizon
ending on that year published a sustainable-looking row.

#499: a sweep row carried the drawdown verdict (``exhausted``) and not the
solvency verdict (``ruined``), so an axis could not be bracketed by ruin.

Everything here drives the real fold or the sweep's own lookup. Fabricated
round numbers, role-based names (DP#4/DP#15).
"""
from __future__ import annotations

import copy
import os
import sys
from unittest import mock

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import sweep
from decumulation import summarize_drawdown_shortfall
from liquidation_waterfall import solvency_of, summarize_solvency
from trajectory_invariants import run_invariant
from simulation_config import SimulationConfig
from simulation_state import SimState
from year_result import YearResult

from test_golden_trajectory_581 import (
    PRIMARY_BIRTH, START_YEAR, golden_household_config, _run as _run_golden_impl,
)
from test_issue_1001_drawdown_nets_rrif import (
    _household_with_large_rrif, _run as _run_1001,
)
from test_issue_386_sweep_row_honesty import (
    _SPEND, _couple_doc, _tightened_doc,
)


# Issue #576: these fixtures isolate the RRIF/solvency boundary; keep the
# study-year RESP withdrawal's reinvestment out of that boundary.
def _run_golden(cfg):
    with mock.patch('rules_registered_plans._reinvest_study_withdrawals'):
        return _run_golden_impl(cfg)


# ── #491: the terminal-year divergence, on a synthetic household ────────────

def _overspending_household(spend: int, horizon_age: int | None = None,
                            with_cash: bool = False) -> dict:
    """The golden couple with a declared working budget (so the solvency
    identity runs) and a retirement spending target high enough to run the
    money out in the RRIF years. Spends are fabricated round numbers.

    ``with_cash`` gives the couple a non-registered pot part of which is held
    in cash (#498). The cash share sits inside the same pot the drawdown draws
    and the "accounts exhausted" test counts, so it must not change the #491
    agreement: the pot, cash included, has to be empty before an unfunded RRIF
    slice is a drawdown shortfall."""
    cfg = golden_household_config()
    cfg['retirement']['spending_target'] = spend
    cfg['household_budget'] = {'living_costs': 60_000}
    if with_cash:
        cfg['portfolio']['accounts']['non_reg'].update(balance=100_000,
                                                       cost_basis=100_000)
        cfg['accounts']['non_reg_cash'] = {'balance': 40_000, 'rate': 0.03,
                                           'all_cash': False}
    if horizon_age is not None:
        cfg['assumptions']['horizon_age'] = horizon_age
    return cfg


# 240,000 is the spend at which the engine before #491 ruined a year whose
# drawdown met its netted target: ``ruined`` in that year, ``exhausted`` only
# from the next one. The neighbours are kept so the property is not a
# property of one point.
#
# Issue #530 (the projection now charges the engine's own income tax) moved the
# boundary by ~$2,400 a year of tax, and the 240,000 cash-share variant landed
# EXACTLY on a different, PARTIAL-coverage edge: its terminal year retains
# $3,001.16 of the spouse's RRSP, which cannot cover the $5,435.05 netted RRIF
# slice it owes, so the gap goes to the solvency waterfall -- which prices the
# liquidation's tax, drains that $3,001.16 and still reports $3,204.89
# uncovered -- while the drawdown summary reported no gap (its
# ``_settle_rrif_spending_slice`` gate was ``remaining balance <= 1``).
# 235,000 keeps three neighbouring points on the exhausted edge this test is
# about: it passed at 220,000-260,000 for both variants, and 240,000 is the
# only point in that band that lands on the partial edge.
_SPENDS = (230_000, 235_000, 250_000)

# Issue #537: the partial-coverage point itself, kept as its own declared
# fixture rather than folded back into _SPENDS -- it tests the other boundary
# (a balance that remains but cannot cover the slice), and mixing the two would
# make one parametrisation assert two different mechanisms.
#
# Issue #306 (the RRSP refund is household cash) leaves this household more to
# retire on, so the edge moved from 240,000 to 249,000 for the cash-share
# variant. The terminal year there leaves $5,914.71 of its RRIF slice unfunded,
# and liquidating what remains covers $5,127.82 of it.
#
# Issue #811 (the CRA's own RRIF minimums) moved the edge again. It was found by
# running ``_truncated_at_first_ruin(spend, with_cash=True)`` for every spend from
# 205,000 to 300,000 in steps of 250 and keeping those whose terminal year has
# 0 < rrif_slice_covered < rrif_slice_unfunded. Four do: 225,750, 257,750, 271,750
# and 288,000. The closest to the old value is used: its terminal year leaves
# $5,853.12 of the slice unfunded, and liquidating what remains covers $3,126.58.
_PARTIAL_SPEND = 257_750


def _truncated_at_first_ruin(spend: int, with_cash: bool):
    """Run the full horizon, then re-run with the HORIZON ending on the first
    ruined year, so the ruin lands in the terminal year exactly as in the
    report. Returns that truncated trajectory."""
    full = _run_golden(_overspending_household(spend, with_cash=with_cash))
    first_ruin = next((r.year for r in full if r.ruined), None)
    assert first_ruin is not None, (
        f"spend {spend} no longer ruins the household; re-examine the fixture")
    # Relative year N (1-indexed) is calendar START_YEAR + N - 1.
    terminal_age = START_YEAR + first_ruin - 1 - PRIMARY_BIRTH
    truncated = _run_golden(_overspending_household(
        spend, horizon_age=terminal_age, with_cash=with_cash))
    assert truncated[-1].year == first_ruin
    assert truncated[-1].ruined, "the ruin must land in the terminal year"
    return truncated


@pytest.mark.parametrize('with_cash', (False, True), ids=('invested', 'cash_share'))
@pytest.mark.parametrize('spend', _SPENDS)
def test_a_projection_ruined_in_its_final_year_reports_the_drawdown_shortfall(
        spend, with_cash):
    """Run once to find the first ruined year, then re-run with the HORIZON
    ending on that year, so the ruin lands in the terminal year exactly as in
    the report. Both summaries must then agree that the money ran out, and on
    how much spending went unmet (nothing but spending is owed in these
    retirement years: the mortgage is long paid off)."""
    cfg = _overspending_household(spend, with_cash=with_cash)
    if with_cash:
        # The variant must engage #498, not run the invested case a second
        # time under another name: the engine reads a cash share from it, and
        # the cash, compounding at its own rate, moves the projection.
        assert SimState.initial(SimulationConfig.from_dict(
            copy.deepcopy(cfg))).non_reg_cash_share > 0.0
        invested = _run_golden(_overspending_household(spend))
        assert [r.total_assets for r in _run_golden(copy.deepcopy(cfg))] != \
            [r.total_assets for r in invested]
    full = _run_golden(cfg)
    first_ruin = next((r.year for r in full if r.ruined), None)
    assert first_ruin is not None, (
        f"spend {spend} no longer ruins the household; re-examine the fixture")

    # Relative year N (1-indexed) is calendar START_YEAR + N - 1.
    terminal_age = START_YEAR + first_ruin - 1 - PRIMARY_BIRTH
    truncated = _run_golden(_overspending_household(
        spend, horizon_age=terminal_age, with_cash=with_cash))
    assert truncated[-1].year == first_ruin
    assert truncated[-1].ruined, "the ruin must land in the terminal year"

    solvency = summarize_solvency(truncated)
    drawdown = summarize_drawdown_shortfall(truncated)
    assert solvency['ruined'] is True
    assert solvency['first_ruin_year'] == first_ruin
    assert drawdown['exhausted'] is True, (
        f"ruined in the terminal year {first_ruin} with "
        f"uncovered_shortfall={solvency['uncovered_shortfall']:.2f}, but the "
        f"drawdown summary reports exhausted=False (#491)")
    assert drawdown['first_shortfall_year'] == first_ruin
    assert drawdown['total_unmet'] > 0.0
    assert drawdown['total_unmet'] == pytest.approx(
        solvency['uncovered_shortfall'], abs=1.0)


def test_the_terminal_verdict_charges_the_slice_the_remaining_balance_cannot_cover():
    """Issue #537: the partial-coverage boundary of #491.

    In this terminal year a drawable balance REMAINS, so the exhausted gate in
    ``_settle_rrif_spending_slice`` does not fire and nothing was booked -- the
    drawdown summary said ``exhausted: false, total_unmet: 0.0`` while the
    solvency waterfall drained that balance, priced the tax of liquidating it,
    and reported an uncovered shortfall. The two summaries disagreed about the
    same year.

    The verdict must count the part of the netted slice the remaining balance
    cannot cover AFTER the tax of liquidating it: not the whole slice (that
    would over-state unmet spending by the liquidation's tax, and the #491
    agreement would fail in the other direction), and not zero (the gap the
    household actually bore).
    """
    truncated = _truncated_at_first_ruin(_PARTIAL_SPEND, with_cash=True)
    terminal = truncated[-1]

    # The fixture must be on the boundary this issue is about: the year owes a
    # netted RRIF slice it did not deliver, and something was left to draw.
    assert terminal.rrif_slice_unfunded > 1.0, (
        "the fixture no longer leaves an unfunded RRIF slice; re-examine it")

    solvency = summarize_solvency(truncated)
    drawdown = summarize_drawdown_shortfall(truncated)
    assert solvency['ruined'] is True

    assert drawdown['exhausted'] is True, (
        f"ruined in the terminal year {terminal.year} with "
        f"uncovered_shortfall={solvency['uncovered_shortfall']:.2f}, but the "
        f"drawdown summary reports exhausted=False (#537)")
    assert drawdown['first_shortfall_year'] == terminal.year
    assert drawdown['total_unmet'] == pytest.approx(
        solvency['uncovered_shortfall'], abs=1.0)

    # PARTIAL coverage, not exhaustion: the remaining balance funded part of
    # the slice, so the unmet amount is strictly less than the slice itself.
    # Booking the whole gross slice would fail here.
    assert 0.0 < drawdown['total_unmet'] < terminal.rrif_slice_unfunded

    # ... and the year carries the split, so the invariant can subtract it.
    assert terminal.rrif_slice_covered > 0.0, (
        "the year must record what the remaining balance's liquidation delivered")

    # ... and the years the remaining balance COULD cover stay un-exhausted:
    # a fix that booked a shortfall whenever a slice went unfunded would turn
    # every one of them into a false exhaustion.
    earlier = [r for r in truncated if r.year < terminal.year]
    assert earlier
    assert [r.year for r in earlier if r.drawdown_shortfall != 0.0] == []


@pytest.mark.parametrize('spend', _SPENDS)
def test_every_ruined_year_of_an_overspending_retirement_is_an_exhausted_year(spend):
    """The same agreement, year by year over the full horizon: where only
    retirement spending is owed, a year the waterfall could not cover is a year
    the drawdown ran out, and the per-year gaps are the same number."""
    results = _run_golden(_overspending_household(spend))
    ruined = [r for r in results if r.ruined]
    assert ruined
    for r in ruined:
        assert r.drawdown_shortfall > 0.0, (
            f"year {r.year} ruined with drawdown_shortfall=0")
        assert r.drawdown_shortfall == pytest.approx(
            r.solvency_shortfall - r.solvency_covered, abs=1.0)
    assert run_invariant('drawdown_shortfall_surfaced', results, {}) == []


def _rrsp_first_household() -> dict:
    """The #1001 couple drawing its RRSP FIRST, with a budget declared and a
    spending target the RRIF minimum does not cover. The discretionary draw
    takes RRSP every RRIF year, which is the case where the netted slice used
    to be dropped."""
    cfg = _household_with_large_rrif()
    cfg['retirement']['drawdown_order'] = ['rrsp', 'tfsa', 'non_reg']
    cfg['retirement']['spending_target'] = 150_000
    cfg['household_budget'] = {'living_costs': 60_000}
    return cfg


def test_the_netted_rrif_slice_reaches_spending_when_the_draw_takes_rrsp():
    """The root of #491. With the target netted by the forced slice, the
    discretionary RRSP draw funds the rest of the need, so it must not be
    credited against the minimum. Before the fix the forced minimum shrank by
    the discretionary draw and most of the slice never arrived (the waterfall
    force-sold assets for it every year). Measured on this household: about a
    sixth of the slice arrived before, about four fifths after; the rest is the
    pricing difference of a slice priced before the draw it sits on."""
    results = _run_1001(_rrsp_first_household())
    netted_years = [r for r in results if r.rrif_slice_netted > 1.0]
    assert netted_years, "no year netted a forced-RRIF slice; re-examine the fixture"
    for r in netted_years:
        assert r.total_rrsp > 1.0  # the RRSP never ran dry here
        delivered = r.rrif_slice_netted - r.rrif_slice_unfunded
        assert delivered >= 0.5 * r.rrif_slice_netted, (
            f"year {r.year}: only {delivered:.0f} of a {r.rrif_slice_netted:.0f} "
            f"netted RRIF slice reached spending")
        # Not exhausted, so the residual stays off drawdown_shortfall (#707).
        assert r.drawdown_shortfall == 0.0
    assert run_invariant('drawdown_shortfall_surfaced', results, {}) == []
    assert run_invariant('drawdown_meets_net_target', results, {}) == []


def test_the_shortfall_invariant_counts_the_unfunded_rrif_slice():
    """``drawdown_shortfall_surfaced`` compares the recorded field with
    ``(target - delivered) + rrif_slice_unfunded``: a year that recorded the
    whole gap passes, one that recorded only the drawdown's part fails, and an
    exhausted year with the slice unfunded and nothing recorded fails."""
    base = dict(year=1, drawdown_net_target=50_000.0, drawdown_net_delivered=40_000.0,
                rrif_slice_netted=8_000.0, rrif_slice_unfunded=8_000.0)
    recorded = YearResult(**base, drawdown_shortfall=18_000.0)
    partial = YearResult(**base, drawdown_shortfall=10_000.0)
    silent = YearResult(year=1, drawdown_net_target=50_000.0,
                        drawdown_net_delivered=50_000.0, rrif_slice_netted=8_000.0,
                        rrif_slice_unfunded=8_000.0, drawdown_shortfall=0.0)
    assert run_invariant('drawdown_shortfall_surfaced', [recorded], {}) == []
    assert len(run_invariant('drawdown_shortfall_surfaced', [partial], {})) == 1
    assert len(run_invariant('drawdown_shortfall_surfaced', [silent], {})) == 1


# ── #499: the sweep row carries the ruin flag ───────────────────────────────

def _ranked(strategy, order_id, score, *, exhausted, ruined, first_ruin_year,
            solvency_engaged=True):
    """One ranked result dict the way ``run_optimization`` shapes it, carrying
    BOTH verdicts, set independently so a mix-up between them shows."""
    return {
        "strategy": strategy, "drawdown_order_id": order_id, "draw_fraction": 0.0,
        "label": None, "objective_score": score, "net_benefit": score, "after_tax_estate": score,
        "drawdown_shortfall": {
            "engaged": True, "exhausted": exhausted,
            "first_shortfall_year": 20 if exhausted else None,
            "first_shortfall_gap": 0.0, "shortfall_years": 1 if exhausted else 0,
            "total_unmet": 0.0,
        },
        "exhausted": exhausted,
        "solvency": {**summarize_solvency([]), "engaged": solvency_engaged,
                     "unchecked_reason": None if solvency_engaged else "not checked",
                     "ruined": ruined, "first_ruin_year": first_ruin_year},
        "ruined": ruined,
    }


_DECLARED = 90000  # schema/example.json's declared spend: the anchor run's key

_PER_SPEND = {
    _DECLARED: [_ranked("variant", "rrsp_meltdown", 500.0, exhausted=False,
                        ruined=False, first_ruin_year=None),
                _ranked("anchored", "configured", 400.0, exhausted=False,
                        ruined=False, first_ruin_year=None)],
    # The #491 shape on the plan: ruined in its final year, not exhausted. The
    # winner is the opposite pair, so a row that crossed the families shows.
    120000: [_ranked("variant", "rrsp_meltdown", 900.0, exhausted=True,
                     ruined=False, first_ruin_year=None),
             _ranked("anchored", "configured", 800.0, exhausted=False,
                     ruined=True, first_ruin_year=30)],
    # The solvency identity never ran for the plan: "unchecked", not "no".
    150000: [_ranked("anchored", "configured", 700.0, exhausted=False,
                     ruined=False, first_ruin_year=None, solvency_engaged=False)],
}


def _rows(monkeypatch, values):
    def fake(cfg, *args, **kwargs):
        return _PER_SPEND[cfg["retirement"]["spending_target"]]
    monkeypatch.setattr(sweep, "run_optimization", fake)
    return sweep.run_axis_sweep(_couple_doc(), _SPEND, values)


def test_the_row_reads_ruin_off_the_same_candidate_as_exhaustion(monkeypatch):
    row = _rows(monkeypatch, [120000])[0]

    assert row["plan_strategy"] == "anchored"
    assert row["plan_exhausted"] is False
    assert row["plan_solvency_engaged"] is True
    assert row["plan_ruined"] is True
    assert row["plan_first_ruin_year"] == 30

    assert row["winner_strategy"] == "variant"
    assert row["winner_exhausted"] is True
    assert row["winner_ruined"] is False
    assert row["winner_first_ruin_year"] is None


def test_an_absent_or_unchecked_solvency_verdict_is_not_a_solvent_one(monkeypatch):
    row = _rows(monkeypatch, [150000])[0]
    assert row["plan_solvency_engaged"] is False
    assert row["plan_ruined"] is False

    absent = sweep._candidate_fields("plan", None)
    assert absent["plan_solvency_engaged"] is False
    assert absent["plan_ruined"] is False
    assert absent["plan_first_ruin_year"] is None

    # A row that carries no solvency summary at all reads as unchecked too.
    legacy = {k: v for k, v in _PER_SPEND[150000][0].items() if k != "solvency"}
    assert solvency_of(legacy) is None
    assert sweep._candidate_fields("plan", legacy)["plan_solvency_engaged"] is False


def test_the_table_prints_the_ruin_column(monkeypatch):
    rows = _rows(monkeypatch, [120000, 150000])
    table = sweep.format_sweep_table(_SPEND, rows)
    assert "ruined" in table
    assert "YES (yr 30)" in table
    assert "n/a (unchecked)" in table


def test_the_engine_row_carries_the_ruin_verdict_of_the_candidate_it_names():
    """On the real engine: every row's ``<prefix>_ruined`` and first ruin year
    are those of the ``solvency`` summary on the very result the row names,
    re-derived here by running the optimizer on the swept copy."""
    from optimize import run_optimization
    import input_contract
    import voi

    doc = _tightened_doc()
    spends = [10000, 40000]
    rows = sweep.run_axis_sweep(doc, _SPEND, spends)
    for spend, row in zip(spends, rows):
        swept = voi._with_value(doc, sweep._to_pointer(_SPEND), spend)
        results = run_optimization(input_contract.to_internal_config(swept),
                                   include_year_by_year=False)
        for prefix in ("plan", "winner"):
            if not row[f"{prefix}_present"]:
                continue
            identity = (row[f"{prefix}_strategy"], row[f"{prefix}_drawdown_order_id"],
                        row[f"{prefix}_draw_fraction"])
            result = next(r for r in results if sweep._candidate_identity(r) == identity)
            assert row[f"{prefix}_ruined"] is result["solvency"]["ruined"]
            assert row[f"{prefix}_first_ruin_year"] == result["solvency"]["first_ruin_year"]
            assert row[f"{prefix}_solvency_engaged"] is result["solvency"]["engaged"]
            assert row[f"{prefix}_exhausted"] is result["drawdown_shortfall"]["exhausted"]
