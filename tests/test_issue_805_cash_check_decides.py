"""Issue #805: the yearly cash check decides whether retirement spending runs short.

The planned withdrawals come first in the year, before a property sale's money
arrives. What they don't cover was called "running out of money", even when the
cash check then paid every bill, and the ranking puts such a plan below all the
others. Every amount is invented: no growth, no inflation and no tax, so each one
can be worked out by hand.
"""

import copy
import json
import random
from pathlib import Path

import pytest

import simulate
from _example_doc import keep_only_a_tfsa, minimal_example
from countries.canada.adapter import CanadaAdapter
from countries.canada.rate_model import RatePath, RateStep
from countries.canada.strategies import STRATEGY_BALANCED
from decumulation import summarize_drawdown_shortfall
from input_contract import load_and_map
from liquidation_waterfall import summarize_solvency
from objective import MAX_NET_BENEFIT
from ranking import rank_results
from scenario_discovery import discover_anchors
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_golden_trajectory_581 import golden_household_config
from test_issue_1017_sm_unwind import _run_with_sm_sleeve, _sm_unwind_config
from test_tutorial_documents import DOCUMENTS
from trajectory_invariants import run_invariant
from year_result import YearResult

MODES = pytest.mark.parametrize('mode', ['yearly', 'monthly'])
SPENDING = 40_000


def rental(price, year=2026):
    """A rental sold at what it cost, so the sale costs no tax."""
    return {'id': 'rental', 'value_share': price, 'acb_share': price, 'secured_share': 0.0, 'net_equity': price,
            'sale': {'year': year, 'selling_costs': 0.0, 'owner_roles': {'primary': 1.0},
                     'designated_principal_residence_years': []}}


def loan(payment):
    """A personal loan that takes this much a year, without interest."""
    return {'id': 'loan', 'kind': 'personal_loan', 'balance': 10 * payment, 'rate': 0.0,
            'payment_monthly': payment / 12, 'amortization_years': 10}


def retiree(mode, tfsa, *, years=1, spending=SPENDING, **config):
    """One retired adult who lives on a TFSA. Without other money, what the TFSA
    can't pay stays unpaid."""
    person = {'role': 'primary', 'id': 'primary', 'gross_income': 0, 'birth_year': 1955, 'retirement_age': 65,
              'cpp_monthly_estimated': 0, 'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0, 'tfsa_balance': tfsa}
    results = FamilySimulation(SimulationConfig(**{**dict(
        projection_years=years, start_year=2026, investment_return=0.0, non_reg_yield_rate=0.0, inflation=0.0,
        salary_growth=0.0, house_value=0, mortgage_balance=0, mortgage_rate=0.05, amortization_years=25,
        margin_available=0, children=[], time_step=mode, savings_rate=0.0, living_costs=spending,
        family_members=[person], portfolio_data={'accounts': {'non_reg': {'balance': 0, 'cost_basis': 0}}},
        retirement_data={'spending_target': spending, 'oas_annual_max': 0.0}), **config})).run()
    return results, summarize_drawdown_shortfall(results)


def verdict(summary):
    """Whether it ran short, the first year, and the unpaid spending in all."""
    return summary['exhausted'], summary['first_shortfall_year'], round(summary['total_unmet'], 2)


PAID = (False, None, 0.0)

# --- other money pays what the TFSA can't: 40,000 - 15,000 = 25,000 ---

OTHER_MONEY = {
    'a sale': dict(properties=[rental(200_000)]),
    'a dated gift': dict(cash_flows=[{'year': 2026, 'amount': 25_000}]),
    'a line of credit': dict(credit_facility_limit=25_000, credit_facility_rate=0.0),
    # Seven and a half months of spending.
    'the emergency reserve': dict(
        emergency_reserve_target_months=7.5, emergency_reserve_rate=0.0, emergency_reserve_instrument='cash',
        emergency_reserve_held_in=None),
}


@MODES
@pytest.mark.parametrize('money', OTHER_MONEY)
def test_a_year_that_other_money_pays_is_not_short(mode, money):
    results, summary = retiree(mode, 15_000, **OTHER_MONEY[money])
    assert not results[0].ruined
    assert verdict(summary) == PAID


@MODES
def test_a_sale_that_pays_part_leaves_the_rest_unpaid(mode):
    _, summary = retiree(mode, 15_000, properties=[rental(10_000)])
    assert verdict(summary) == (True, 1, 15_000)


@MODES
def test_the_year_of_a_sale_does_not_change_the_verdict(mode):
    """Sold a year before the money is needed, or the same year."""
    early, same = (retiree(mode, 60_000, years=3, properties=[rental(200_000, year)])[1] for year in (2026, 2027))
    assert verdict(early) == verdict(same) == PAID


# --- a household that really runs out ---


@MODES
def test_a_household_that_runs_out_is_short_from_the_same_year(mode):
    """100,000 pays two years and half of the third. It stops at the fourth, because a
    year without income brings a GIS in the next one."""
    results, summary = retiree(mode, 100_000, years=4)
    assert [r.ruined for r in results] == [False, False, True, True]
    assert verdict(summary) == (True, 3, 60_000)
    assert summary['first_shortfall_gap'] == pytest.approx(20_000)


@MODES
def test_credit_moves_the_year_the_money_runs_out(mode):
    """30,000 of credit pays the 20,000 of the third year, then 10,000 of the fourth."""
    _, summary = retiree(mode, 100_000, years=4, credit_facility_limit=30_000, credit_facility_rate=0.0)
    assert verdict(summary) == (True, 4, 30_000)
    assert summary['first_shortfall_gap'] == pytest.approx(30_000)


# --- spending and debts ---


@MODES
def test_an_unpaid_debt_alone_is_not_unpaid_spending(mode):
    results, summary = retiree(mode, 40_000, consumer_loans=[loan(6_000)])
    assert summarize_solvency(results)['uncovered_shortfall'] == pytest.approx(6_000)
    assert verdict(summary) == PAID


@MODES
def test_when_something_stays_unpaid_spending_counts_first(mode):
    """On purpose. The sale brings the 25,000 that spending lacks, and a loan payment
    of 25,000 is due. Nobody can say which of the two it paid, so the plan is marked."""
    results, summary = retiree(mode, 15_000, properties=[rental(25_000)], consumer_loans=[loan(25_000)])
    assert summarize_solvency(results)['uncovered_shortfall'] == pytest.approx(25_000)
    assert verdict(summary) == (True, 1, 25_000)


# --- what paid ---


@MODES
@pytest.mark.parametrize('money, drawn, sold', [
    ('a sale', {'non_reg': 25_000}, 200_000),
    ('a line of credit', {'revolving_credit': 25_000}, 0), ('the emergency reserve', {'emergency_reserve': 25_000}, 0)])
def test_the_summary_names_what_paid(mode, money, drawn, sold):
    _, summary = retiree(mode, 15_000, **OTHER_MONEY[money])
    (year,) = summary['paid_otherwise']
    assert (year['year'], year['gap'], year['paid']) == (1, pytest.approx(25_000), pytest.approx(25_000))
    assert year['drawn'] == pytest.approx(drawn)
    assert year['property_sale'] == pytest.approx(sold)


@MODES
@pytest.mark.parametrize('money', [{}, OTHER_MONEY['a dated gift']], ids=['no other money', 'a dated gift'])
def test_nothing_else_paid(mode, money):
    """A gift isn't in the list: the withdrawals already count it, so they leave no gap."""
    assert retiree(mode, 15_000, **money)[1]['paid_otherwise'] == []


@MODES
@pytest.mark.parametrize('household, gap_paid, drawn, sold', [
    # The line comes before the investments, so the sale paid nothing.
    (dict(properties=[rental(200_000)], credit_facility_limit=25_000), 25_000, {'revolving_credit': 25_000}, 0),
    (dict(properties=[rental(200_000)], credit_facility_limit=10_000), 25_000,
     {'revolving_credit': 10_000, 'non_reg': 15_000}, 200_000),
    # 31,000 of investments also pays a loan of 6,000.
    (dict(properties=[rental(200_000)], consumer_loans=[loan(6_000)]), 25_000, {'non_reg': 31_000}, 200_000),
    (dict(properties=[rental(10_000)]), 10_000, {'non_reg': 10_000}, 10_000),
], ids=['credit before a sale', 'credit and a sale', 'a debt as well', 'part of the gap'])
def test_the_summary_tells_the_money_apart(mode, household, gap_paid, drawn, sold):
    _, summary = retiree(mode, 15_000, **{'credit_facility_rate': 0.0, **household})
    (year,) = summary['paid_otherwise']
    assert (year['gap'], year['paid']) == (pytest.approx(25_000), pytest.approx(gap_paid))
    assert year['drawn'] == pytest.approx(drawn)
    assert year['property_sale'] == pytest.approx(sold)


@MODES
def test_savings_outside_the_withdrawal_order_leave_no_gap(mode):
    """The 25,000 of investments can pay the gap, so the withdrawals record none, and an
    unpaid loan is the only thing missing. Marked as ruined, not as unpaid spending."""
    results, summary = retiree(
        mode, 15_000, consumer_loans=[loan(25_000)],
        portfolio_data={'accounts': {'non_reg': {'balance': 25_000, 'cost_basis': 25_000}}},
        retirement_data={'spending_target': SPENDING, 'oas_annual_max': 0.0, 'drawdown_order': ['tfsa']})
    assert results[0].ruined
    assert verdict(summary) == PAID


def test_a_borrowed_portfolio_that_pays_everything_leaves_no_rounding():
    """The sale's price comes from a search, so it can miss its target by a hair. With
    another bill unpaid, that hair must not mark the plan."""
    config, *sleeve = _sm_unwind_config()
    start = config['assumptions']['start_year']
    config['cash_flows'] = [{'year': start + r.year - 1, 'amount': -20_000}
                            for r in _run_with_sm_sleeve(*_sm_unwind_config()) if r.sm_unwind_net_delivered > 1]
    paid = [r for r in _run_with_sm_sleeve(config, *sleeve)
            if r.sm_unwind_net_delivered > 1 and r.drawdown_net_target - r.drawdown_net_delivered <= 1]
    assert sum(r.ruined for r in paid) > 3, 'non-vacuity'
    assert [r.spending_unpaid for r in paid if r.spending_unpaid] == []


@pytest.mark.parametrize('gap, short, covered, unpaid, wrong', [
    (30_000, 50_000, 40_000, 10_000, 0), (30_000, 50_000, 0, 30_000, 50_000), (30_000, 50_000, 50_000, 0, 30_000)])
def test_the_yearly_check_on_results_catches_a_wrong_amount(gap, short, covered, unpaid, wrong):
    def violations(amount):
        return run_invariant('spending_unpaid_matches_the_check', [YearResult(
            year=1, drawdown_shortfall=gap, solvency_shortfall=short, solvency_covered=covered,
            spending_unpaid=amount)], {})
    assert violations(unpaid) == []
    assert len(violations(wrong)) == 1


def test_a_borrowed_portfolio_sold_for_spending_lowers_the_gap():
    """It is sold after the planned withdrawals, so the gap was recorded before it paid."""
    results = _run_with_sm_sleeve(*_sm_unwind_config())
    paid = [r for r in results if r.sm_unwind_net_delivered > 1 and r.drawdown_net_target - r.drawdown_net_delivered <= 1]
    assert paid
    assert [r.year for r in paid if r.drawdown_shortfall > 1] == []
    assert run_invariant('drawdown_shortfall_surfaced', results, {}) == []


# --- the ranking ---


def couple_with_a_rental(sold_in):
    """A retired couple with 70,000 in a TFSA, a home and a rental of 200,000. They
    may borrow 100,000 on the home."""
    doc = minimal_example()
    properties, mortgage = copy.deepcopy(doc['properties']), doc['liabilities'][0]
    keep_only_a_tfsa(doc, 70_000)
    for person, born in zip(doc['people'], ('1956-03-14', '1956-09-02')):
        person['birth_date'] = person['residency']['since'] = born
        person['incomes'] = []
    mortgage['balance']['amount'] = 10_000
    mortgage['amortization'] = {'years': 18, 'payment_monthly': 70}
    home = {**properties[0], 'sale': None}
    doc['liabilities'] = [mortgage]
    doc['properties'] = [home, {
        **copy.deepcopy(home), 'id': 'rental_a', 'kind': 'rental', 'acb': 200_000,
        'value': {'amount': 200_000, 'as_of': home['value']['as_of']},
        'designated_principal_residence_years': [], 'sale': {'year': sold_in, 'selling_costs': 0}}]
    doc['cash_flows'] = []
    doc['household_budget'] = {'annual_living_costs': 60_000}
    doc['assumptions'].update(salary_growth=0.0, inflation=0.0, return_model={'type': 'fixed', 'rate': 0.0})
    doc['assumptions']['retirement']['spending_target'] = 60_000
    decisions = doc['decisions']
    decisions['horizon']['until_age'] = 74
    decisions['retirement_age'] = [{'person': p['id'], 'candidate_ages': [65]} for p in doc['people'][:2]]
    decisions['income'] = []
    decisions['mortgage'] = {'renewal_options': [], 'refinance_options': [
        {'id': 'no_refi', 'label': 'No refinance', 'cash_out': 0, 'amortization_years': 18},
        {'id': 'refi', 'label': 'Refinance', 'cash_out': 100_000, 'amortization_years': 25}]}
    return doc


@pytest.mark.parametrize('sold_in', [2026, 2027])
def test_the_year_of_a_sale_does_not_change_the_advice(sold_in, tmp_path):
    """Every bill is paid in every plan, so the best net benefit comes first."""
    path = tmp_path / 'couple.json'
    path.write_text(json.dumps(couple_with_a_rental(sold_in)))
    cfg = load_and_map(str(path))
    rows = [simulate.evaluate_overlay(cfg, plan['overlay'], plan['strategy_alloc'])
            for plan in simulate.build_all_overlays(cfg, discover_anchors(cfg))]
    assert {row['cash_out'] for row in rows} == {0, 100_000}
    assert not any(row['ruined'] for row in rows)
    ranked = rank_results(rows, MAX_NET_BENEFIT).rows
    assert ranked[0].result['cash_out'] == 0
    assert ranked[0].score == max(row.score for row in ranked)


# --- no plan becomes marked ---


def gaps(results):
    """The years with a gap in the planned withdrawals: what marked a plan before #805."""
    return [r.year for r in results if r.drawdown_shortfall > 0]


def assert_only_loses_marks(results):
    """A year is marked when it has a gap and something stayed unpaid, and only then."""
    summary, short = summarize_drawdown_shortfall(results), gaps(results)
    assert [r.year for r in results if r.spending_unpaid > 0] == [r.year for r in results if r.ruined and r.year in short]
    assert run_invariant('spending_unpaid_matches_the_check', results, {}) == []
    if summary['exhausted']:
        assert short and short[0] <= summary['first_shortfall_year']
        assert summary['shortfall_years'] <= len(short)
    assert summary['total_unmet'] <= sum(r.drawdown_shortfall for r in results) + 0.01
    return bool(short), summary['exhausted']


def random_household(seed):
    """A retired couple or a single person, with any mix of the money and bills that
    the check sees. Amounts are round thousands. From seed 600, some have a LIF or
    savings outside their withdrawal order."""
    draw = random.Random(seed)

    def thousands(chance, most):
        return 1_000 * draw.randint(1, most) if draw.random() < chance else 0

    def adult(role):
        return {'role': role, 'id': role, 'gross_income': 0, 'birth_year': draw.randint(1948, 1961),
                'retirement_age': 65, 'cpp_monthly_estimated': draw.choice([0, 500, 1_000]),
                'pension_income_annual': thousands(0.3, 30), 'rrsp_room_accumulated': 0, 'tfsa_room_accumulated': 0,
                'rrsp_balance': thousands(0.6, 200), 'tfsa_balance': thousands(0.5, 80)}

    years, spending, savings = 6, 1_000 * draw.randint(25, 80), thousands(0.5, 150)
    price, credit = thousands(0.6, 250), thousands(0.7, 60)
    config = dict(
        projection_years=years, start_year=2026, investment_return=draw.choice([0.0, 0.03]), non_reg_yield_rate=0.0,
        inflation=draw.choice([0.0, 0.02]), salary_growth=0.0, house_value=0, mortgage_balance=0, mortgage_rate=0.05,
        amortization_years=25, margin_available=0, children=[], time_step=draw.choice(['yearly', 'monthly']),
        savings_rate=0.0, living_costs=spending,
        family_members=[adult(role) for role in ('primary', 'spouse')[:draw.randint(1, 2)]],
        portfolio_data={'accounts': {'non_reg': {'balance': savings, 'cost_basis': savings * draw.choice([0.4, 1.0])}}},
        retirement_data={'spending_target': spending, 'oas_annual_max': draw.choice([0.0, 8_908.0])},
        properties=[rental(price, 2026 + draw.randrange(years))] if price else [],
        cash_flows=[{'year': 2026 + draw.randrange(years), 'amount': draw.choice([1, 1, -1]) * 1_000 * draw.randint(1, 60)}
                    for _ in range(draw.randint(0, 2))],
        consumer_loans=[loan(1_200 * draw.randint(1, 15))] if draw.random() < 0.3 else [])
    if credit:
        config.update(credit_facility_limit=credit, credit_facility_rate=draw.choice([0.0, 0.07]))
    if draw.random() < 0.5:
        config.update(emergency_reserve_target_months=draw.randint(1, 9), emergency_reserve_rate=0.0,
                      emergency_reserve_instrument='cash', emergency_reserve_held_in=None)
    if seed >= 600:
        born, law = config['family_members'][0]['birth_year'], draw.choice(['federal', 'quebec'])
        config['retirement_data']['drawdown_order'] = draw.choice([['tfsa'], ['rrsp'], ['non_reg', 'tfsa']])
        config['lira_data'] = {
            'balance': 1_000 * draw.randint(5, 150), 'birth_year': born, 'jurisdiction': law, 'reference_rate': 0.06,
            'conversion_year': 2025 if law == 'quebec' else born + 71}
    return config


def test_no_random_household_becomes_marked():
    seen = [assert_only_loses_marks(FamilySimulation(SimulationConfig(**random_household(seed))).run())
            for seed in range(800)]
    # The sample means something only if it has many of each kind.
    assert seen.count((False, False)) > 30, 'never marked'
    assert seen.count((True, True)) > 30, 'marked before and now'
    assert seen.count((True, False)) > 30, 'a mark that goes away'


EXAMPLES = Path(__file__).resolve().parent.parent / 'examples' / 'lifedraft'
SHIPPED = [pytest.param(json.loads((folder / 'input.json').read_text(encoding='utf-8')), id=folder.name)
           for folder in sorted(EXAMPLES.iterdir()) if (folder / 'input.json').is_file()] + DOCUMENTS


@pytest.mark.parametrize('document', SHIPPED)
def test_no_shipped_household_becomes_marked(document, tmp_path):
    path = tmp_path / 'document.json'
    path.write_text(json.dumps(document), encoding='utf-8')
    config = SimulationConfig.from_dict(load_and_map(str(path)))
    simulation = FamilySimulation(config, adapter=CanadaAdapter(config), rate_path=RatePath(
        'flat', [RateStep(0.05, 0, 600)], 'fixed'), strategy=STRATEGY_BALANCED)
    assert_only_loses_marks(simulation.run())


def test_the_golden_household_does_not_become_marked():
    config = SimulationConfig.from_dict(golden_household_config())
    assert_only_loses_marks(FamilySimulation(config, adapter=CanadaAdapter(config)).run())
