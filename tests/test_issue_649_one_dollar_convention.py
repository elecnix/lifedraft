"""Issue #649: every amount of a nominal document is in dollars of its ``as_of`` date.

Returns, salaries and tax brackets rose with inflation, while the budget, the
retirement target, CPP/QPP, OAS and employer pensions kept the same number of dollars
for decades. A long projection then looked richer than the household would be.
"""
import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import input_contract
from _example_doc import minimal_example
from countries.canada.adapter import CanadaAdapter
from dollars import amounts_of_the_year
from simulation import FamilySimulation
from simulation_config import SimulationConfig

START = 2026
INFLATION = 0.02
MODES = pytest.mark.parametrize("mode", ["yearly", "monthly"])


def _couple(mode, *, inflation, real_return=0.04, years=25, retirement=None, **over):
    """A couple of 60: one salary for five years, then pensions and registered savings.
    No debt and no taxable account, so nothing here is fixed in dollars."""
    settings = dict(
        projection_years=years, start_year=START, time_step=mode,
        investment_return=(1 + real_return) * (1 + inflation) - 1,
        non_reg_yield_rate=0.0, inflation=inflation, salary_growth=inflation,
        savings_rate=0.0, living_costs=45_000, house_value=0, mortgage_balance=0,
        mortgage_rate=0.0, margin_available=0, children=[], portfolio_data={},
        retirement_data={"spending_target": 70_000, **(retirement or {})},
        family_members=[
            {"role": "primary", "id": "primary", "gross_income": 80_000,
             "birth_year": 1966, "retirement_age": 65, "cpp_monthly_estimated": 1_200,
             "rrsp_balance": 700_000, "tfsa_balance": 100_000},
            {"role": "spouse", "id": "spouse", "gross_income": 0, "birth_year": 1966,
             "retirement_age": 65, "cpp_monthly_estimated": 800,
             "tfsa_balance": 80_000}])
    settings.update(over)
    config = SimulationConfig(**settings)
    return FamilySimulation(
        config, use_readvanceable=False, line_draw=config.line_draw(0.0)).run()


@MODES
def test_a_nominal_document_agrees_with_the_same_household_in_real_dollars(mode):
    """The proof of the convention: once converted, every year is the same."""
    nominal = _couple(mode, inflation=INFLATION)
    real = _couple(mode, inflation=0.0)
    assert len(nominal) == len(real) == 25
    assert any(r.drawdown_taxable > 0 for r in real)
    for name in ("cpp_income", "oas_income", "retirement_spending_target",
                 "living_costs", "after_tax_income", "drawdown_income", "total_assets"):
        converted = [getattr(r, name) / (1 + INFLATION) ** i
                     for i, r in enumerate(nominal)]
        # The brackets are rounded to the cent, each year, on each side.
        assert converted == pytest.approx(
            [getattr(r, name) for r in real], abs=1.0), name


@MODES
def test_an_oas_amount_from_the_household_grows_once(mode):
    """The override already grew in the rule. It must not grow a second time."""
    results = _couple(mode, inflation=INFLATION, retirement={"oas_annual_max": 8_000})
    year = 10
    assert results[year].oas_income == pytest.approx(
        2 * 8_000 * (1 + INFLATION) ** year, abs=0.01)


@MODES
def test_frozen_brackets_do_not_freeze_the_budget_or_the_benefits(mode):
    results = _couple(mode, inflation=INFLATION, frozen_brackets=True)
    assert results[3].living_costs == pytest.approx(45_000 * (1 + INFLATION) ** 3)
    assert results[10].retirement_spending_target == pytest.approx(
        70_000 * (1 + INFLATION) ** 10)
    assert results[10].cpp_income == pytest.approx(
        (1_200 + 800) * 12 * (1 + INFLATION) ** 10)


@MODES
def test_only_the_pension_declared_indexed_grows(tmp_path, mode):
    """Two employer pensions in one couple: 12,000 indexed and 9,000 that isn't. Each
    amount is what it pays when it starts, and the indexed one rises from there."""
    doc = copy.deepcopy(minimal_example())
    doc["assumptions"]["time_step"] = mode
    doc["assumptions"]["inflation"] = INFLATION
    people = {p["id"]: p for p in doc["people"]}
    for person, amount, indexed in (("p1", 12_000, True), ("p2", 9_000, False)):
        people[person].setdefault("benefits", {})["employer_pension"] = {
            "start_date": "2026-01-01", "annual_amount": amount, "indexed": indexed}
    path = tmp_path / "input.json"
    path.write_text(json.dumps(doc))
    config = SimulationConfig.from_dict(input_contract.load_and_map(str(path)))
    results = FamilySimulation(
        config, adapter=CanadaAdapter(config), line_draw=0.0).run()
    starts = [member["birth_year"] + member["retirement_age"] - START
              for member in config.family_members[:2]]
    assert min(starts) > 0 and max(starts) + 10 < len(results)
    for i, result in enumerate(results):
        indexed = 12_000 * (1 + INFLATION) ** (i - starts[0]) if i >= starts[0] else 0
        level = 9_000 if i >= starts[1] else 0
        assert result.pension_income == pytest.approx(indexed + level, abs=0.01), i


def test_each_kind_of_amount_follows_its_own_rule():
    """A dated expense, a gift, a rent and a carrying cost grow. A contract payment, an
    insurance premium and an amount with its own date stay as written."""
    config = SimulationConfig(
        inflation=INFLATION, living_costs=50_000,
        expense_segments=[{"amount": 10_000, "from": "2030-01-01", "to": None}],
        gifts=[{"id": "gift", "amount": 1_000}],
        properties=[{"value": 300_000, "rental": {"gross_rent_annual": 20_000,
                                                  "expenses_annual": 5_000,
                                                  "mortgage_interest_annual": 3_000},
                     "carrying_costs": {"annual_amount": 4_000, "fraction_of_value": 0.01},
                     "purchase": {"year": 2036, "net_equity": 60_000,
                                  "mortgage_amount": 240_000}}],
        cash_flows=[{"amount": -620, "year": 2036}],
        installment_plans=[{"monthly_amount": 100}])
    before = copy.deepcopy(config)
    later = amounts_of_the_year(config, 10)
    grown = (1 + INFLATION) ** 10
    [prop] = later.properties
    assert later.living_costs == pytest.approx(50_000 * grown)
    assert later.expense_segments[0]["amount"] == pytest.approx(10_000 * grown)
    assert later.gifts[0]["amount"] == pytest.approx(1_000 * grown)
    assert prop["rental"]["gross_rent_annual"] == pytest.approx(20_000 * grown)
    assert prop["rental"]["expenses_annual"] == pytest.approx(5_000 * grown)
    assert prop["carrying_costs"]["annual_amount"] == pytest.approx(4_000 * grown)
    assert prop["rental"]["mortgage_interest_annual"] == 3_000
    assert prop["purchase"] == before.properties[0]["purchase"]
    assert prop["value"] == 300_000
    assert later.cash_flows == before.cash_flows
    assert later.installment_plans == before.installment_plans
    assert config == before


@MODES
def test_nothing_grows_in_a_real_document(mode):
    """The document's own inflation is there to convert other figures, not these."""
    results = _couple(mode, inflation=INFLATION, dollar_basis="real",
                      investment_return=0.04, salary_growth=0.0)
    still = _couple(mode, inflation=0.0)
    for name in ("living_costs", "retirement_spending_target", "cpp_income",
                 "oas_income", "after_tax_income", "total_assets"):
        assert ([getattr(r, name) for r in results]
                == [getattr(r, name) for r in still]), name


def test_the_sensitivity_analysis_counts_inflation_once(monkeypatch):
    """It used to take inflation off the return, on amounts that now grow with it."""
    import sensitivity
    from scenario_overlay import ScenarioOverlay
    seen = {}

    def optimize(cfg, **_):
        seen.update(cfg)
        return [{"net_benefit": 1_000_000 * 1.02 ** 9, "strategy": "any"}]
    monkeypatch.setattr(sensitivity, "run_optimization", optimize)
    result = sensitivity.run_scenario(
        SimulationConfig(projection_years=10, inflation=0.03),
        ScenarioOverlay(label="one", investment_return=0.0608, mortgage_rate=0.05,
                        inflation=INFLATION))
    assert seen["return_model"]["rate"] == 0.0608
    assert seen["assumptions"]["inflation"] == INFLATION
    assert result["net_benefit"] == pytest.approx(1_000_000)
    assert result["real_return"] == pytest.approx(0.04)


def _document(**changes):
    doc = copy.deepcopy(minimal_example())
    doc["assumptions"].update(inflation=INFLATION, salary_growth=0.03)
    doc.update(changes)
    return doc


def _said(doc, tmp_path):
    import model_fidelity
    path = tmp_path / "input.json"
    path.write_text(json.dumps(doc))
    return "\n".join(model_fidelity.render_text(input_contract.load_and_map(str(path))))


def test_the_report_says_what_an_amount_means(tmp_path):
    doc = _document()
    said = _said(doc, tmp_path)
    assert (f"are in dollars of {doc['as_of']}, the document's date, and grow with "
            f"inflation, 2% a year. Salaries grow by 3% a year instead.") in said
    assert "an amount with its own date is in dollars of that date." in said
    assert "Tax brackets are frozen" not in said
    doc["assumptions"]["tax_law_overrides"]["frozen_brackets"] = True
    assert "Tax brackets are frozen at their 2026 level, so tax takes" in _said(doc, tmp_path)


@pytest.mark.parametrize("raises, also", [(0.0, False), (0.01, True)])
def test_the_report_of_a_real_document_says_what_still_grows(tmp_path, raises, also):
    doc = _document(dollars="real", real_base_year=2026)
    doc["assumptions"]["salary_growth"] = raises
    said = _said(doc, tmp_path)
    assert "constant dollars of 2026, and nothing grows with inflation." in said
    assert ("Salaries still grow by 1% a year." in said) is also
