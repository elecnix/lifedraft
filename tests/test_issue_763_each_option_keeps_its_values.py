"""Each refinance option is priced with its own term, split and delay (#763).

The home is worth $650,000 and the household owes $340,000 on its mortgage, so
the largest refinance, at 80%, borrows $180,000. All figures are made up.

Most tests compare a plan with the same plan in a document that declares only
that option. There, no other option's values can reach it.
"""
import csv
import json
import os
import sys

import pytest

import input_contract
import model_fidelity
import optimize
import output_paths
import output_plugins
import simulate
from contract_errors import ContractAdaptationError
from objective import MAX_NET_BENEFIT
from optimize import explore
from output_plugins import HtmlReport, MarkdownReport, TextReport
from scenario_discovery import discover_anchors
from scenario_overlay import ScenarioOverlay
from strategy import StrategyEngine

_EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "examples", "lifedraft", "minimal-two-adult", "input.json")
_LARGEST = 180_000


def _option(cash_out, years, name=None, **values):
    name = name or f"Borrow {cash_out}"
    return {"id": name.lower().replace(" ", "_"), "label": name,
            "cash_out": cash_out, "amortization_years": years, **values}


_STAY = _option(0, 18, "Keep the loan")
_SHORT = _option(50_000, 15)
_LONG = _option(100_000, 30)


def _document(*options):
    with open(_EXAMPLE) as f:
        doc = json.load(f)
    choices = doc["decisions"]["mortgage"]
    del choices["structure_options"]
    choices["renewal_options"] = choices["renewal_options"][:1]
    choices["refinance_options"] = list(options)
    doc["decisions"]["income"] = doc["decisions"]["income"][:1]
    doc["decisions"]["horizon"]["until_age"] = 48
    return doc


def _household(*options):
    return input_contract.to_internal_config(_document(*options))


@pytest.fixture(autouse=True)
def one_process(monkeypatch, tmp_path):
    monkeypatch.setattr(optimize, "_resolve_workers", lambda: 1)
    monkeypatch.setattr(output_paths, "CACHE_DIR", str(tmp_path))


@pytest.fixture
def compare(tmp_path, monkeypatch, capsys):
    """Run ``compare-scenarios``: what it prints, and its JSON rows."""
    def run(*options, flags=()):
        source, report = tmp_path / "input.json", tmp_path / "report.json"
        source.write_text(json.dumps(_document(*options)))
        # A winner that borrows to invest starts 1,500 simulations of its own.
        monkeypatch.setattr(simulate, "run_monte_carlo", lambda *a, **k: None)
        monkeypatch.setattr(sys, "argv", ["compare-scenarios", "--input", str(source),
                                          "--json", str(report), *flags])
        simulate.main()
        return capsys.readouterr().out, json.loads(report.read_text())["results"]
    return run


@pytest.fixture
def optimized(tmp_path, monkeypatch, capsys):
    """Run ``optimize``: what it prints, its JSON rows, and its loan table."""
    def run(*options):
        source, report = tmp_path / "input.json", tmp_path / "report.json"
        source.write_text(json.dumps(_document(*options)))
        loans = []
        show = output_plugins._print_ltv_exploration
        monkeypatch.setattr(output_plugins, "_print_ltv_exploration",
                            lambda rows: (loans.extend(rows), show(rows)))
        monkeypatch.setattr(sys, "argv", ["optimize.py", "--input", str(source),
                                          "--json", str(report)])
        optimize.main()
        return capsys.readouterr().out, json.loads(report.read_text())["scenarios"], loans
    return run


def _first_year(row):
    return row["year_by_year"][0]


def _figures(row):
    return _first_year(row)["mortgage_payment"], row["net_benefit"]


def _compared(rows, option):
    """The figures of each plan that takes ``option``, by the plan's label."""
    found = {r["label"]: _figures(r) for r in rows if f"| {option['label']} |" in r["label"]}
    assert found
    return found


def _loans(rows, option):
    """The figures of ``option`` in optimize's loan table, by strategy."""
    found = {r["strategy"]: _figures(r) for r in rows
             if r.get("refinance_declared_label") == option["label"]}
    assert found
    return found


def _headline(rows):
    assert {r["cash_out"] for r in rows} == {_LARGEST}
    return {r["strategy"]: _figures(r) for r in rows}


def _terms(rows):
    return {(r["refinance_amortization_years"], r["refinance_amortization_source"])
            for r in rows}


# ── Declared options ────────────────────────────────────────────────────────

def test_compare_repays_each_loan_over_its_own_term(compare):
    _, forward = compare(_STAY, _SHORT, _LONG)
    _, backward = compare(_LONG, _SHORT, _STAY)
    for option in (_SHORT, _LONG):
        _, alone = compare(option)
        assert (_compared(forward, option) == _compared(backward, option)
                == _compared(alone, option))
    for option in (_SHORT, _LONG):
        rows = [r for r in forward if r["cash_out"] == option["cash_out"]]
        assert _terms(rows) == {(option["amortization_years"], "option")}
    assert _terms([r for r in forward if r["cash_out"] == 0]) == {(None, None)}


def test_optimize_repays_each_loan_over_its_own_term(optimized):
    """$50,000 falls on the 60% step that optimize always tries. $100,000 falls
    between two steps."""
    _, _, together = optimized(_STAY, _SHORT, _LONG)
    for option in (_SHORT, _LONG):
        assert _loans(together, option) == _loans(explore("ltv", _household(option)), option)


def test_two_options_with_the_same_amount_are_both_priced(compare, optimized):
    slow = _option(50_000, 30, "Borrow slowly")
    _, rows = compare(_SHORT, slow)
    printed, _, loans = optimized(_SHORT, slow)
    for option in (_SHORT, slow):
        assert _compared(rows, option) == _compared(compare(option)[1], option)
        assert _loans(loans, option) == _loans(explore("ltv", _household(option)), option)
        assert f"★ {option['label']}" in printed
    assert (set(_loans(loans, _SHORT).values())
            != set(_loans(loans, slow).values()))


@pytest.mark.parametrize("first, second", [
    pytest.param({"advance_split": {"deductible_non_reg": 20_000}},
                 {"deployment_schedule_years": 4, "parking_rate": 0.015},
                 id="a split and a schedule"),
    pytest.param({"deployment_lag_months": 9},
                 {"deployment_schedule_years": 4}, id="a lag and a schedule"),
    pytest.param({"deployment_lag_months": 9, "parking_rate": 0.02},
                 {}, id="a lag and nothing"),
])
def test_a_split_or_a_delay_stays_with_its_option(compare, first, second):
    options = [_option(50_000, 25, **first), _option(100_000, 25, **second)]
    _, rows = compare(_option(0, 25, "Keep the loan"), *options)
    for option in options:
        assert _compared(rows, option) == _compared(compare(option)[1], option)
        for row in rows:
            if row["cash_out"] == option["cash_out"]:
                year = _first_year(row)
                assert (year["deployment_lag_cost"] > 0) == ("deployment_lag_months" in option)
                assert (year["deployment_schedule_cost"] > 0) == (
                    "deployment_schedule_years" in option)


def test_the_structure_ranking_prices_each_option_with_its_own_values():
    def ranked(*options):
        doc = _document(*options)
        doc["decisions"]["mortgage"]["structure_options"] = [
            {"id": "all_mortgage", "label": "All mortgage", "revolving_share": 0.0}]
        return explore("mortgage_structure", input_contract.to_internal_config(doc))

    split = {**_SHORT, "advance_split": {"deductible_non_reg": 20_000}}
    late = {**_LONG, "deployment_lag_months": 9}
    together = ranked(split, late)
    for option in (split, late):
        found = {r["strategy"]: _figures(r) for r in together
                 if r["structure_basis_id"] == option["id"]}
        assert found
        assert found == {r["strategy"]: _figures(r) for r in ranked(option)}


def test_an_option_a_few_dollars_off_a_step_gets_its_own_row():
    candidates = optimize.refinance_candidates(_household(_option(50_010, 15)))
    assert [(round(c["cash_out"]), c["declared"]) for c in candidates
            if 0 < c["cash_out"] < 60_000] == [(50_000, False), (50_010, True)]


# ── Amounts that no option borrows ──────────────────────────────────────────

def test_the_headline_uses_the_term_that_all_the_options_share(optimized):
    printed, rows, _ = optimized(_STAY, _option(50_000, 20), _option(100_000, 20))
    shared = explore("income_scenario", _household(_option(50_000, 20)))
    assert _headline(rows) == _headline(shared)
    assert _terms(rows) == {(20, "all_options")}
    assert ("None of your options borrows $180,000. It is repaid over 20 years, the "
            "term of all your refinance options.") in printed


def test_the_headline_assumes_25_years_when_the_terms_differ(optimized):
    printed, rows, loans = optimized(_STAY, _SHORT, _LONG)
    assert _headline(rows) == _headline(explore("income_scenario", _household()))
    assert _terms(rows) == {(25, "assumed")}
    assert ("None of your options borrows $180,000, and their terms differ (15 and 30 "
            "years). The 25 years used here are an assumption. To use your own term, "
            "declare an option for this amount.") in printed
    undeclared = [r for r in loans if r["cashout"] > 0 and not r["refinance_declared"]]
    assert _terms(undeclared) == {(25, "assumed")}
    assert "Levels without a ★ are repaid over 25 years, an assumption" in printed


@pytest.mark.parametrize("options", [(), (_STAY,)])
def test_a_household_that_borrows_nothing_gets_the_assumed_term(options):
    rows = explore("income_scenario", _household(*options))
    assert _headline(rows) == _headline(explore(
        "income_scenario", _household(_option(50_000, 25))))
    assert _terms(rows) == {(25, "assumed")}
    assert rows[0]["refinance_notes"] == [
        "You declared no refinance that borrows money. The 25 years used here are an "
        "assumption."]


def test_an_amount_that_an_option_borrows_uses_that_option(capsys):
    largest = _option(_LARGEST, 15, deployment_lag_months=9)
    rows = explore("income_scenario", _household(_STAY, _LONG, largest))
    assert _headline(rows) == _headline(explore("income_scenario", _household(largest)))
    assert _terms(rows) == {(15, "option")}
    assert rows[0]["refinance_notes"][0] == (
        'Repaid over 15 years, as your option "Borrow 180000" says.')
    optimize._print_headline_basis(_household(largest), 0.80)
    assert "DIFFERENT plans" not in capsys.readouterr().out
    optimize._print_headline_basis(_household(_STAY, _LONG, largest), 0.80)
    assert "NOT the 2 other option(s) you declared" in capsys.readouterr().out


def test_an_amount_that_two_options_borrow_differently_is_nobodys():
    rows = explore("income_scenario", _household(
        _option(_LARGEST, 15), _option(_LARGEST, 30, "Borrow slowly")))
    assert _headline(rows) == _headline(explore("income_scenario", _household()))
    assert _terms(rows) == {(25, "assumed")}
    assert rows[0]["refinance_notes"] == [
        "Several of your options borrow $180,000, and they don't all use this plan's "
        "term. The 25 years used here are an assumption."]


@pytest.mark.parametrize("options, lead", [
    pytest.param([_option(50_000, 25, advance_split={"deductible_non_reg": 20_000}),
                  _option(100_000, 25)],
                 "One of your options borrows $50,000, but this plan uses another split.",
                 id="split"),
    pytest.param([_option(50_000, 25, advance_split={"deductible_non_reg": 20_000},
                          deployment_lag_months=9), _option(100_000, 25)],
                 "One of your options borrows $50,000, but this plan uses another split "
                 "and delay.", id="split and delay"),
    pytest.param([_option(50_000, 25, deployment_lag_months=9),
                  _option(50_000, 25, "Borrow slowly", deployment_lag_months=3)],
                 "Several of your options borrow $50,000, and they don't all use this "
                 "plan's delay.", id="two options"),
])
def test_the_sentence_names_the_value_that_differs(options, lead):
    """The continuous search can end on a declared amount, with the values for an
    undeclared one."""
    from refinance_terms import refinance_row  # so that the other tests load without it
    row = refinance_row(_household(*options), ScenarioOverlay(
        "Refinance", cash_out=50_000, refinance_amortization_years=25))
    assert row["refinance_amortization_source"] == "all_options"
    assert row["refinance_notes"][0] == (
        lead + " It is repaid over 25 years, the term of all your refinance options.")


def test_the_sentence_about_the_split_stops_at_the_amount_borrowed():
    from refinance_terms import refinance_row
    cfg = _household(_option(150_000, 25, advance_split={"deductible_non_reg": 100_000}))
    row = refinance_row(cfg, ScenarioOverlay("Refinance", cash_out=40_000))
    assert row["refinance_notes"][1].startswith("The first $40,000 goes to")


def test_a_split_and_a_delay_apply_elsewhere_only_when_all_options_agree():
    """A lag of nine months and a $20,000 split, on both options, then on one."""
    values = {"advance_split": {"deductible_non_reg": 20_000}, "deployment_lag_months": 9}
    shared = explore("income_scenario", _household(
        _option(50_000, 25, **values), _option(100_000, 25, **values)))
    alone = explore("income_scenario", _household(_option(50_000, 25, **values)))
    plain = explore("income_scenario", _household(_option(50_000, 25)))
    mixed = explore("income_scenario", _household(
        _option(50_000, 25, **values), _option(100_000, 25)))

    assert _headline(shared) == _headline(alone) != _headline(plain)
    assert _headline(mixed) == _headline(plain)
    for rows, source in [(shared, "all_options"), (mixed, "left_out"), (plain, "none")]:
        assert {(r["refinance_split_source"], r["refinance_timing_source"])
                for r in rows} == {(source, source)}
    assert shared[0]["refinance_notes"][1:] == [
        "The first $20,000 goes to the non-registered account, as in all your refinance "
        "options.",
        "It is invested after 9 months, as in all your refinance options."]
    assert mixed[0]["refinance_notes"][1:] == [
        "Your options do not all split the money the same way, so none of their splits is "
        "used: registered accounts are filled first.",
        "Your options do not all invest the money at the same pace, so this amount is "
        "invested right away."]
    assert len(plain[0]["refinance_notes"]) == 1


def test_the_continuous_search_uses_one_term_for_every_amount():
    """With $100,000 owed, the search starts on a refinance."""
    def search(*options):
        cfg = _household(*options)
        cfg["property"]["mortgage_balance"] = 100_000
        anchors = {"strategy": discover_anchors(cfg)["strategy"][:1],
                   "sm_options": [False], "deduct_later_options": [False]}
        rows, _ = simulate.run_scipy_optimization(cfg, anchors, MAX_NET_BENEFIT)
        return [r for r in rows if r["cash_out"] > 0]

    refinanced = search(_SHORT, _LONG)
    assert refinanced
    assert [_figures(r) for r in refinanced] == [_figures(r) for r in search()]
    assert _terms(refinanced) == {(25, "assumed")}


# ── Values with no money to apply to ────────────────────────────────────────

@pytest.mark.parametrize("values", [
    {"advance_split": {"deductible_non_reg": 20_000}},
    {"deployment_lag_months": 9},
    {"deployment_schedule_years": 4},
])
def test_an_option_that_borrows_nothing_cannot_say_how_to_invest_it(values):
    with pytest.raises(ContractAdaptationError) as refused:
        _household(_option(0, 18, "Keep the loan", **values), _LONG)
    message = str(refused.value)
    assert "keep_the_loan" in message and next(iter(values)) in message
    assert "Move" in message and "or remove" in message


def test_a_zero_on_an_option_that_borrows_nothing_is_accepted():
    cfg = _household(_option(0, 18, advance_split={"deductible_non_reg": 0},
                             deployment_lag_months=0))
    assert cfg["scenarios"]["refinance"][0]["cash_out"] == 0


# ── The reports, and what they read ─────────────────────────────────────────

def test_every_report_says_how_the_first_plan_is_repaid():
    option = _option(_LARGEST, 15, "Borrow <b>it</b> *all*")
    cfg = _household(option)
    rows = explore("income_scenario", cfg)
    said = "Repaid over 15 years, as your option"
    text, page, markdown = (report(rows, cfg).render()
                            for report in (TextReport, HtmlReport, MarkdownReport))
    assert f'{said} "{option["label"]}" says.' in text
    assert said in page and said in markdown
    assert "<b>it</b>" not in page and "&lt;b&gt;it&lt;/b&gt;" in page
    assert "<b>it</b>" not in markdown


def test_compare_does_not_repeat_the_name_that_its_plan_already_shows(compare):
    printed, rows = compare(_SHORT)
    assert rows[0]["refinance_notes"] == [
        "Repaid over 15 years, the term of its refinance option."]
    assert rows[0]["refinance_notes"][0] in printed


def test_a_plan_that_borrows_nothing_says_nothing(compare):
    _, rows = compare(_STAY)
    assert all(r["refinance_notes"] == [] for r in rows)


def test_the_csv_gives_the_term_and_where_it_comes_from(compare, tmp_path):
    compare(_SHORT, flags=["--csv", str(tmp_path / "plans.csv")])
    with open(tmp_path / "plans.csv", newline="") as f:
        row = next(csv.DictReader(f))
    assert row["refinance_amortization_years"] == "15"
    assert row["refinance_amortization_source"] == "option"


def _render_page(monkeypatch, rows, cfg):
    """The page rebuilds its first plan: the overlays it builds, and the split it
    asks for each time it places a lump sum."""
    rebuilt, asked = [], []
    build = ScenarioOverlay.__init__
    fill = StrategyEngine.fill_room

    def overlay(self, *args, **kwargs):
        build(self, *args, **kwargs)
        rebuilt.append(self)

    def fill_room(self, amount, *args, **kwargs):
        asked.append(kwargs.get("deductible_non_reg_first"))
        return fill(self, amount, *args, **kwargs)

    monkeypatch.setattr(ScenarioOverlay, "__init__", overlay)
    monkeypatch.setattr(StrategyEngine, "fill_room", fill_room)
    HtmlReport(rows, cfg).render()
    return rebuilt, [split for split in asked if split is not None]


def test_the_execution_plan_follows_the_ranked_plan(monkeypatch):
    largest = _option(_LARGEST, 15, advance_split={"deductible_non_reg": 20_000},
                      deployment_lag_months=9)
    cfg = _household(_LONG, largest)
    rebuilt, splits = _render_page(monkeypatch, explore("income_scenario", cfg), cfg)
    assert [o.refinance_amortization_years for o in rebuilt] == [15]
    assert rebuilt[0].refinance_advance == {
        "refinance_advance_deductible_non_reg": 20_000,
        "deployment_lag_months": 9, "deployment_lag_parking_rate": 0.0}
    # Once for the plan's own table, once for the year it simulates again.
    assert splits == [20_000, 20_000]


def test_a_draw_from_the_line_follows_the_split_that_all_options_share(monkeypatch):
    cfg = _household(_option(50_000, 25, advance_split={"deductible_non_reg": 20_000}))
    row = simulate.evaluate_overlay(cfg, ScenarioOverlay("Draw", draw_fraction=0.5, ltv=0.52))
    _, splits = _render_page(monkeypatch, [row], cfg)
    assert splits == [20_000, 20_000]


def test_the_warning_about_a_lag_shows_when_one_option_has_one():
    cfg = _household(_option(50_000, 25, deployment_lag_months=9), _option(100_000, 25))
    assert "deployment_lag_months" not in cfg["property"]
    assert "deployment_lag_carry_is_linear" in {
        a.id for a in model_fidelity.active_approximations(cfg)}


@pytest.mark.parametrize("advance", [None, {}, {"deployment_lag_months": 9}])
def test_an_overlay_keeps_none_apart_from_nothing_declared(advance):
    overlay = ScenarioOverlay("Refinance", cash_out=50_000, refinance_advance=advance)
    assert ScenarioOverlay.from_dict(overlay.to_dict()).refinance_advance == advance
