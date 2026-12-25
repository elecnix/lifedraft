"""Issue #599: a self-employment income declared on a person reaches the projection.

Every case starts from a household document. The figures are fabricated round numbers.
"""
import json
import warnings
from pathlib import Path

import pytest

import input_contract
import model_fidelity
from contract_errors import ContractAdaptationError
from countries.canada.adapter import CanadaAdapter
from countries.canada.self_employed_contributions import self_employed_contribution_stack
from member_income import member_year_income
from optimize import _apply_income_scenario
from optimizer import GridOptimizer
from runway import shock_date_from_members
from scenario_discovery import discover_anchors
from scenario_overlay import ScenarioOverlay, apply_overlay
from simulation import FamilySimulation
from simulation_config import SimulationConfig

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "examples" / "lifedraft" / "minimal-two-adult" / "input.json"
AMOUNT = 85_000
GROWTH = 1.02       # the example's salary growth, applied each January 1 after 2026
STEPS = pytest.mark.parametrize("step", ["yearly", "monthly"])


def business(**more):
    return {"id": "business", "kind": "self_employment", "amount": AMOUNT,
            "from": "2015-01-01", "to": None, **more}


def job(**more):
    return {**business(), "id": "job", "kind": "employment", "amount": 60_000, **more}


def load(*incomes, step="yearly", scenario=None, person=0, change=None):
    doc = json.loads(EXAMPLE.read_text())
    doc["people"][person]["incomes"] = list(incomes)
    doc["assumptions"]["time_step"] = step
    doc["decisions"]["income"] = [] if scenario is None else [
        {"id": "changed", "label": "Changed", "overrides": scenario}]
    if change:
        change(doc)
    cfg = input_contract.to_internal_config(doc)
    if scenario is not None:
        cfg = _apply_income_scenario(cfg, discover_anchors(cfg)["income"][0])
    return cfg


def run(cfg):
    """``{year: result}``"""
    config = SimulationConfig.from_dict(cfg)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        results = FamilySimulation(config, adapter=CanadaAdapter(config)).run()
    return {config.start_year + n: r for n, r in enumerate(results)}


def pay(cfg, *years):
    results = run(cfg)
    return [results[year].primary_income for year in years]


@STEPS
def test_a_current_self_employment_income_is_paid(step):
    assert pay(load(business(), step=step), 2026, 2027, 2028) == pytest.approx(
        [AMOUNT, AMOUNT * GROWTH, AMOUNT * GROWTH ** 2])


@STEPS
def test_a_future_self_employment_income_is_paid_from_its_start(step):
    cfg = load(business(**{"from": "2028-01-01"}), step=step)
    assert pay(cfg, 2027, 2028) == pytest.approx([0, AMOUNT])


@STEPS
def test_an_ended_self_employment_income_stops(step):
    assert pay(load(business(to="2028-01-01"), step=step), 2027, 2028) == pytest.approx(
        [AMOUNT * GROWTH, 0])


def test_a_business_closed_before_the_snapshot_is_paid_for_its_days():
    assert pay(load(business(to="2026-03-01")), 2026, 2027) == pytest.approx(
        [AMOUNT * 59 / 365, 0])


@STEPS
def test_business_expenses_come_off_the_pay(step):
    cfg = load(business(expenses_annual=5_000), step=step)
    assert pay(cfg, 2026, 2027) == pytest.approx([80_000, 80_000 * GROWTH])


@STEPS
def test_a_business_adds_to_a_job(step):
    now = load(job(), business(amount=25_000), step=step)
    later = load(job(), business(amount=25_000, **{"from": "2028-01-01"}), step=step)
    assert pay(now, 2027) == pytest.approx([AMOUNT * GROWTH])
    assert pay(later, 2027, 2028) == pytest.approx(
        [60_000 * GROWTH, 60_000 * GROWTH ** 2 + 25_000])
    assert shock_date_from_members(later["family"]["members"]) is None


@STEPS
def test_a_small_business_that_starts_later_leaves_a_large_salary_alone(step):
    cfg = load(job(amount=150_000), business(amount=8_000, **{"from": "2028-07-01"}), step=step)
    assert pay(cfg, 2027, 2028, 2029) == pytest.approx(
        [150_000 * GROWTH, 150_000 * GROWTH ** 2 + 8_000 * 184 / 366,
         150_000 * GROWTH ** 3 + 8_000])


def test_the_report_says_that_no_cpp_is_charged_outside_quebec():
    def says(*incomes, province="ontario", **more):
        def move(doc):
            doc["jurisdiction"]["province"] = province
            for person in doc["people"]:
                person["residency"]["province"] = province
        return "no CPP contribution is charged" in "\n".join(
            model_fidelity.render_text(load(*incomes, change=move, **more)))

    assert says(business())
    assert says(business(), person=2)       # a child's
    assert says(job(), scenario=[{
        "income_id": "job", "kind": "self_employment", "amount": 50_000,
        "expenses_annual": None, "from": "2028-01-01", "to": None}])
    assert not says(job())
    assert not says(business(), province="quebec")


def test_a_loss_comes_off_the_salary_of_the_year():
    cfg = load(job(**{"from": "2026-03-01"}), business(amount=4_000, expenses_annual=10_000))
    assert pay(cfg, 2026, 2027) == pytest.approx(
        [60_000 * 306 / 365 - 6_000, 54_000 * GROWTH])


def test_only_the_business_pays_the_contributions_of_the_self_employed(monkeypatch):
    import simulation
    charged = []
    stack = simulation._self_employed_contribution_stack

    def recorded(amount, province, year):
        charged.append((year, amount))
        return stack(amount, province, year)

    monkeypatch.setattr(simulation, "_self_employed_contribution_stack", recorded)
    run(load(job(), business(amount=30_000, expenses_annual=5_000)))
    assert (2026, 25_000) in charged
    assert (2027, pytest.approx(25_000 * GROWTH)) in charged


@STEPS
def test_a_scenario_replaces_only_the_business_it_names(step):
    closed = [{"income_id": "business", "kind": "self_employment", "amount": 10_000,
               "expenses_annual": 2_000, "from": "2028-01-01", "to": "2029-01-01"}]
    cfg = load(business(), step=step, scenario=closed)
    results = run(cfg)
    assert [results[y].primary_income for y in (2027, 2028, 2029)] == pytest.approx(
        [AMOUNT * GROWTH, 8_000, AMOUNT * GROWTH ** 3])


def test_a_scenario_that_lowers_a_business_is_a_shock_and_a_raise_is_not():
    def shocks(amount):
        cfg = load(business(), scenario=[{
            "income_id": "business", "kind": "self_employment", "amount": amount,
            "expenses_annual": None, "from": "2028-01-01", "to": "2029-01-01"}])
        member = cfg["family"]["members"][0]
        return [member_year_income(member["gross_income"], member, year, 0.02,
                                   year - 2026).shock for year in (2027, 2028, 2029)]
    assert shocks(40_000) == [False, True, False]
    assert shocks(120_000) == [False, False, False]


def test_a_flat_scenario_amount_is_not_added_to_the_business():
    cfg = load(business())
    assert cfg["family"]["members"][0]["gross_income"] == AMOUNT
    config = SimulationConfig.from_dict(cfg)
    same, less = (apply_overlay(cfg, ScenarioOverlay(
        label="pay", primary_income=amount, spouse_income=None,
        mortgage_rate=config.mortgage_rate, investment_return=0.05, inflation=0.02))
        for amount in (AMOUNT, 28_000))
    assert same["family"]["members"][0] == cfg["family"]["members"][0]
    assert pay(less, 2026) == pytest.approx([28_000])
    swept = GridOptimizer(config)._apply_income_override(config, {"primary": 28_000})
    member = swept.family_members[0]
    assert member_year_income(member["gross_income"], member, 2026, 0.02, 0)[:3] == (
        pytest.approx((28_000, 28_000, 0)))


def test_a_disability_with_a_business_is_refused():
    def disabled(**dates):
        def change(doc):
            person = doc["people"][0]
            person["incomes"][0]["disability_coverage"] = None
            doc["decisions"]["disability"] = {
                "person": person["id"], "start_age": 50, "duration_months": 12,
                "partial_return": None}
        return load(job(), business(**dates), change=change)
    with pytest.raises(ContractAdaptationError, match="'business' has no end before that day"):
        disabled()
    disabled(to="2027-01-01")


def test_a_childs_business_funds_the_child_on_its_own_dates():
    """The child, born in 2010, saves from the net business income after its tax and its
    contributions, and earns RRSP room on it."""
    from simulation_state import child_after_tax_savings_for_year, child_year_income
    from tax_calculator import tax_on_income
    from tax_data import default_tax_provider
    cfg = load(business(amount=30_000, expenses_annual=4_000,
                        **{"from": "2027-01-01", "to": "2029-01-01"}), person=2)
    config = SimulationConfig.from_dict(cfg)
    child = config.children[0]
    assert [child_year_income(child, 2026, 0.02, n).income for n in range(4)] == (
        pytest.approx([0, 26_000, 26_000, 0]))
    brackets = default_tax_provider().get_combined_brackets(2027, "quebec")
    saved = child_after_tax_savings_for_year([child], 0.15, 0.02, 1, brackets, 2026, "quebec")
    assert saved == pytest.approx([0.15 * (
        26_000 - tax_on_income(26_000, brackets)
        - self_employed_contribution_stack(26_000, "quebec", 2027))])
    paid, without = run(cfg), run(load(person=2))
    assert paid[2026] == without[2026]
    assert paid[2027].annual_savings - without[2027].annual_savings == pytest.approx(3_900)
    assert paid[2027].child_accounts[0]["non_reg_acb"] == pytest.approx(saved[0])
    assert paid[2027].child_accounts[0]["rrsp_room"] == pytest.approx(0.18 * 26_000)


def test_another_adults_business_pays_its_contributions():
    from test_issue_899_nadult_accumulators import (
        _add_accumulator_adult, _load_example, _two_generation_subset)

    def saved(kind):
        doc = _add_accumulator_adult(_two_generation_subset(_load_example()))
        doc["people"][-1]["incomes"][0]["kind"] = kind
        cfg = input_contract.to_internal_config(doc)
        return run(cfg)[2026].extra_adult_accounts[0], cfg["savings"]["rate"]

    (employee, rate), (self_employed, _) = saved("employment"), saved("self_employment")
    assert self_employed["earned_income"] == employee["earned_income"] == 60_000
    # An employee's tax also has the credit for employment, so the gap is a little larger.
    contributions = rate * self_employed_contribution_stack(60_000, "quebec", 2026)
    gap = employee["savings"] - self_employed["savings"]
    assert contributions < gap < contributions + rate * 400


def test_the_labour_fund_credit_counts_a_business_as_work():
    from test_input_contract import _load_example, _two_generation_subset
    doc = _two_generation_subset(_load_example())
    doc["people"][0]["incomes"] = [business(expenses_annual=5_000)]
    doc["decisions"]["income"] = []
    assert input_contract.to_internal_config(doc)["lsif"]["employment_income"] == 80_000
