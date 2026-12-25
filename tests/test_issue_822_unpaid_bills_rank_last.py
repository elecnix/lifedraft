"""Issue #822: ``compare-scenarios`` puts a plan that leaves bills unpaid below
the ones that pay, on the invented household of issue #819.

Without a refinance, that household leaves 21,995.59 of a loan unpaid and has
the better score. With one, it pays everything.
"""
import contextlib
import html
import io
import json
import re
import sys
from types import SimpleNamespace

import pytest

import output_paths
import simulate
from _issue_819_household import couple_with_an_unpaid_loan


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    """What the command prints and exports for this household."""
    out = tmp_path_factory.mktemp("unpaid")
    source = out / "input.json"
    source.write_text(json.dumps(couple_with_an_unpaid_loan()), encoding="utf-8")
    printed = io.StringIO()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "argv", [
            "compare-scenarios", "--input", str(source), "--json", str(out / "r.json"),
            "--html", str(out / "r.html")])
        patch.setattr(output_paths, "CACHE_DIR", str(out))
        patch.setattr(simulate, "run_monte_carlo", lambda *plans, **options: [])
        with contextlib.redirect_stdout(printed):
            simulate.main()
    return SimpleNamespace(
        printed=printed.getvalue(),
        plans=json.loads((out / "r.json").read_text(encoding="utf-8"))["results"],
        html=(out / "r.html").read_text(encoding="utf-8"))


def _best(run, cash_out):
    return next(p for p in run.plans if p["cash_out"] == cash_out)


def _first_printed(run):
    table = run.printed.split("SIMULATE — ALL COMBINATIONS", 1)[1]
    return next(line for line in table.splitlines() if re.match(r"\s+1 ", line))


def test_each_choice_keeps_its_score_and_its_unpaid_bills(run):
    """The rule moves plans. It doesn't change what they are worth.

    The second score holds from #790 on, which taxes both RRSPs on the
    survivor's return. Before it, the score was 1,718.85 higher.
    """
    unpaid, paid = _best(run, 0), _best(run, 100_000)
    assert unpaid["objective_score"] == pytest.approx(-9_630.86, abs=0.01)
    assert paid["objective_score"] == pytest.approx(-51_946.55, abs=0.01)
    assert (unpaid["ruined"], unpaid["exhausted"], paid["ruined"]) == (True, False, False)
    assert unpaid["solvency"]["uncovered_shortfall"] == pytest.approx(21_995.59, abs=0.01)
    assert paid["solvency"]["uncovered_shortfall"] == 0


def test_the_plan_that_pays_everything_is_printed_first(run):
    paid = _best(run, 100_000)
    assert paid["label"][:54] in _first_printed(run)
    assert _best(run, 0)["label"][:54] not in _first_printed(run)
    assert "The plan ranked first leaves obligations unpaid" not in run.printed


def test_the_html_report_puts_the_same_plan_first(run):
    label = html.unescape(re.search(r'id="yby-label">([^<]*)<', run.html).group(1))
    assert label[:54] in _first_printed(run)
    assert label == _best(run, 100_000)["label"]


def test_the_html_report_lists_the_category_that_pays_first(run):
    """Its categories used to follow net benefit, which put the unpaid loan's plan first."""
    unpaid, paid = _best(run, 0), _best(run, 100_000)
    after = re.split("best per category", run.html, maxsplit=1, flags=re.IGNORECASE)[1]
    categories = re.findall(r'<div class="bar-label">([^<]*): \$(-?[\d,]+)</div>', after)
    name, amount = categories[0]
    assert (name[:20], amount) == ("Fill Registered Room", f"{paid['net_benefit']:,.0f}")
    assert f"{unpaid['net_benefit']:,.0f}" in [
        amount for name, amount in categories[1:] if name.startswith("No Refinance")]


def test_the_category_of_the_unpaid_plan_has_its_warning(run):
    plan = _best(run, 0)
    category = (f"No Refinance, {'' if plan['use_readvanceable'] else 'no '}Readvanceable, "
                f"{'' if plan['deduct_later'] else 'no '}Stagger")
    section = run.printed.split("BEST PER CATEGORY", 1)[1]
    line = re.search(rf"^  {category} *: .*$", section, flags=re.MULTILINE)[0]
    assert re.search(rf"\$ *{plan['net_benefit']:,.0f}\b", line)
    assert line.endswith("⚠ obligations go unpaid")
