"""Issue #887: an RESP that lost money pays out what it holds, not what was paid into it.

The plan used to pay back every recorded contribution and grant. One that opened at zero still
gave the household tens of thousands of dollars.
"""

import copy
import html
import json
import os
import re
import sys

import pytest

import input_contract
import model_fidelity
import optimize
import output_paths
import simulate
from countries.canada.adapter import CanadaAdapter
from countries.canada.resp_rules import RESPCalculator
from objective import MAX_NET_BENEFIT
from output_plugins import _resp_cashout_comparison
from ranking import rank_results
from rules_registered_plans import summarize_resp_loss, worst_resp_loss
from scenario_overlay import ScenarioOverlay
from simulation import FamilySimulation
from simulation_config import SimulationConfig

EXAMPLE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       'examples', 'lifedraft', 'minimal-two-adult', 'input.json')
CONTRIBUTIONS = 32_000.0
FEDERAL, QUEBEC = 6_400.0, 3_200.0


STUDENTS, YOUNGER = ('2008-04-22', '2008-01-09'), ('2011-04-22', '2011-01-09')


def household(opening, studies=True, rate=0.0, births=STUDENTS):
    """The example, saving nothing, with another opening value for its RESP."""
    with open(EXAMPLE, encoding='utf-8') as f:
        doc = json.load(f)
    plan = next(account for account in doc['accounts'] if account['kind'] == 'resp')
    assert plan['resp']['contributions_total'] == CONTRIBUTIONS
    assert (plan['resp']['cesg_received'], plan['resp']['qesi_received']) == (FEDERAL, QUEBEC)
    plan['balance']['amount'] = opening
    for child, born in zip(('ca', 'cb'), births):
        person = next(person for person in doc['people'] if person['id'] == child)
        person['birth_date'] = born
        person.pop('study_periods', None)  # study from 18 to 21, the document's assumption
    doc['cash_flows'] = []  # part of the example's bonus would go into the plan
    doc['assumptions'].update(savings_rate=0, return_model={'type': 'fixed', 'rate': rate})
    doc['assumptions']['resp']['used_for_education'] = studies
    return input_contract.to_internal_config(doc)


def run(internal):
    cfg = SimulationConfig.from_dict(copy.deepcopy(internal))
    return FamilySimulation(cfg, adapter=CanadaAdapter(cfg)).run()


def paid(results, field):
    return sum(getattr(row, field) for row in results)


# opening value, contributions still held, grants still held
LOSSES = [(32_000, 22_400, 9_600), (20_000, 10_400, 9_600), (9_600, 0, 9_600), (5_000, 0, 5_000),
          (0, 0, 0)]


@pytest.mark.parametrize('opening, contributions, grants', LOSSES)
def test_a_student_receives_what_the_plan_holds(opening, contributions, grants):
    results = run(household(opening))
    assert paid(results, 'resp_pse_paid') == pytest.approx(contributions, abs=0.01)
    assert paid(results, 'resp_eap_paid') == pytest.approx(grants, abs=0.01)


@pytest.mark.parametrize('opening, contributions, grants', LOSSES)
def test_an_unused_plan_gives_back_the_contributions_it_still_holds(opening, contributions, grants):
    results = run(household(opening, studies=False))
    assert paid(results, 'resp_pse_paid') == pytest.approx(contributions, abs=0.01)
    assert paid(results, 'resp_aip_tax') == paid(results, 'resp_aip_rrsp_transfer') == 0.0


@pytest.mark.parametrize('studies', [True, False])
@pytest.mark.parametrize('opening', [opening for opening, _, _ in LOSSES] + [41_600, 60_000])
def test_no_year_pays_more_than_the_plan_held(opening, studies):
    held = opening
    for row in run(household(opening, studies)):
        assert row.resp_pse_paid + row.resp_eap_paid <= held + 0.01
        assert row.resp_balance <= held - row.resp_pse_paid - row.resp_eap_paid + 0.01
        held = row.resp_balance
    assert held == pytest.approx(0.0, abs=0.01)


@pytest.mark.parametrize('studies', [True, False])
@pytest.mark.parametrize('opening, contributions, grants', LOSSES)
def test_the_loss_is_named_in_the_year_the_plan_ends(opening, contributions, grants, studies):
    results = run(household(opening, studies))
    ends = 3 if studies else 0
    for row in results[:ends] + results[ends + 1:]:
        assert row.resp_contributions_lost == row.resp_grants_lost == 0.0
    assert results[ends].resp_contributions_lost == pytest.approx(
        CONTRIBUTIONS - contributions, abs=0.01)
    assert results[ends].resp_grants_lost == pytest.approx(FEDERAL + QUEBEC - grants, abs=0.01)


@pytest.mark.parametrize('studies', [True, False])
def test_a_plan_that_recovers_gives_all_its_contributions_back_tax_free(studies):
    """32,000 grows at 8% for four years, to 43,535.65, before either child is 18."""
    results = run(household(32_000, studies, rate=0.08, births=YOUNGER))
    assert paid(results, 'resp_pse_paid') == pytest.approx(CONTRIBUTIONS, abs=0.01)
    assert paid(results, 'resp_contributions_lost') == paid(results, 'resp_grants_lost') == 0.0


@pytest.mark.parametrize('studies', [True, False])
def test_two_children_with_different_study_years_never_take_more_than_the_pot(studies):
    """Each child has half of the plan, so each half carries half of the loss."""
    results = run(household(20_000, studies, births=('2008-04-22', '2011-01-09')))
    ends = (3, 6) if studies else (0, 3)
    lost = {i: row.resp_contributions_lost for i, row in enumerate(results)
            if row.resp_contributions_lost}
    assert lost == pytest.approx({ends[0]: 10_800.0, ends[1]: 10_800.0}, abs=0.01)
    assert paid(results, 'resp_pse_paid') == pytest.approx(10_400.0, abs=0.01)


def test_a_payment_above_the_balance_stops_the_run(monkeypatch):
    """The fault is planted in the schedule that ``apply_resp`` calls: five times the payment."""
    from countries.canada import resp_rules
    schedule = resp_rules.resp_annual_withdrawal

    def too_much(*parts, eap_limit):
        return {name: 5 * amount for name, amount in schedule(*parts, eap_limit=None).items()}

    monkeypatch.setattr(resp_rules, 'resp_annual_withdrawal', too_much)
    monkeypatch.setattr(resp_rules, 'assert_eap_within_limit', lambda *args, **kwargs: None)
    with pytest.raises(ValueError, match=r'The RESP of child 0 paid out .* more than it held'):
        run(household(60_000))


# ── Cashing the plan out at the start ─────────────────────────────────────

@pytest.mark.parametrize('opening, contributions, grants', LOSSES[:-1])
def test_a_plan_cashed_out_at_the_start_returns_what_it_holds(opening, contributions, grants):
    internal = household(opening)
    unused = RESPCalculator().resp_collapse_proceeds(internal, 0.40)
    assert unused['net_proceeds'] == unused['contributions_returned'] == contributions
    assert unused['grant_clawback'] == grants
    student = RESPCalculator().resp_eap_proceeds(internal)
    assert student['contributions_returned'] == contributions
    assert student['earnings_taxed'] == grants


def test_the_comparison_in_the_reports_shows_what_the_plan_holds():
    row, = _resp_cashout_comparison(
        [{'label': 'Keep', 'cash_out': 0, 'net_benefit': 1.0}], household(20_000))
    assert (row['contributions'], row['grant_clawback'], row['earnings']) == (10_400, 9_600, 0)


# ── The line in the report ────────────────────────────────────────────────

def test_the_report_names_the_loss(tmp_path, monkeypatch):
    with open(EXAMPLE, encoding='utf-8') as f:
        doc = json.load(f)
    next(a for a in doc['accounts'] if a['kind'] == 'resp')['balance']['amount'] = 5_000
    document, report = tmp_path / 'input.json', tmp_path / 'report.txt'
    document.write_text(json.dumps(doc), encoding='utf-8')
    monkeypatch.setattr(output_paths, 'CACHE_DIR', str(tmp_path / 'cache'))
    monkeypatch.setattr(sys, 'argv', ['optimize.py', '--input', str(document),
                                      '--txt', str(report)])
    optimize.main()
    lines = re.findall(r"(\d{4}): \$([\d,]+) of the RESP's contributions and \$[\d,]+ of its "
                       "grants were lost by its investments", report.read_text(encoding='utf-8'))
    # The older child's declared studies end in 2026. The younger one is 18 in 2031.
    assert [year for year, _ in lines] == ['2026', '2034']
    assert all(amount != '0' for _, amount in lines)


@pytest.mark.parametrize('opening, years', [(5_000, ['2029']), (60_000, [])])
def test_the_html_report_of_simulate_names_the_loss_of_the_first_plan(tmp_path, opening, years):
    internal = household(opening)
    row = simulate.evaluate_overlay(internal, ScenarioOverlay(label='Keep', ltv=0.80))
    page = tmp_path / 'report.html'
    simulate.export_html(rank_results([row], MAX_NET_BENEFIT), internal, str(page))
    assert re.findall(r"(\d{4}): \$32,000 of the RESP's contributions and \$4,600 of its grants "
                      "were lost by its investments",
                      html.unescape(page.read_text(encoding='utf-8'))) == years


def test_a_plan_without_a_loss_adds_no_line():
    internal = household(60_000)
    found = summarize_resp_loss(run(internal), 2026)
    assert found == [] == worst_resp_loss([found]) == worst_resp_loss([])
    internal['assumptions']['resp_loss'] = found
    assert 'resp_paid_out_with_a_loss' not in {
        caveat.id for caveat in model_fidelity.active_approximations(internal)}


def test_the_plan_that_loses_the_most_is_the_one_reported():
    small, large = (summarize_resp_loss(run(household(opening)), 2026)
                    for opening in (32_000, 5_000))
    assert small == [{'year': 2029, 'contributions': pytest.approx(9_600.0), 'grants': 0.0}]
    assert worst_resp_loss([small, large, []]) == large
