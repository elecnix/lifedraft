"""Issue #618: each declared income is paid on its own dates, and a scenario replaces only
the income it names.

Every case starts from a household document. The figures are fabricated round numbers, and
the expected pay is calculated by hand.
"""
import copy

import pytest

from contract_errors import ContractAdaptationError
from countries.canada.strategies import STRATEGY_BALANCED
from member_income import member_year_income
from optimize import _apply_income_scenario
from output_plugins import HtmlReport
from optimizer import GridOptimizer
from runway import shock_date_from_members
from scenario_discovery import discover_anchors
from scenario_overlay import ScenarioOverlay, apply_overlay
from simulate import build_all_overlays, enumerate_overlays
from simulation_config import SimulationConfig
from test_issue_599_self_employment import GROWTH, STEPS, business, job, load, pay, run

LATER = {"from": "2028-01-01"}


def second_job(**more):
    return job(id="second", amount=20_000, **more)


def replaced(income_id, amount, start, end=None, kind="employment"):
    return {"income_id": income_id, "kind": kind, "amount": amount,
            "expenses_annual": None, "from": start, "to": end}


def shocks(cfg, *years):
    member = cfg["family"]["members"][0]
    return [member_year_income(member, year, GROWTH - 1, year - 2026).shock for year in years]


@STEPS
def test_a_job_that_starts_later_adds_to_the_first(step):
    cfg = load(job(), second_job(**LATER), step=step)
    assert pay(cfg, 2027, 2028) == pytest.approx(
        [60_000 * GROWTH, 60_000 * GROWTH ** 2 + 20_000])


def test_a_new_job_is_not_a_shock():
    cfg = load(job(), second_job(**LATER))
    assert shocks(cfg, 2027, 2028, 2029) == [False] * 3
    assert shock_date_from_members(cfg["family"]["members"]) is None


@STEPS
def test_a_raise_on_one_job_leaves_the_other_alone(step):
    cfg = load(job(), second_job(), step=step,
               scenario=[replaced("second", 35_000, "2028-01-01")])
    assert pay(cfg, 2027, 2028) == pytest.approx(
        [80_000 * GROWTH, 60_000 * GROWTH ** 2 + 35_000])
    assert shocks(cfg, 2027, 2028) == [False, False]


@STEPS
def test_a_scenario_that_names_a_business_leaves_the_salary_alone(step):
    cfg = load(job(), business(amount=25_000), step=step,
               scenario=[replaced("business", 40_000, "2028-01-01", kind="self_employment")])
    assert pay(cfg, 2028) == pytest.approx([102_424])


@STEPS
def test_a_scenario_keeps_the_job_that_starts_later(step):
    cfg = load(job(), second_job(**LATER), step=step,
               scenario=[replaced("job", 10_000, "2028-01-01")])
    assert pay(cfg, 2027, 2028) == pytest.approx([60_000 * GROWTH, 30_000])


def test_a_scenario_can_replace_the_job_that_starts_later():
    cfg = load(job(), second_job(**LATER), scenario=[replaced("second", 5_000, "2028-07-01")])
    assert pay(cfg, 2028, 2029) == pytest.approx(
        [60_000 * GROWTH ** 2 + 20_000 * 182 / 366 + 5_000 * 184 / 366,
         60_000 * GROWTH ** 3 + 5_000 * GROWTH])


def test_a_scenario_can_name_a_job_that_is_over():
    """Someone out of work since 2020 finds a job in 2028."""
    cfg = load(job(to="2020-01-01"), scenario=[replaced("job", 40_000, "2028-01-01")])
    assert pay(cfg, 2026, 2027, 2028) == [0, 0, 40_000]
    assert shocks(cfg, 2026, 2027, 2028) == [False] * 3


def test_after_a_layoff_the_job_pays_what_it_would_have_paid():
    cfg = load(job(), scenario=[replaced("job", 30_000, "2027-01-01", "2028-01-01", "ei")])
    assert pay(cfg, 2026, 2027, 2028) == pytest.approx([60_000, 30_000, 60_000 * GROWTH ** 2])
    assert shocks(cfg, 2026, 2027, 2028) == [False, True, False]


def test_changing_jobs_at_the_same_pay_changes_nothing():
    def flat(doc):
        doc["assumptions"]["salary_growth"] = 0
    stays = run(load(job(), change=flat))
    moves = run(load(job(to="2028-05-01"), job(id="next", **{"from": "2028-05-01"}), change=flat))
    assert [r.primary_income for r in moves.values()] == pytest.approx(
        [r.primary_income for r in stays.values()])
    assert [r.total_assets for r in moves.values()] == pytest.approx(
        [r.total_assets for r in stays.values()])


def _pay_of_the_plans(cfg):
    """What ``compare-scenarios`` pays the first adult in 2027 and 2028, in each scenario."""
    anchors = discover_anchors(cfg)
    overlays = enumerate_overlays(cfg, anchors) + [
        plan["overlay"] for plan in build_all_overlays(cfg, anchors)]
    found = {anchor["label"]: set() for anchor in anchors["income"]}
    for overlay in overlays:
        member = apply_overlay(cfg, overlay)["family"]["members"][0]
        found[overlay.label.split(" | ")[0]].add(tuple(
            round(member_year_income(member, year, GROWTH - 1, year - 2026).income, 2)
            for year in (2027, 2028)))
    return found


def test_a_layoff_ends_in_the_comparison_as_it_does_in_the_optimizer():
    def scenarios(doc):
        doc["decisions"]["income"] = [
            {"id": "stay", "label": "Stay", "overrides": []},
            {"id": "layoff", "label": "Layoff", "overrides": [
                replaced("job", 30_000, "2027-01-01", "2027-07-01", "ei")]}]
    cfg = load(job(), second_job(), change=scenarios)
    laid_off = 30_000 * 181 / 365 + 60_000 * GROWTH * 184 / 365 + 20_000 * GROWTH
    kept = 80_000 * GROWTH ** 2
    assert _pay_of_the_plans(cfg) == {
        "Stay": {(round(80_000 * GROWTH, 2), round(kept, 2))},
        "Layoff": {(round(laid_off, 2), round(kept, 2))}}
    searched = _apply_income_scenario(cfg, discover_anchors(cfg)["income"][1])
    assert pay(searched, 2027, 2028) == pytest.approx([laid_off, kept])


def test_an_overlay_keeps_its_scenario_when_it_is_saved():
    cut = replaced("job", 30_000, "2027-01-01")
    overlay = ScenarioOverlay(label="cut", income_overrides={"primary": [cut]})
    assert ScenarioOverlay.from_dict(overlay.to_dict()) == overlay
    cfg = load(job())
    changed = apply_overlay(cfg, overlay)
    assert ScenarioOverlay.extract(cfg, changed).income_overrides == {"primary": [cut]}
    assert ScenarioOverlay.extract(cfg, cfg).income_overrides is None


@pytest.mark.parametrize("overrides, message", [
    ([replaced("job", 1, "2027-01-01"), replaced("job", 2, "2028-01-01")],
     "'job'.*2027-01-01 with no end.*2028-01-01"),
    ([replaced("unknown", 1, "2027-01-01")], "'unknown'.*'job'"),
], ids=["overlapping", "unknown"])
def test_overrides_that_cannot_be_paid_are_refused(overrides, message):
    member = {**load(job())["family"]["members"][0], "income_overrides": overrides}
    with pytest.raises(ValueError, match=message):
        member_year_income(member, 2028, 0.02, 2)


def test_two_incomes_replaced_at_the_same_time_are_both_replaced():
    cfg = load(job(), second_job(), scenario=[
        replaced("job", 30_000, "2028-01-01", kind="ei"),
        replaced("second", 0, "2028-01-01")])
    assert pay(cfg, 2027, 2028) == pytest.approx([80_000 * GROWTH, 30_000])


@pytest.mark.parametrize("owner, owners", [(0, "'p1'"), (1, "'p1', 'p2'"), (2, "'p1', 'ca'")],
                         ids=["one person", "two adults", "a child"])
def test_two_incomes_with_the_same_id_are_refused(owner, owners):
    """A scenario names an income by its id, so it would change the wrong pay, or both."""
    def share_the_id(doc):
        doc["people"][owner]["incomes"].append(job(amount=20_000))
    with pytest.raises(ContractAdaptationError, match=f"'job'.*belong to {owners}[.].*its own id"):
        load(job(), change=share_the_id)


def test_a_person_with_two_incomes_of_the_same_id_is_refused_without_a_document():
    member = copy.deepcopy(load(job(), second_job())["family"]["members"][0])
    member["incomes"][1]["id"] = "job"
    with pytest.raises(ValueError, match="'primary'.*'job'.*its own id"):
        member_year_income(member, 2027, 0.02, 1)


def test_a_pay_that_the_jobs_do_not_add_up_to_is_refused():
    member = copy.deepcopy(load(job())["family"]["members"][0])
    member["gross_income"] = 70_000
    with pytest.raises(ValueError, match="'primary'.*70,000.*60,000"):
        member_year_income(member, 2027, 0.02, 1)


def _disabled(*incomes, partial=None, **change):
    """Disabled from 2030-03-14 to 2031-03-14."""
    def event(doc):
        doc["decisions"]["disability"] = {
            "person": doc["people"][0]["id"], "start_age": 50, "duration_months": 12,
            "partial_return": partial}
    return load(*incomes, change=event, **change)


PLAN = {"waiting_period_days": 0, "replacement_rate": 0.5, "monthly_cap": 10_000,
        "premium_payer": "employer", "taxable": True}


@STEPS
def test_a_disability_stops_every_job_and_pays_its_benefits_once(step):
    cfg = _disabled(second_job(disability_coverage=None, **{"from": "2028-01-01"}),
                    job(disability_coverage=PLAN),
                    partial={"months": 12, "salary_fraction": 0.5}, step=step)
    salary = 60_000 * GROWTH ** 4
    before, after = 72 / 365, 293 / 365
    assert pay(cfg, 2029, 2030) == pytest.approx(
        [60_000 * GROWTH ** 3 + 20_000 * GROWTH,
         (salary + 20_000 * GROWTH ** 2) * before + 0.5 * salary * after])
    # Back at half of each salary for a year, then both jobs in full.
    half = 0.5 * (60_000 * GROWTH ** 5 + 20_000 * GROWTH ** 3)
    assert pay(cfg, 2031, 2033) == pytest.approx(
        [0.5 * salary * before + half * after,
         60_000 * GROWTH ** 7 + 20_000 * GROWTH ** 5])


def test_a_job_that_starts_after_the_disability_is_paid():
    cfg = _disabled(job(disability_coverage=None), second_job(**{"from": "2032-01-01"}))
    assert pay(cfg, 2032) == pytest.approx([60_000 * GROWTH ** 6 + 20_000])


def test_a_job_that_starts_during_the_disability_is_refused():
    with pytest.raises(ContractAdaptationError, match="'second'.*2030-06-01.*during"):
        _disabled(job(disability_coverage=None), second_job(**{"from": "2030-06-01"}))


def test_a_configuration_diff_gives_the_overlay_its_scenario():
    cut = replaced("job", 30_000, "2027-01-01")
    cfg = load(job())
    base, changed = (SimulationConfig.from_dict(c) for c in (cfg, apply_overlay(
        cfg, ScenarioOverlay(label="cut", income_overrides={"primary": [cut]}))))
    diff = SimulationConfig.overlay_diff(base, changed)
    assert ScenarioOverlay.from_overlay_diff(diff, base).income_overrides == {"primary": [cut]}


def test_the_grid_search_names_and_pays_a_scenario():
    config = SimulationConfig.from_dict(load(job(), second_job()))
    cut = {"label": "Cut", "primary": [replaced("job", 10_000, "2026-01-01")]}
    kept, less = (GridOptimizer(config).optimize(
        strategies=[STRATEGY_BALANCED], income_overrides=[scenario],
        use_readvanceable_options=[False], deduct_later_options=[False])[0]
        for scenario in (None, cut))
    assert less.score < kept.score
    assert "Cut" in less.scenario_name


def test_the_cash_flow_table_shows_the_plan_of_its_scenario():
    """The table projects the best row again, so it needs the scenario the row was run with."""
    report = HtmlReport.__new__(HtmlReport)
    report.base_cfg = load(job(), second_job())

    def saved(overrides):
        row = {"cash_out": 0, "readvanceable_mortgage": False, "deduct_later": False,
               "income_overrides": overrides}
        years = report._compute_yearly_cashflow(row, STRATEGY_BALANCED)
        return [year["annual_contribution"] for year in years[:2]]

    kept = saved(None)
    less = saved({"primary": [replaced("job", 10_000, "2027-01-01")]})
    assert less[0] == kept[0]
    assert less[1] < kept[1]
