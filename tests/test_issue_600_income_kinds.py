"""Issue #600: an income declared on a person reaches the projection or is
refused by name. It is never ignored.

Every case starts from a household document and drives ``load_and_map`` and
``FamilySimulation.run()``. The figures are fabricated round numbers.
"""

import json
from pathlib import Path

import pytest

import input_contract
from contract_errors import ContractAdaptationError
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "lifedraft" / "minimal-two-adult" / "input.json"
SCHEMA_KINDS = json.loads(
    (ROOT / "schema" / "defs" / "people.json").read_text()
)["$defs"]["income_kind"]["enum"]
NOT_MODELLED = ("rental", "investment", "ei", "other")
# Accepted and still ignored. Remove the entry with its fix.
KNOWN_GAPS = {"self_employment": "https://github.com/elecnix/lifedraft/issues/599"}
AMOUNT = 85_000


def _run(tmp_path, *incomes):
    """``{year: result}`` for the example with the first adult's incomes
    replaced by ``incomes`` and no income scenario."""
    doc = json.loads(EXAMPLE.read_text())
    doc["people"][0]["incomes"] = [
        {"id": f"income_{n}", "amount": AMOUNT, "from": "2015-01-01",
         "to": None, **income}
        for n, income in enumerate(incomes)]
    doc["decisions"]["income"] = []
    path = tmp_path / "household.json"
    path.write_text(json.dumps(doc))
    config = SimulationConfig.from_dict(input_contract.load_and_map(str(path)))
    results = FamilySimulation(config, adapter=CanadaAdapter(config)).run()
    first_year = int(doc["as_of"][:4])
    return {first_year + n: r for n, r in enumerate(results)}


def _pay(results, *years):
    return [results[year].primary_income for year in years]


# ── #600: a kind the engine does not model is refused ────────────────

@pytest.mark.parametrize("kind", NOT_MODELLED)
def test_a_kind_that_is_not_modelled_is_refused_by_name(kind, tmp_path):
    with pytest.raises(ContractAdaptationError) as refusal:
        _run(tmp_path, {"kind": kind})
    message = str(refusal.value)
    for part in ("'p1'", "'income_0'", f"kind={kind!r}", "not yet model",
                 "issues/620"):
        assert part in message
    assert ("properties[].rental" in message) == (kind == "rental")


@pytest.mark.parametrize("kind", NOT_MODELLED)
def test_an_income_that_ended_before_the_first_year_is_not_refused(
        kind, tmp_path):
    """It pays nothing in any projected year, so nothing is lost."""
    results = _run(tmp_path, {"kind": kind, "to": "2020-01-01"})
    assert _pay(results, 2027) == [0]


@pytest.mark.parametrize("kind", NOT_MODELLED)
def test_an_income_that_starts_after_as_of_is_refused(kind, tmp_path):
    with pytest.raises(ContractAdaptationError, match="not yet model"):
        _run(tmp_path, {"kind": kind, "from": "2028-01-01"})


def test_an_ended_employment_income_passes_too(tmp_path):
    results = _run(tmp_path, {"kind": "employment", "to": "2020-01-01"})
    assert _pay(results, 2027) == [0]


@pytest.mark.parametrize("kind", SCHEMA_KINDS)
def test_every_kind_the_schema_accepts_is_paid_or_refused(kind, tmp_path):
    """A known gap must still be ignored, so that its fix removes the entry."""
    try:
        results = _run(tmp_path, {"kind": kind})
    except ContractAdaptationError as refusal:
        assert f"kind={kind!r}" in str(refusal)
        assert kind not in KNOWN_GAPS
    else:
        assert (results[2027].primary_income > 0) == (kind not in KNOWN_GAPS), (
            f"{kind}: ignored, or a listed gap ({KNOWN_GAPS.get(kind)}) closed")


def test_an_ei_income_override_in_a_scenario_is_not_refused(tmp_path):
    """The shipped layoff scenario declares one."""
    doc = json.loads(EXAMPLE.read_text())
    assert any(override["kind"] == "ei"
               for scenario in doc["decisions"]["income"]
               for override in scenario["overrides"])
    assert input_contract.load_and_map(str(EXAMPLE))


def test_an_unmodelled_income_of_a_child_is_refused_too(tmp_path):
    doc = json.loads(EXAMPLE.read_text())
    adults = {"p1", "p2"}
    child = next(p for p in doc["people"] if p["id"] not in adults)
    child["incomes"] = [{"id": "allowance", "kind": "other", "amount": 1_000,
                         "from": "2026-01-01", "to": None}]
    path = tmp_path / "household.json"
    path.write_text(json.dumps(doc))
    with pytest.raises(ContractAdaptationError, match="'allowance'"):
        input_contract.load_and_map(str(path))
