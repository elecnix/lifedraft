"""Issue #532: ``sensitivity.sweeps`` accepts ANY JSON value, so a comparison
whose arms are STRUCTURED can be declared.

``sweeps`` is the JSON way to declare a comparison: one contract path, a list of
values, one row per value (#771). Its item type was ``{"type": "number"}``, so a
household comparing its own split of an undeducted RRSP deduction (#531) -- whose
arms are ``{amount, contributed_on, deduction_schedule}`` objects -- could not
declare the comparison at all: the boundary refused the document with
``... is not of type 'number'``.

The sweep machinery already handled a structured value (``_prepare_axis`` types
the values ``List[Any]``, ``voi._with_value`` sets any JSON value, the adapter
maps the object form). So the item type was the whole defect, and these tests
pin the two things that had to stay true once it widened:

* the arm reaches the ENGINE, not merely the pointer set -- an arm the schema
  accepts but the adapter silently drops is the same class of defect
  (the "parsed, mapped, then never passed" trap);
* the per-axis guards keep guarding: ``retirement_age.`` still refuses a
  fractional age, and now refuses a NON-number loudly instead of raising a bare
  ``TypeError`` from ``int(value)`` on a dict.

Relational, not snapshot: one row per declared arm, each carrying its own arm
verbatim. All figures fabricated, role-based ids (DP#4/DP#15).
"""
from __future__ import annotations

import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import contract_schema
import input_contract
import sweep


def _couple_doc() -> dict:
    """The shipped example trimmed to the couple + their children, the shape the
    Phase-1 engine can actually simulate (#598). Mirrors
    tests/test_issue_771_generalized_sweeps.py's fixture."""
    with open(contract_schema.EXAMPLE_PATH) as fh:
        doc = json.load(fh)
    keep = {"p1", "p2", "ca", "cb"}

    def owner_ids(owner):
        return {j["person"] for j in owner["joint"]} if isinstance(owner, dict) else {owner}

    doc["people"] = [p for p in doc["people"] if p["id"] in keep]
    for p in doc["people"]:
        p["relationships"] = [r for r in p["relationships"] if r["person"] in keep]
    for coll in ("accounts", "liabilities", "properties"):
        doc[coll] = [x for x in doc[coll] if owner_ids(x["owner"]) <= keep]
    doc["estate"]["rollover_overrides"] = [
        o for o in doc["estate"]["rollover_overrides"]
        if o["account"] in {a["id"] for a in doc["accounts"]}
    ]
    doc["estate"]["life_insurance"] = [
        i for i in doc["estate"]["life_insurance"] if i["owner"] in keep
    ]
    doc["assumptions"]["mortality"] = [
        m for m in doc["assumptions"]["mortality"] if m["person"] in keep
    ]
    doc.pop("provenance", None)
    return doc


_AXIS = "people.0.room.rrsp.undeducted_contributions"


def _arms() -> list:
    """The three arms of one comparison: no undeducted position, and the same
    position claimed in two different tax years. Fabricated round figures; the
    date is inside the document's ``as_of`` and inside the 60-day window of ITA
    s.146(5), so both 2026 and 2027 are legal claim years."""
    position = {"amount": 50000, "contributed_on": "2026-02-15"}
    return [
        0,
        {**position, "deduction_schedule": [{"year": 2026, "amount": 50000}]},
        {**position, "deduction_schedule": [{"year": 2027, "amount": 50000}]},
    ]


def _doc_declaring_the_election() -> dict:
    """A document whose sweep compares CLAIM TIMINGS of one undeducted RRSP
    position -- the comparison #531 made declarable and #532 made sweepable.

    The leaf has to be declared before it can be swept (a sweep path must
    resolve to a real contract leaf, #771), so the base document carries the
    first arm and the sweep replaces it."""
    doc = _couple_doc()
    doc["people"][0]["room"]["rrsp"]["undeducted_contributions"] = 0
    doc["sensitivity"]["sweeps"] = {_AXIS: copy.deepcopy(_arms())}
    return doc


# ── The defect: a structured arm could not even be DECLARED ──────────────────

def test_a_declared_list_of_objects_election_validates():
    """Before #532 this raised ``ContractValidationError``: ``sensitivity/
    sweeps/people.0.room.rrsp.undeducted_contributions/1: {'amount': ...} is not
    of type 'number'``. The declaration is legal now."""
    contract_schema.validate_contract(_doc_declaring_the_election())


def test_every_swept_arm_is_a_mappable_document():
    """Schema-legal is not enough: each arm, set on the document by the SAME
    pointer-set the sweep uses, must survive the boundary's mapping. An arm the
    schema accepts and the adapter refuses would be no better than before."""
    doc = _doc_declaring_the_election()
    path_group = sweep._expand_axis(doc, _AXIS)
    assert path_group == [_AXIS]
    for arm in _arms():
        doc_v = doc
        for path in path_group:
            doc_v = sweep.voi._with_value(doc_v, sweep._to_pointer(path), arm)
        input_contract.to_internal_config(doc_v)  # loud refusal, never a silent drop


def test_the_declared_arms_reach_the_engine(monkeypatch):
    """The trap this repo has already fallen into: parsed, mapped, then never
    passed. Drive ``_run_doc`` (the ONE place a swept point becomes a run) and
    read the arm off the INTERNAL config the optimizer is handed -- the scheduled
    ledger slice for the object arm, absent for the bare ``0`` arm."""
    doc = _doc_declaring_the_election()
    path_group = sweep._expand_axis(doc, _AXIS)
    captured = []

    def fake_run_optimization(internal, **kwargs):
        captured.append(internal)
        return []

    monkeypatch.setattr(sweep, "run_optimization", fake_run_optimization)
    arms = _arms()
    for arm in arms:
        sweep._run_doc(doc, [(a, p, arm) for a in [_AXIS] for p in path_group], None)

    assert len(captured) == len(arms)
    member = captured[0]["family"]["members"][0]
    # The bare-number arm declares no date and no schedule: the adapter maps the
    # amount and says nothing about a claim year (never an invented zero).
    assert member["rrsp_undeducted_contributions"] == 0
    assert "rrsp_undeducted_claims" not in member
    # Each object arm carries the year its household elected, not the other's.
    for internal, arm in zip(captured[1:], arms[1:]):
        member = internal["family"]["members"][0]
        assert member["rrsp_undeducted_contributions"] == arm["amount"]
        assert member["rrsp_undeducted_claims"] == [
            {"year": arm["deduction_schedule"][0]["year"],
             "amount": float(arm["amount"])}]


def test_one_row_per_declared_arm_each_carrying_its_arm_verbatim():
    """One row per value, and the row's ``value`` is the arm it was given -- the
    report prints it verbatim, so the row names the election it tested."""
    doc = _doc_declaring_the_election()
    arms = _arms()
    rows = sweep.run_axis_sweep(doc, _AXIS, arms)
    assert [r["value"] for r in rows] == arms
    assert [r["axis"] for r in rows] == [_AXIS] * len(arms)
    for row in rows:
        assert "winner_objective_score" in row
        assert "plan_objective_score" in row


# ── The guards keep guarding ────────────────────────────────────────────────

def test_a_structured_value_on_a_retirement_age_axis_is_refused_loudly():
    """Widening the item type makes a non-number representable on EVERY axis,
    including ``retirement_age.``, whose guard read ``int(value)`` -- which on a
    dict raised ``TypeError``. A retirement age is a number of years, so the
    refusal must stay a ``SweepPathError`` naming the value (DP#32)."""
    doc = _couple_doc()
    with pytest.raises(sweep.SweepPathError) as exc:
        sweep._prepare_axis(doc, "retirement_age.p1", [{"year": 2040}])
    assert "retirement_age.p1" in str(exc.value)


def test_a_fractional_retirement_age_is_still_refused():
    doc = _couple_doc()
    with pytest.raises(sweep.SweepPathError) as exc:
        sweep._prepare_axis(doc, "retirement_age.p1", [55.5])
    assert "fractional" in str(exc.value)


def test_an_empty_value_list_is_still_refused():
    """``minItems: 1`` survives the widening: a sweep over no values is not a
    sweep, and the schema says so before the axis check gets a chance."""
    doc = _doc_declaring_the_election()
    doc["sensitivity"]["sweeps"] = {_AXIS: []}
    with pytest.raises(contract_schema.ContractValidationError):
        contract_schema.validate_contract(doc)
