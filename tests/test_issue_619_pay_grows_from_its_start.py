"""Issue #619: a stated yearly pay grows on each January 1 after it starts.

The same rule holds for a job that has already started, a job that starts later and the
amount of an income scenario. Employment insurance and insurance benefits don't grow. Every
case starts from a household document, with fabricated round numbers.
"""
import json

import pytest

import input_contract
import model_fidelity
import simulate
from optimize import _apply_income_scenario
from scenario_discovery import discover_anchors
from test_issue_599_self_employment import GROWTH, ROOT, STEPS, business, job, load, pay
from test_issue_618_each_income_its_own import PLAN, _disabled, replaced, second_job, shocks

FROM_JUNE = {"from": "2028-06-01"}
JUNE_ON = 214 / 366


@STEPS
def test_a_job_that_starts_later_grows_after_its_first_year(step):
    cfg = load(second_job(**FROM_JUNE), step=step)
    assert pay(cfg, 2028, 2029, 2031) == pytest.approx(
        [20_000 * JUNE_ON, 20_000 * GROWTH, 20_000 * GROWTH ** 3])


def test_a_business_that_starts_later_grows_with_its_expenses():
    cfg = load(business(amount=50_000, expenses_annual=10_000, **FROM_JUNE))
    assert pay(cfg, 2029) == pytest.approx([40_000 * GROWTH])


@STEPS
def test_a_raise_grows_after_its_first_year(step):
    cfg = load(job(), scenario=[replaced("job", 90_000, "2028-06-01")], step=step)
    assert pay(cfg, 2028, 2029, 2030) == pytest.approx(
        [60_000 * GROWTH ** 2 * (1 - JUNE_ON) + 90_000 * JUNE_ON,
         90_000 * GROWTH, 90_000 * GROWTH ** 2])


@pytest.mark.parametrize("kind", ["ei", "other"])
def test_a_benefit_stays_the_same(kind):
    cfg = load(job(), scenario=[replaced("job", 30_000, "2027-07-01", "2030-01-01", kind)])
    assert pay(cfg, 2028, 2029) == pytest.approx([30_000, 30_000])


def test_changing_jobs_at_the_pay_of_that_year_changes_nothing():
    same = [replaced("job", 60_000 * GROWTH ** 2, "2028-01-01")]
    years = range(2026, 2036)
    assert pay(load(job(), scenario=same), *years) == pytest.approx(pay(load(job()), *years))
    assert shocks(load(job(), scenario=same), *years) == [False] * 10


def test_notice_is_paid_at_the_salary_of_its_year():
    """Laid off on 2030-12-02 with 60 days of notice, so 30 days fall in 2031."""
    contract = {"probation_end": None, "notice_days": 60, "non_compete": None}
    cfg = load(job(employment=contract),
               scenario=[replaced("job", 0, "2030-12-02", kind="ei")])
    assert pay(cfg, 2030, 2031) == pytest.approx(
        [60_000 * GROWTH ** 4, 60_000 * GROWTH ** 5 * 30 / 365])


def test_a_partial_return_grows_once_when_it_crosses_a_january():
    """Disabled to 2031-03-14, then half of the salary until 2032-09-14."""
    cfg = _disabled(job(disability_coverage=PLAN),
                    partial={"months": 18, "salary_fraction": 0.5})
    salary = 60_000 * GROWTH ** 6
    half = 257 / 366                 # 1 January to 14 September 2032
    assert pay(cfg, 2032) == pytest.approx([salary * (0.5 * half + 1 - half)])


# The raise of the issue, on the shipped example: the salary of 118,000 becomes 150,000 in 2030.
PLAN_LABEL = ("Current mortgage rate | Refinance to 80% LTV | Balanced | SM: Yes | "
              "Deduction: Immediate | Retire @ 70")


def _example(job_dates=None, **scenarios):
    doc = json.loads((ROOT / "examples/lifedraft/single-run-two-adult/input.json").read_text())
    if job_dates:
        doc["people"][0]["incomes"][0].update(job_dates)
    doc["decisions"]["income"] = [
        {"id": label.lower(), "label": label, "overrides": overrides}
        for label, overrides in scenarios.items()]
    return input_contract.to_internal_config(doc)


def _each_year(growth):
    return [replaced("p1_employment", 150_000 * growth ** n, f"{2030 + n}-01-01",
                     f"{2031 + n}-01-01") for n in range(20)]


LAYOFF = [replaced("p1_employment", 32_000, "2027-01-01", "2027-07-01", "ei")]
RAISE = [replaced("p1_employment", 150_000, "2030-01-01")]


@pytest.fixture(scope="module")
def compared():
    cfg = _example(Stay=[], Layoff=LAYOFF, Raise=RAISE, Yearly=_each_year(GROWTH),
                   Flat=_each_year(1.0))
    rows = {}
    for combo in simulate.build_all_overlays(cfg, discover_anchors(cfg)):
        name, _, plan = combo["overlay"].label.partition(" | ")
        if plan == PLAN_LABEL:
            rows[name] = simulate.evaluate_overlay(cfg, combo["overlay"], combo["strategy_alloc"])
    return rows


def test_a_raise_gives_the_plan_of_the_same_raise_declared_year_by_year(compared):
    assert compared["Raise"]["net_benefit"] == pytest.approx(compared["Yearly"]["net_benefit"])


def test_a_raise_ranks_above_no_raise_and_above_a_layoff(compared):
    net = {name: row["net_benefit"] for name, row in compared.items()}
    assert net["Raise"] > net["Stay"] > net["Layoff"]


def test_a_raise_cuts_no_optional_spending(compared):
    cut = [y["solvency_discretionary_compressed"] for y in compared["Raise"]["year_by_year"]]
    assert cut == [0] * len(cut)


def test_a_raise_declared_flat_stays_flat(compared):
    pays = [y["primary_income"] for y in compared["Flat"]["year_by_year"]]
    assert pays[4:19] == pytest.approx([150_000] * 15)


def _notes(job_dates=None, **scenarios):
    return [line for entry in model_fidelity.to_dict(
                _example(job_dates, **scenarios))["approximations"]
            if entry["id"] == "raise_overtaken_by_ordinary_pay" for line in entry["findings"]]


def test_the_report_names_the_year_the_ordinary_pay_passes_a_flat_raise():
    note, = _notes(Stay=[], Flat=_each_year(1.0))
    assert "'Flat'" in note and "150,000 in 2039" in note and "152,646" in note


@pytest.mark.parametrize("overrides", [
    RAISE, LAYOFF, _each_year(GROWTH), _each_year(1.0)[:9],
    [replaced("p1_employment", 150_000, "2030-01-01", "2035-01-01"),
     replaced("p1_employment", 90_000, "2035-01-01")],
], ids=["raise", "layoff", "growing", "ends in time", "lower pay later"])
def test_the_report_says_nothing_when_no_raise_falls_behind(overrides):
    assert _notes(Changed=overrides) == []


@pytest.mark.parametrize("job_dates", [
    {"to": "2032-01-01"}, {"to": "2039-07-01"}, {"from": "2020-01-01", "to": "2026-03-01"},
], ids=["ends before", "ends that year", "already over"])
def test_the_report_says_nothing_when_the_job_would_have_ended(job_dates):
    """The salary would pass 150,000 in 2039, but the job is over by then or during that year,
    so the scenario pays more."""
    assert _notes(job_dates, Flat=_each_year(1.0)) == []


def test_the_report_gives_the_pay_of_a_job_that_ends_with_its_raise():
    """Both stop on 2039-07-01, so each pays 181 days of that year."""
    overrides = _each_year(1.0)[:10]
    overrides[-1]["to"] = "2039-07-01"
    note, = _notes({"to": "2039-07-01"}, Flat=overrides)
    ordinary = 118_000 * GROWTH ** 13
    assert f"{150_000 * 181 / 365:,.0f} in 2039" in note
    assert f"{ordinary * 181 / 365:,.0f} without" in note


def test_a_household_where_one_adult_has_no_income_still_gets_the_note():
    doc = json.loads((ROOT / "examples/lifedraft/single-run-two-adult/input.json").read_text())
    doc["people"][1]["incomes"] = []
    doc["decisions"]["income"] = [
        {"id": "flat", "label": "Flat", "overrides": _each_year(1.0)}]
    found, = input_contract.to_internal_config(doc)["assumptions"]["overtaken_raises"]
    assert (found["income_id"], found["year"]) == ("p1_employment", 2039)
