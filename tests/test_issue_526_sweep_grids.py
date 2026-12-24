"""Issue #526: ``sensitivity.grids`` crosses two axes, one row per cell.

``sensitivity.sweeps`` varies ONE path and holds everything else at what the
contract declares. That is the right default, and it is also why a genuinely
two-dimensional question could not be asked from the document: "if I stop
working at age x and spend y a year, what is left?" is two axes, and two
one-axis sweeps answer along each axis and say nothing about the interaction --
which is the whole question, because the frontier moves with the spending
level.

What this file holds the implementation to:

* a declared grid CROSSES its axes (a 2x2 declaration yields the four cells,
  named, in the declared order), and every row names the cell it came from --
  without that, none of the nine rows says which one is where the plan breaks;
* a grid row carries EXACTLY the fact fields a sweep row carries, so the two
  outputs are comparable without relearning the vocabulary;
* a one-value-per-axis grid equals a single-axis sweep at that value: the grid
  is a crossing, not a second way to price a point;
* the cell product is BOUNDED, and going over it fails loudly naming both the
  requested count and the limit (DP#32) -- before any optimizer pass;
* a declaration that would quietly not be the declaration it reads as -- two
  axes on the same leaf, a repeated axis, values that do not pair with axes --
  fails loudly instead (DP#32's whole point).

Tests are relational, not snapshots: the equality and key-set assertions say
what must hold whatever the engine's numbers are. All figures fabricated,
role-based ids (DP#4/DP#15).
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import sweep
import contract_schema
from _example_doc import minimal_example


SPEND = "assumptions.retirement.spending_target"
AGE = "retirement_age.p1"
SAVINGS = "assumptions.savings_rate"
RETURN = "assumptions.return_model.rate"


def _doc_with_grid(*grids: dict) -> dict:
    doc = minimal_example()
    doc["sensitivity"]["grids"] = list(grids)
    return doc


def _canned_optimizer(calls=None):
    """A ranking shaped like ``run_optimization``'s: one named, pass-1,
    configured-order row, so the anchor resolves and no pass is spent."""
    def fake(internal, objective=None, include_year_by_year=False):
        if calls is not None:
            calls.append(internal)
        return [{
            "strategy": "canned",
            "drawdown_order_id": "configured",
            "draw_fraction": 0.0,
            "objective_score": 1.0,
            "after_tax_estate": 1.0,
        }]
    return fake


# ── The declaration is expressible: the schema accepts it ───────────────────

def test_the_schema_accepts_a_declared_grid():
    """The founding property of the issue: a household can DECLARE the table in
    its own document, instead of running someone else's script per cell."""
    doc = _doc_with_grid({"axes": [AGE, SPEND],
                          "values": [[50, 52, 55], [75000, 90000, 105000]]})
    contract_schema.validate_contract(doc)  # no raise


def test_the_schema_refuses_a_one_axis_grid():
    """One axis IS a sweep. Spelling it as a grid would be a second way to ask
    one question (DP#9), so the schema requires at least two."""
    doc = _doc_with_grid({"axes": [SPEND], "values": [[80000, 90000]]})
    with pytest.raises(contract_schema.ContractValidationError):
        contract_schema.validate_contract(doc)


def test_the_schema_refuses_a_grid_without_its_values():
    doc = _doc_with_grid({"axes": [AGE, SPEND]})
    with pytest.raises(contract_schema.ContractValidationError):
        contract_schema.validate_contract(doc)


def test_the_schema_refuses_a_repeated_axis():
    """A repeated axis is a shape error the schema can state (``uniqueItems``);
    ``run_grids`` also refuses it directly for a hand-built document, because a
    library entry point cannot assume the caller went through the schema."""
    doc = _doc_with_grid({"axes": [SAVINGS, SAVINGS], "values": [[0.1], [0.2]]})
    with pytest.raises(contract_schema.ContractValidationError):
        contract_schema.validate_contract(doc)


# ── The crossing: two axes, one row per cell, each row naming its cell ──────

def test_a_grid_crosses_both_axes_and_every_row_names_its_cell():
    """A 2x2 declaration yields the four cells of the CARTESIAN product, in the
    declared order (the last axis varies fastest), and each row carries the axis
    values that produced it -- ``cell`` -- not just a position in the list."""
    doc = _doc_with_grid({"axes": [AGE, SPEND],
                          "values": [[55, 60], [80000, 100000]]})
    entries = sweep.run_grids(doc)
    assert len(entries) == 1
    assert entries[0]["axes"] == [AGE, SPEND]
    rows = entries[0]["rows"]
    assert [r["cell"] for r in rows] == [
        {AGE: 55, SPEND: 80000},
        {AGE: 55, SPEND: 100000},
        {AGE: 60, SPEND: 80000},
        {AGE: 60, SPEND: 100000},
    ]
    # Both axes ENGAGE: the cells are not four copies of one run.
    assert len({r["plan_after_tax_estate"] for r in rows}) > 1
    # The row is report data, so it must survive being written to a report.
    json.dumps(rows)


def test_a_grid_row_carries_exactly_the_fact_fields_a_sweep_row_carries():
    """Acceptance criterion: a reader compares the grid to a sweep without
    relearning the vocabulary. The grid row is a sweep row's fact fields plus
    the cell it came from -- nothing renamed, nothing dropped."""
    doc = _doc_with_grid({"axes": [SAVINGS, SPEND],
                          "values": [[0.15], [90000]]})
    grid_row = sweep.run_grids(doc)[0]["rows"][0]
    sweep_row = sweep.run_axis_sweep(doc, SAVINGS, [0.15])[0]
    # `axis`/`value` describe a ONE-axis row and are deliberately absent from a
    # grid row, which is addressed by `cell` instead.
    assert set(grid_row) == (set(sweep_row) - {"axis", "value"}) | {"cell"}


def test_no_declared_grid_is_a_no_op_not_an_error():
    doc = minimal_example()
    doc["sensitivity"]["grids"] = []
    assert sweep.run_grids(doc) == []
    doc.pop("sensitivity")
    assert sweep.run_grids(doc) == []


# ── The grid IS the sweep at one value per axis (the equivalence test) ──────

def test_a_one_value_per_axis_grid_equals_a_single_axis_sweep():
    """The strongest statement that a grid is a CROSSING and not a second
    pricing path: on a grid whose only cell holds each axis at the value the
    document already declares, the cell IS the declared document, so its facts
    must equal a one-value sweep of either axis -- field for field.

    Both axes are plain scalar leaves whose declared value can be read back, so
    the two runs set the same leaves to the same values and any difference would
    be a real divergence, not a different question."""
    doc = minimal_example()
    savings = doc["assumptions"]["savings_rate"]
    rate = doc["assumptions"]["return_model"]["rate"]
    doc["sensitivity"]["grids"] = [{"axes": [SAVINGS, RETURN],
                                    "values": [[savings], [rate]]}]
    cell = sweep.run_grids(doc)[0]["rows"][0]
    for axis, value in ((SAVINGS, savings), (RETURN, rate)):
        swept = sweep.run_axis_sweep(doc, axis, [value])[0]
        assert {k: v for k, v in cell.items() if k != "cell"} == \
               {k: v for k, v in swept.items() if k not in ("axis", "value")}


def test_a_retirement_age_grid_axis_is_wrapped_like_a_sweep_axis():
    """``retirement_age.<person>`` is sugar (issue #517): sweeping it writes the
    person's whole ``candidate_ages`` list as ``[value]``. A grid axis goes
    through the SAME resolver, so the grid cell must equal the sweep -- if the
    grid wrote the bare age, the adapter would have read it as a list and the
    cell would not be the one declared."""
    doc = minimal_example()
    doc["sensitivity"]["grids"] = [{"axes": [AGE, SPEND],
                                    "values": [[55], [90000]]}]
    cell = sweep.run_grids(doc)[0]["rows"][0]
    swept = sweep.run_axis_sweep(doc, AGE, [55])[0]
    assert {k: v for k, v in cell.items() if k != "cell"} == \
           {k: v for k, v in swept.items() if k not in ("axis", "value")}


# ── The cell bound (DP#32: loud, and it names both numbers) ─────────────────

def test_a_grid_over_the_cell_limit_is_refused_naming_cells_and_limit():
    """Nine cells are a table, nine hundred are an accident: the refusal must
    say how many cells were requested AND what the limit is, so the author can
    see how far over they are instead of guessing."""
    doc = _doc_with_grid({"axes": [SAVINGS, SPEND],
                          "values": [list(range(10)), [70000 + 1000 * i for i in range(10)]]})
    with pytest.raises(sweep.GridError) as exc:
        sweep.run_grids(doc)
    message = str(exc.value)
    assert "100" in message
    assert str(sweep.MAX_GRID_CELLS) in message
    assert SAVINGS in message and SPEND in message


def test_an_over_limit_grid_costs_no_optimizer_pass(monkeypatch):
    """The bound is a validation, not a post-run crash: a declaration that can
    never be honoured must not burn the anchor pass either (DP#32)."""
    doc = _doc_with_grid({"axes": [SAVINGS, SPEND],
                          "values": [list(range(10)), [70000 + 1000 * i for i in range(10)]]})
    calls = []
    monkeypatch.setattr(sweep, "run_optimization", _canned_optimizer(calls))
    with pytest.raises(sweep.GridError):
        sweep.run_grids(doc)
    assert calls == []


def test_a_grid_exactly_at_the_cell_limit_is_allowed(monkeypatch):
    """The bound is ``> MAX_GRID_CELLS``, not ``>=``: the largest legal table is
    the limit itself, and a grid that size runs every cell."""
    side = int(sweep.MAX_GRID_CELLS ** 0.5)
    assert side * side == sweep.MAX_GRID_CELLS  # the limit is a square table
    # Schema-legal values: every cell document is re-mapped through
    # ``to_internal_config``, which validates it, so a savings rate above 1
    # would be refused by the contract before the bound could be tested.
    doc = _doc_with_grid({"axes": [SAVINGS, SPEND],
                          "values": [[0.02 * i for i in range(side)],
                                     [70000 + 1000 * i for i in range(side)]]})
    calls = []
    monkeypatch.setattr(sweep, "run_optimization", _canned_optimizer(calls))
    rows = sweep.run_grids(doc)[0]["rows"]
    assert len(rows) == sweep.MAX_GRID_CELLS
    assert len(calls) == sweep.MAX_GRID_CELLS + 1  # the cells + ONE anchor pass


# ── The declaration must mean what it reads as (DP#32) ─────────────────────

def test_two_axes_on_the_same_leaf_fail_loudly():
    """``investment_return`` is an alias for ``assumptions.return_model.rate``
    (DP#9). Crossing both would set one leaf twice: the later assignment wins,
    so half of every cell's declared values would never reach the run."""
    doc = _doc_with_grid({"axes": ["investment_return", RETURN],
                          "values": [[0.04, 0.06], [0.05]]})
    with pytest.raises(sweep.GridError) as exc:
        sweep.run_grids(doc)
    message = str(exc.value)
    assert "investment_return" in message and RETURN in message


def test_a_grids_block_that_is_not_a_list_fails_loudly():
    doc = minimal_example()
    doc["sensitivity"]["grids"] = {"axes": [AGE, SPEND], "values": [[50], [80000]]}
    with pytest.raises(sweep.GridError):
        sweep.run_grids(doc)


def test_a_one_axis_grid_is_refused_directly_naming_the_sweep_spelling():
    """The schema refuses it too, but ``run_grids`` must not depend on the caller
    having gone through the schema -- and its message says WHERE the question
    belongs instead (DP#9: one spelling per question)."""
    doc = _doc_with_grid({"axes": [SPEND], "values": [[80000]]})
    with pytest.raises(sweep.GridError) as exc:
        sweep.run_grids(doc)
    assert "at least two axes" in str(exc.value)
    assert "sensitivity.sweeps" in str(exc.value)


def test_an_axis_that_is_not_a_string_fails_loudly():
    doc = _doc_with_grid({"axes": [SAVINGS, 3], "values": [[0.1], [1]]})
    with pytest.raises(sweep.GridError):
        sweep.run_grids(doc)


def test_values_that_are_not_a_list_fail_loudly():
    doc = _doc_with_grid({"axes": [SAVINGS, SPEND], "values": {"a": 1}})
    with pytest.raises(sweep.GridError) as exc:
        sweep.run_grids(doc)
    assert "no value lists" in str(exc.value)


def test_an_axis_whose_values_are_not_a_list_fails_loudly():
    doc = _doc_with_grid({"axes": [SAVINGS, SPEND], "values": [[0.15], 90000]})
    with pytest.raises(sweep.GridError) as exc:
        sweep.run_grids(doc)
    assert SPEND in str(exc.value)


def test_a_repeated_axis_fails_loudly():
    doc = _doc_with_grid({"axes": [SAVINGS, SAVINGS], "values": [[0.1], [0.2]]})
    with pytest.raises(sweep.GridError) as exc:
        sweep.run_grids(doc)
    assert SAVINGS in str(exc.value)


def test_values_that_do_not_pair_with_the_axes_fail_loudly():
    doc = _doc_with_grid({"axes": [SAVINGS, SPEND], "values": [[0.1], [80000], [90000]]})
    with pytest.raises(sweep.GridError) as exc:
        sweep.run_grids(doc)
    assert "2 axes" in str(exc.value) and "3 value lists" in str(exc.value)


def test_a_grid_axis_that_does_not_resolve_fails_loudly_naming_it(monkeypatch):
    doc = _doc_with_grid({"axes": [SAVINGS, "assumptions.not.a.leaf"],
                          "values": [[0.1], [1]]})
    calls = []
    monkeypatch.setattr(sweep, "run_optimization", _canned_optimizer(calls))
    with pytest.raises(sweep.SweepPathError) as exc:
        sweep.run_grids(doc)
    assert "assumptions.not.a.leaf" in str(exc.value)
    assert calls == []


def test_an_empty_value_list_on_a_grid_axis_fails_loudly():
    doc = _doc_with_grid({"axes": [SAVINGS, SPEND], "values": [[], [80000]]})
    with pytest.raises(sweep.SweepPathError):
        sweep.run_grids(doc)


def test_a_cell_value_the_contract_refuses_fails_loudly():
    """A cell is a whole document, re-mapped and validated like any other, so a
    grid cannot smuggle a value the contract refuses into a cell that looks
    measured (DP#32: no silent substitution, and no silent acceptance either)."""
    doc = _doc_with_grid({"axes": [SAVINGS, SPEND],
                          "values": [[0.15, 2.0], [90000]]})
    with pytest.raises(contract_schema.ContractValidationError) as exc:
        sweep.run_grids(doc)
    assert "savings_rate" in str(exc.value)


def test_the_anchor_pass_is_paid_once_for_every_declared_grid(monkeypatch):
    """The frozen plan depends on the contract and the objective, never on the
    grid: two one-cell grids must cost one anchor pass plus two cells."""
    doc = _doc_with_grid({"axes": [SAVINGS, SPEND], "values": [[0.15], [90000]]},
                         {"axes": [SAVINGS, RETURN], "values": [[0.15], [0.06]]})
    calls = []
    monkeypatch.setattr(sweep, "run_optimization", _canned_optimizer(calls))
    entries = sweep.run_grids(doc)
    assert len(entries) == 2
    assert len(calls) == 3


# ── Readable output: a reader must find the cell where the plan breaks ──────

def _grid_row_stub(cell, **over):
    """A complete grid row, so a formatting test exercises the real shape
    instead of a subset that silently stops testing new fields."""
    row = {
        "cell": cell,
        "plan_present": True,
        "plan_strategy": "plan-x", "plan_drawdown_order_id": "configured",
        "plan_draw_fraction": 0.0,
        "plan_objective_score": 1_000_000.0, "plan_label": None,
        "plan_after_tax_estate": 500_000.0,
        "plan_engaged": True, "plan_exhausted": False,
        "plan_first_shortfall_year": None, "plan_shortfall_years": 0,
        "plan_solvency_engaged": True, "plan_ruined": False,
        "plan_first_ruin_year": None,
        "winner_present": True,
        "winner_strategy": "winner-x", "winner_drawdown_order_id": "configured",
        "winner_draw_fraction": 0.0,
        "winner_objective_score": 1_000_000.0, "winner_label": None,
        "winner_after_tax_estate": 500_000.0,
        "winner_engaged": True, "winner_exhausted": False,
        "winner_first_shortfall_year": None, "winner_shortfall_years": 0,
        "winner_solvency_engaged": True, "winner_ruined": False,
        "winner_first_ruin_year": None,
    }
    row.update(over)
    return row


def _entry_for_format():
    return {"axes": [AGE, SPEND], "rows": [
        _grid_row_stub({AGE: 50, SPEND: 75000}),
        # The cell where the plan breaks: ruined, at a named first-ruin year.
        _grid_row_stub({AGE: 50, SPEND: 105000}, plan_ruined=True,
                       plan_first_ruin_year=23),
        _grid_row_stub({AGE: 55, SPEND: 75000}),
        # A cell that never ran the solvency identity: "unchecked", not "no".
        _grid_row_stub({AGE: 55, SPEND: 105000}, plan_solvency_engaged=False),
        # A cell whose ranking lacked the frozen plan: ABSENT, never a zero.
        _grid_row_stub({AGE: 60, SPEND: 105000}, plan_present=False,
                       plan_objective_score=None, plan_engaged=False,
                       plan_solvency_engaged=False),
    ]}


def test_the_table_names_every_cell_by_its_axis_values():
    """Readability is the feature: a row that did not carry its axis values
    would leave a reader unable to say which of the four cells breaks."""
    table = sweep.format_grid(_entry_for_format())
    assert AGE in table and SPEND in table       # the axes are named
    assert "75,000" in table and "105,000" in table
    assert "50" in table and "55" in table
    assert "PLAN" in table and "WINNER" in table  # same two families as a sweep
    assert "YES (yr 23)" in table                # the breaking cell, by year
    assert "n/a (absent)" in table               # a missing plan is not a zero
    assert "n/a (unchecked)" in table            # an unrun solvency check too
    assert "ranked 4 of 5 cells" in table        # coverage is stated, not implied


def test_format_all_renders_a_grid_beside_the_sweeps():
    out = sweep.format_all({}, grids=[_entry_for_format()])
    assert "Grid:" in out
    assert "No sweeps declared" not in out
    # ... and no grid, no sweeps is still the (unchanged) empty-report message.
    assert "No sweeps declared" in sweep.format_all({})
