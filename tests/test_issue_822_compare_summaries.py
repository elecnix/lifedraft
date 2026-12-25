"""Issue #822: the best plan of each category, retirement age and RESP choice is the first
one of the main ranking.

Every case runs the real ``compare-scenarios`` on the shipped example, with made-up results
for the plans, and reads its screen. The reports are built here from the same plans: the
command itself only writes the HTML one. The names of the RESP plans are made up as well.

Two other files have a household with the engine's own results:
``test_issue_822_unpaid_bills_rank_last.py`` for the categories, and
``test_compare_scenarios_ranking.py`` for the retirement ages.
"""
import contextlib
import io
import json
import re
import sys
from types import SimpleNamespace

import pytest

import input_contract
import output_paths
import output_plugins
import simulate
from _example_doc import minimal_example
from objective import MAX_NET_BENEFIT, MIN_AFTER_TAX_ESTATE
from ranking import format_score
from report_fields import MissingReportField

_LEAVE_LESS = MIN_AFTER_TAX_ESTATE.name
_BASIS = f"Ranked by {_LEAVE_LESS}: a higher score is better."
_FAILS = "runs short or leaves bills unpaid"
_FORMATS = ["text", "html", "markdown"]


@pytest.fixture
def compared(tmp_path, monkeypatch):
    """What the real command prints, its HTML report, and its plans in ranking order."""
    def run(doc, objective=None):
        if objective is not None:
            doc["decisions"]["objective"] = objective
        source = tmp_path / "input.json"
        source.write_text(json.dumps(doc), encoding="utf-8")
        monkeypatch.setattr(sys, "argv", ["compare-scenarios", "--input", str(source),
                                          "--html", str(tmp_path / "r.html")])
        monkeypatch.setattr(output_paths, "CACHE_DIR", str(tmp_path))
        rankings, rank = [], simulate.rank_results

        def ranked(*args):
            rankings.append(rank(*args))
            return rankings[-1]

        monkeypatch.setattr(simulate, "rank_results", ranked)
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed):
            simulate.main()
        return SimpleNamespace(
            printed=printed.getvalue(), html=(tmp_path / "r.html").read_text(encoding="utf-8"),
            plans=[row.result for row in rankings[0].rows],
            cfg=input_contract.load_and_map(str(source)))
    return run


@pytest.fixture
def made_up(compared, monkeypatch):
    """The same command, with one plan for each set of ``figures``. A plan is one of the
    engine's, and ``figures`` replace its results."""
    def run(*figures, objective=MAX_NET_BENEFIT):
        real_overlays, real_plan = simulate.build_all_overlays, simulate.evaluate_overlay
        left, engine = list(figures), []

        def overlays(cfg, anchors):
            return real_overlays(cfg, anchors)[:1] * len(figures)

        def plan(*args, **kwargs):
            if not engine:
                engine.append(real_plan(*args, **kwargs))
            return {**engine[0], **left.pop(0)}

        monkeypatch.setattr(simulate, "build_all_overlays", overlays)
        monkeypatch.setattr(simulate, "evaluate_overlay", plan)
        ran = compared(minimal_example(), objective.name)
        assert not left
        return ran
    return run


def _plan(net_benefit, fails=None, score=None, **more):
    """Made-up results. ``fails`` is "unpaid" when bills are left unpaid, or "short" when
    only the planned withdrawals run short."""
    unpaid = 3_000.0 if fails == "unpaid" else 0.0
    return {
        "net_benefit": net_benefit, "objective_score": net_benefit if score is None else score,
        "cash_out": 0, "resp_cash_out": 0, "retirement_age": None, "deduct_later": False,
        "use_readvanceable": False, "readvanceable_mortgage": False,
        "exhausted": fails == "short",
        "drawdown_shortfall": {"engaged": True, "exhausted": fails == "short", "shortfall_years": 1,
                               "first_shortfall_year": 2, "first_shortfall_gap": 1_000.0,
                               "total_unmet": 1_000.0},
        "ruined": unpaid > 0,
        "solvency": {"engaged": True, "ruined": unpaid > 0, "uncovered_shortfall": unpaid,
                     "first_ruin_year": 2 if unpaid else None, "unchecked_reason": None}, **more}


def _section(printed, title):
    rule = "=" * 100 + "\n"
    return printed.split(title, 1)[1].split(rule, 1)[1].split("=" * 100)[0]


def _screen_line(printed, category):
    line, = re.findall(rf"^  {re.escape(category)} *: .*$", _section(printed, "BEST PER CATEGORY"),
                       flags=re.MULTILINE)
    return line.split(": ", 1)[1]


def _report(ran, name):
    """One report on the plans, best last, so that the order can only come from the report."""
    report = {"text": output_plugins.TextReport, "html": output_plugins.HtmlReport,
              "markdown": output_plugins.MarkdownReport, "json": output_plugins.JsonReport}[name]
    return report(ran.plans[::-1], ran.cfg).render()


def _categories(report):
    """The lines of the report's categories, from its title to the next one."""
    after = re.split(r"best per category", report, maxsplit=1, flags=re.IGNORECASE)[1]
    return re.split(r"optimal refinance level", after, maxsplit=1, flags=re.IGNORECASE)[0]


# ── the best plan of each category ───────────────────────────────────────────

_PLAIN = "No Refinance, no Readvanceable, no Stagger"
_PLAIN_IN_REPORTS = "No Refinance No No"


# These two use made-up results because of #702: the savers of ``_issue_819_household`` only
# show it between two savings plans that they declare, and ``compare-scenarios`` never tries
# the savings plans that a household declares.
@pytest.mark.parametrize("fails", ["unpaid", "short"])
def test_a_category_shows_the_plan_that_pays(made_up, fails):
    ran = made_up(_plan(900.0, fails), _plan(500.0))
    assert _screen_line(ran.printed, _PLAIN).split() == ["$", "500"]
    assert f"{_PLAIN_IN_REPORTS}: $500</div>" in ran.html


def test_a_category_follows_the_household_s_objective(made_up):
    ran = made_up(_plan(900.0, score=-900.0), _plan(500.0, score=-650.0),
                  objective=MIN_AFTER_TAX_ESTATE)
    score = format_score(-650.0)
    assert _screen_line(ran.printed, _PLAIN).split() == ["$", "500", "score", score]
    assert _section(ran.printed, "BEST PER CATEGORY").count(_BASIS) == 1
    assert f"{_PLAIN_IN_REPORTS}: $500 (score {score})</div>" in ran.html
    assert _categories(ran.html).count(_BASIS) == 1


@pytest.mark.parametrize("fails, warning", [
    ("unpaid", "obligations go unpaid"), ("short", "retirement spending runs short")])
def test_a_category_where_no_plan_pays_says_so_on_the_screen(made_up, fails, warning):
    ran = made_up(_plan(900.0, fails), _plan(500.0, deduct_later=True))
    assert _screen_line(ran.printed, _PLAIN).endswith(f"900  ⚠ {warning}")
    assert "⚠" not in _screen_line(ran.printed, "No Refinance, no Readvanceable, Stagger")


@pytest.mark.parametrize("fails", ["unpaid", "short"])
@pytest.mark.parametrize("where", [*_FORMATS, "json"])
def test_a_report_puts_a_category_that_fails_after_one_that_pays(made_up, where, fails):
    ran = made_up(_plan(900.0, fails), _plan(500.0, deduct_later=True),
                  _plan(700.0, fails, deduct_later=True))
    report = _report(ran, where)
    if where == "json":
        shown = [c["net_benefit"] for c in json.loads(report)["category_bests"]]
    else:
        shown = [float(n) for n in re.findall(r"\$ *(\d+)\b", _categories(report))]
    assert shown == [500.0, 900.0]


# ── the best plan of each retirement age ─────────────────────────────────────

def _ages(ran):
    """The row of each age, then the comparisons with the last one."""
    section = _section(ran.printed, "RETIREMENT-AGE COMPARISON")
    return (re.findall(r"^ +(\d\d)  \$ *([\d,]+)", section, flags=re.MULTILINE),
            re.findall(r"^  Retiring at .*$", section, flags=re.MULTILINE), section)


@pytest.mark.parametrize("fails", ["unpaid", "short"])
def test_a_retirement_age_shows_the_plan_that_pays(made_up, fails):
    rows, compared_with, _ = _ages(made_up(
        _plan(900.0, fails, retirement_age=60), _plan(500.0, retirement_age=60),
        _plan(600.0, retirement_age=65)))
    assert rows == [("60", "500"), ("65", "600")]
    assert compared_with == ["  Retiring at 60 vs 65: -$100 net benefit"]


@pytest.mark.parametrize("fails", ["unpaid", "short"])
@pytest.mark.parametrize("failing, said", [
    ((60,), "retiring at 60 " + _FAILS), ((65,), "retiring at 65 " + _FAILS),
    ((60, 65), "both run short or leave bills unpaid")])
def test_no_amount_compares_an_age_that_fails(made_up, failing, said, fails):
    _, compared_with, section = _ages(made_up(*(
        _plan(net, fails if age in failing else None, retirement_age=age)
        for age, net in ((60, 900.0), (65, 500.0)))))
    assert compared_with == [f"  Retiring at 60 vs 65: not compared, {said}"]
    assert section.count("⚠") == len(failing)


def test_the_ages_are_compared_by_the_household_s_objective(made_up):
    rows, compared_with, section = _ages(made_up(
        _plan(900.0, score=-900.0, retirement_age=60), _plan(500.0, score=-500.0, retirement_age=60),
        _plan(600.0, score=-650.0, retirement_age=65), objective=MIN_AFTER_TAX_ESTATE))
    assert rows == [("60", "500"), ("65", "600")]
    assert section.count(_BASIS) == 1
    assert format_score(-500.0) in section
    assert compared_with == ["  Retiring at 60 vs 65: +150.00 score"]


# ── the best plan of each RESP choice ────────────────────────────────────────

_EAP = {"resp_action": "eap", "resp_cash_out": 1_000}
_COLLAPSE = {"resp_action": "collapse", "resp_cash_out": 1_000}


def _resp(ran, where, choice):
    """The line of an RESP choice, on the screen or in a report."""
    if where == "screen":
        text = _section(ran.printed, "RESP CASH-OUT ANALYSIS")
    else:
        text = re.split(r"RESP Cash-Out Analysis", _report(ran, where), maxsplit=1)[1]
    row = {"EAP": "RESP → EAP", "Collapse": "RESP ↘ Collapse"}[choice]
    found = re.search(rf"{row}.*", text)
    assert found, f"no row for {row}"
    return found[0]


@pytest.mark.parametrize("fails", ["unpaid", "short"])
@pytest.mark.parametrize("choice, action", [("EAP", _EAP), ("Collapse", _COLLAPSE)])
@pytest.mark.parametrize("where", ["screen", *_FORMATS])
def test_an_resp_choice_that_pays_wins_over_keeping_a_plan_that_fails(
        made_up, where, choice, action, fails):
    line = _resp(made_up(_plan(900.0, fails), _plan(500.0, **action)), where, choice)
    assert f"{choice} wins" in line
    assert f"not compared, a plan {_FAILS}" in line
    assert "400" not in line


@pytest.mark.parametrize("where", ["screen", *_FORMATS])
def test_an_resp_choice_that_fails_loses_to_keeping_a_plan_that_pays(made_up, where):
    ran = made_up(_plan(500.0), _plan(900.0, "unpaid", **_EAP), _plan(600.0, "short", **_EAP))
    line = _resp(ran, where, "EAP")
    assert "Keep RESP" in line and "wins" not in line
    assert "600" in line and "900" not in line


@pytest.mark.parametrize("where", ["screen", *_FORMATS])
def test_an_resp_choice_is_compared_by_the_household_s_objective(made_up, where):
    ran = made_up(_plan(900.0, score=-900.0), _plan(500.0, score=-650.0, **_EAP),
                  objective=MIN_AFTER_TAX_ESTATE)
    line = _resp(ran, where, "EAP")
    assert "EAP wins" in line
    assert "+250.00" in line and format_score(-650.0) in line


def test_the_json_report_gives_no_difference_with_a_plan_that_fails(made_up):
    ran = made_up(_plan(900.0, "unpaid"), _plan(500.0, **_EAP), _plan(400.0, "short", **_COLLAPSE))
    row = json.loads(_report(ran, "json"))["resp_cashout"][0]
    assert (row["eap_diff"], row.get("eap_wins")) == (None, True)
    # Both of these fail, each in its own way, so neither wins.
    assert (row["collapse_diff"], row.get("collapse_wins", "absent")) == (None, None)


@pytest.mark.parametrize("fails", ["unpaid", "short"])
@pytest.mark.parametrize("choice, action", [("EAP", _EAP), ("Collapse", _COLLAPSE)])
@pytest.mark.parametrize("where", ["screen", *_FORMATS])
def test_no_resp_choice_wins_when_both_plans_fail(made_up, where, choice, action, fails):
    line = _resp(made_up(_plan(500.0, fails), _plan(900.0, fails, **action)), where, choice)
    assert "not compared, both run short or leave bills unpaid" in line
    assert "No winner" in line
    for other in ("wins", "✅", "❌", "Keep RESP", "tag-yes", "tag-no", "400"):
        assert other not in line
    if where == "html":
        assert 'tag-neutral">No winner<' in line


@pytest.mark.parametrize("fails", ["unpaid", "short"])
def test_the_json_report_names_no_winner_when_both_plans_fail(made_up, fails):
    """The EAP plan ranks above the one that keeps the RESP, and the collapse below it."""
    ran = made_up(_plan(500.0, fails), _plan(900.0, fails, **_EAP), _plan(400.0, fails, **_COLLAPSE))
    row = json.loads(_report(ran, "json"))["resp_cashout"][0]
    assert [row.get(key, "absent") for key in (
        "eap_diff", "eap_wins", "collapse_diff", "collapse_wins")] == [None] * 4


# ── which RESP choices have a row (#848) ─────────────────────────────────────

_RESP_ROWS = {"keep": "Keep RESP", "eap": "RESP → EAP", "collapse": "RESP ↘ Collapse"}


def _example_with_three_loans():
    """The shipped example over two years: an RESP, and a choice of three loans."""
    doc = minimal_example()
    decisions = doc["decisions"]
    decisions["horizon"]["until_age"] = 48
    decisions["income"] = []
    decisions["mortgage"]["renewal_options"] = []
    return doc


def _loan_title(plan):
    return ("No refinance" if plan["cash_out"] == 0 else
            f"Refinance of ${plan['cash_out']:,.0f} ({plan['ltv']:.0%} loan-to-value)")


def _first_plans(plans):
    """(loan, choice, net benefit) of the first plan for each loan and RESP choice. The choice
    is read at the end of the plan's name, where the command writes "RESP eap"."""
    first = {}
    for plan in plans:
        named = re.search(r"\| RESP (\w+)", plan["label"])
        choice = named[1] if named else "keep"
        first.setdefault((plan["cash_out"], list(_RESP_ROWS).index(choice)), plan)
    # Without three choices for each of several loans, the case shows nothing.
    assert len(first) == 3 * len({loan for loan, _ in first}) > 3
    return [(_loan_title(plan), list(_RESP_ROWS.values())[choice], f"{plan['net_benefit']:,.0f}")
            for (_, choice), plan in sorted(first.items(), key=lambda item: item[0])]


def test_the_screen_has_a_row_for_each_resp_choice_and_loan(compared):
    ran = compared(_example_with_three_loans())
    text = _section(ran.printed, "RESP CASH-OUT ANALYSIS").split("Scenario Comparison", 1)[1]
    rows, loan = [], None
    for line in text.splitlines():
        if title := re.fullmatch(r"  (\S.*):", line):
            loan = title[1]
        elif row := re.match(r"    (\S.*?): +\$ *(-?[\d,]+)", line):
            rows.append((loan, row[1], row[2]))
    assert rows == _first_plans(ran.plans)


def test_the_html_report_has_a_row_for_each_resp_choice_and_loan(compared):
    ran = compared(_example_with_three_loans())
    text = re.split(r"RESP Cash-Out Analysis", ran.html, maxsplit=1)[1].split("</table>")[0]
    rows = re.findall(r"<tr><td>([^<]*)</td><td>([^<]*)</td><td>\$(-?[\d,]+)</td>", text)
    assert rows == _first_plans(ran.plans)


@pytest.mark.parametrize("where", ["screen", *_FORMATS])
def test_a_plan_s_name_never_gives_its_resp_choice(made_up, where):
    ran = made_up(_plan(900.0), _plan(500.0, label="Collapse of EAP Inc.", **_EAP))
    assert "500" in _resp(ran, where, "EAP")
    text = ran.printed if where == "screen" else _report(ran, where)
    assert "RESP ↘ Collapse" not in text


@pytest.mark.parametrize("where", _FORMATS)
def test_a_report_has_no_resp_section_when_every_plan_keeps_it(made_up, where):
    assert "RESP Cash-Out Analysis" not in _report(made_up(_plan(900.0), _plan(500.0)), where)


def test_the_json_report_has_no_resp_rows_when_every_plan_keeps_it(made_up):
    ran = made_up(_plan(900.0), _plan(500.0))
    assert json.loads(_report(ran, "json"))["resp_cashout"] == []


def test_the_screen_stops_on_a_plan_that_cashes_the_resp_in_without_saying_how(made_up):
    """The error must come from the screen: the HTML report, written later, has its own."""
    with pytest.raises(MissingReportField) as raised:
        made_up(_plan(900.0), _plan(500.0, resp_action=None, resp_cash_out=1_000))
    assert (raised.value.report, raised.value.field) == ("compare-scenarios screen", "resp_action")


def test_the_screen_compares_resp_choices_that_pay_nothing_as_the_reports_do(made_up):
    """An RESP can have a balance while every choice pays $0, as when it only holds grants
    and the student's tax takes all of them."""
    ran = made_up(_plan(900.0), _plan(800.0, resp_action="eap"),
                  _plan(700.0, resp_action="collapse"))
    texts = {"screen": ran.printed, **{where: _report(ran, where) for where in _FORMATS}}
    shown = {where: "resp cash-out analysis" in text.lower() for where, text in texts.items()}
    assert shown == dict.fromkeys(texts, True)
    for where in texts:
        assert "800" in _resp(ran, where, "EAP")
        assert "700" in _resp(ran, where, "Collapse")
