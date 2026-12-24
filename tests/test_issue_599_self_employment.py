"""Issue #599: a self-employment income declared on a person reaches the
projection.

Every case starts from a household document and drives ``load_and_map`` and
``FamilySimulation.run()``. The figures are fabricated round numbers.
"""

import json
from pathlib import Path

import pytest

import input_contract
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "lifedraft" / "minimal-two-adult" / "input.json"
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


# ── #599: self-employment reaches the projection ─────────────────────

def test_a_current_self_employment_income_is_paid(tmp_path):
    results = _run(tmp_path, {"kind": "self_employment"})
    assert _pay(results, 2027, 2028) == pytest.approx([AMOUNT, AMOUNT])


def test_a_future_self_employment_income_is_paid_from_its_start(tmp_path):
    results = _run(tmp_path, {"kind": "self_employment", "from": "2028-01-01"})
    assert _pay(results, 2027, 2028) == pytest.approx([0, AMOUNT])


def test_an_ended_self_employment_income_stops(tmp_path):
    results = _run(tmp_path, {"kind": "self_employment", "to": "2028-01-01"})
    assert _pay(results, 2027, 2028) == pytest.approx([AMOUNT, 0])


def test_business_expenses_come_off_the_pay(tmp_path):
    results = _run(tmp_path, {"kind": "self_employment",
                              "expenses_annual": 5_000})
    assert _pay(results, 2027) == pytest.approx([AMOUNT - 5_000])
