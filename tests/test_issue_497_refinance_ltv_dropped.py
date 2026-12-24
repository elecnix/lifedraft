"""Issue #497: ``decisions.mortgage.refinance_options[].ltv`` is no longer a
contract field; ``cash_out`` is the only quantity a refinance option declares.

The schema used to require a per-option ``ltv`` and the adapter never read it:
``contract_decisions.map_mortgage_decisions`` carried ``cash_out`` into
``scenarios.refinance[]``, and ``scenario_discovery._convert_refinance_scenarios``
derived each option's LTV as ``(mortgage_balance + cash_out) / house_value``.
A declared ``ltv`` that disagreed with its own ``cash_out`` was accepted and
then ignored, so an option could read as coherent while its cash-out no longer
fitted the balance sheet.

The LTV of an option is a derived value (DP#1: store the facts, not what is
computed from them), and keeping a second spelling of it is what let the two
drift apart (DP#9). These tests pin the three cases:

  * a document that still declares ``ltv`` on an option is refused, and the
    refusal names that option;
  * a document whose options declare only ``cash_out`` loads;
  * each declared option's LTV, as the optimizer sees it, is the one derived
    from ``cash_out`` and the balance sheet.

Fabricated round numbers, role-based names (DP#4/DP#15).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "tests"))

import contract_schema  # noqa: E402
import input_contract as ic  # noqa: E402
import optimize  # noqa: E402
from contract_errors import ContractValidationError  # noqa: E402
from _example_doc import minimal_example  # noqa: E402


def _options(doc):
    return doc["decisions"]["mortgage"]["refinance_options"]


def test_schema_has_no_ltv_on_a_refinance_option():
    """The field is gone from the schema, not merely left optional: an
    optional dead field would still be accepted and still be ignored."""
    refinance_option = contract_schema.load_universal_schema()["$defs"]["refinance_option"]
    assert "ltv" not in refinance_option["properties"]
    assert "ltv" not in refinance_option["required"]


def test_an_option_that_still_declares_ltv_is_refused_and_named():
    doc = minimal_example()
    _options(doc)[1]["ltv"] = 0.55
    with pytest.raises(ContractValidationError) as excinfo:
        ic.to_internal_config(doc)
    message = str(excinfo.value)
    assert "decisions/mortgage/refinance_options/1" in message
    assert "'ltv' was unexpected" in message


def test_options_that_declare_only_cash_out_load():
    doc = minimal_example()
    assert all("ltv" not in option for option in _options(doc))
    cfg = ic.to_internal_config(doc)
    assert [s["cash_out"] for s in cfg["scenarios"]["refinance"]] == [
        option["cash_out"] for option in _options(doc)
    ]


def test_each_declared_option_ltv_is_derived_from_cash_out_and_the_balance_sheet():
    doc = minimal_example()
    cfg = ic.to_internal_config(doc)
    house_value = cfg["property"]["house_value"]
    mortgage_balance = cfg["property"]["mortgage_balance"]

    candidates = {c["id"]: c for c in optimize.declared_refinance_candidates(cfg)}
    assert set(candidates) == {option["id"] for option in _options(doc)}
    for option in _options(doc):
        expected = round((mortgage_balance + option["cash_out"]) / house_value, 4)
        assert candidates[option["id"]]["ltv"] == pytest.approx(expected)
