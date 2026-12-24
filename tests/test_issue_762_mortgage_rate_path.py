"""Issue #762: the mortgage pays the rates the household declared for later.

The signed rate applies while the contract fixes it: one year for a variable
mortgage, until ``renewal_date`` for a fixed one. Then the declared path applies.
The amounts are worked out here from the ordinary annuity formula. Every figure
is invented.
"""

import copy

import pytest

import contract_errors
import input_contract
import model_fidelity
import voi
from countries.canada.strategies import STRATEGY_BALANCED
from optimize import apply_anchor_preset, discover_rate_anchors, explore
from output_plugins import HtmlReport
from scenario_discovery import discover_anchors
from simulate import build_all_overlays, evaluate_overlay
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_input_contract import _load_example, _two_generation_subset

BALANCE, YEARS, SIGNED = 300_000, 20, 0.05
START = 2026
modes = pytest.mark.parametrize('mode', ['yearly', 'monthly'])


def document(path, *, rate_type='variable', rate=SIGNED, renewal='2028-09-01',
             mode='yearly', renewals=(), line=None):
    doc = _two_generation_subset(_load_example())
    for liability in doc['liabilities']:
        if liability['kind'] == 'mortgage':
            liability.update(rate=rate, rate_type=rate_type, renewal_date=renewal,
                             term_start_date='2023-09-01')
            liability['balance']['amount'] = BALANCE
            liability['amortization']['years'] = YEARS
            liability.pop('prepayment_privileges', None)
    doc['assumptions']['rate_paths']['mortgage'] = path
    if line is not None:
        doc['assumptions']['rate_paths']['heloc'] = line
    doc['assumptions']['time_step'] = mode
    doc['decisions']['mortgage']['refinance_options'] = []
    doc['decisions']['mortgage']['renewal_options'] = list(renewals)
    doc['decisions']['horizon']['until_age'] = 56
    return doc


def rates(*values):
    return {'type': 'variable', 'path': list(values)}


def load(doc):
    return input_contract.to_internal_config(copy.deepcopy(doc))


def simulate(cfg):
    return FamilySimulation(SimulationConfig.from_dict(copy.deepcopy(cfg)))


def interest(cfg, years=5):
    return [year.mortgage_interest for year in simulate(cfg).run()[:years]]


def by_hand(rate_of_month, years=5):
    """Interest per year. The payment is set again each time the rate changes."""
    owed, rate, totals = float(BALANCE), None, []
    for month in range(years * 12):
        if month % 12 == 0:
            totals.append(0.0)
        if rate_of_month(month) != rate:
            rate = rate_of_month(month)
            i, left = rate / 12, YEARS * 12 - month
            payment = owed * i / (1 - (1 + i) ** -left)
        totals[-1] += owed * rate / 12
        owed -= payment - owed * rate / 12
    return pytest.approx(totals, abs=0.01)


@modes
def test_a_variable_mortgage_pays_the_list_from_the_second_year(mode):
    paid = interest(load(document(rates(0.05, 0.12), mode=mode)))
    assert paid == by_hand(lambda month: 0.05 if month < 12 else 0.12)


@modes
def test_a_fixed_mortgage_keeps_its_rate_until_its_renewal(mode):
    """Renewed on 1 September 2028: the 33rd month. The list says 12% before."""
    doc = document(rates(0.05, 0.12, 0.08, 0.07), rate_type='fixed', mode=mode)
    assert interest(load(doc)) == by_hand(
        lambda month: 0.05 if month < 32 else 0.08 if month < 36 else 0.07)


@modes
def test_one_declared_rate_applies_after_the_signed_one(mode):
    path = {'type': 'fixed', 'rate': 0.07}
    assert interest(load(document(path, mode=mode))) == by_hand(
        lambda month: 0.05 if month < 12 else 0.07)
    assert interest(load(document(path, rate_type='fixed', mode=mode))) == by_hand(
        lambda month: 0.05 if month < 32 else 0.07)


@modes
def test_regression_a_flat_path_changes_nothing(mode):
    flat = interest(load(document(rates(0.05, 0.05, 0.05), mode=mode)))
    assert flat == by_hand(lambda month: 0.05)
    assert flat == interest(load(document(rates(0.05), mode=mode)))


def test_a_mortgage_renewed_before_the_document_keeps_its_rate_for_one_year():
    doc = document(rates(0.05, 0.12), rate_type='fixed', renewal='2026-01-01')
    assert interest(load(doc)) == by_hand(lambda month: 0.05 if month < 12 else 0.12)


def test_a_list_that_starts_at_another_rate_is_refused():
    with pytest.raises(contract_errors.ContractAdaptationError) as refused:
        load(document(rates(0.045, 0.05)))
    assert '5.00%' in str(refused.value) and '4.50%' in str(refused.value)


def test_a_fixed_mortgage_accepts_a_list_that_starts_elsewhere():
    """Its renewal is a new contract, so today's rate isn't in the list."""
    cfg = load(document(rates(0.045, 0.045, 0.06), rate_type='fixed'))
    assert interest(cfg) == by_hand(lambda month: 0.05 if month < 32 else 0.06)


def test_two_tranches_each_keep_their_own_contract():
    doc = document(rates(0.06, 0.08))
    second = copy.deepcopy(next(
        li for li in doc['liabilities'] if li['kind'] == 'mortgage'))
    first = next(li for li in doc['liabilities'] if li['kind'] == 'mortgage')
    first['balance']['amount'], first['rate'] = 100_000, 0.06
    second.update(id='mortgage_fixed', rate=0.03, rate_type='fixed',
                  renewal_date='2029-01-01')
    second['balance']['amount'] = 200_000
    doc['liabilities'].append(second)
    path = simulate(load(doc)).rate_path
    assert [path.get_rate(year) for year in range(4)] == pytest.approx(
        [(0.06 + 2 * 0.03) / 3, (0.08 + 2 * 0.03) / 3, (0.08 + 2 * 0.03) / 3, 0.08])


# --- a scenario that changes the signed rate ---


def test_sweeping_a_variable_rate_moves_every_year():
    doc = document(rates(0.05, 0.06, 0.07))
    pointer = next(f'/liabilities/{i}/rate' for i, li in enumerate(doc['liabilities'])
                   if li['kind'] == 'mortgage')
    swept = simulate(load(voi._with_value(doc, pointer, 0.04))).rate_path
    assert [swept.get_rate(y) for y in range(4)] == pytest.approx([0.04, 0.05, 0.06, 0.06])
    assert doc['assumptions']['rate_paths']['mortgage']['path'] == [0.05, 0.06, 0.07]


@pytest.mark.parametrize('rate_type, expected', [
    ('variable', [0.04, 0.05, 0.06, 0.06]), ('fixed', [0.04, 0.04, 0.04, 0.07])])
def test_a_scenario_at_another_rate_keeps_the_type_of_the_contract(rate_type, expected):
    cfg = load(document(rates(0.05, 0.06, 0.07), rate_type=rate_type))
    cfg['property']['mortgage_rate'] = 0.04
    path = simulate(cfg).rate_path
    assert [path.get_rate(y) for y in range(4)] == pytest.approx(expected)


FIXED_3 = {'id': 'three', 'label': 'Three years', 'rate': 0.04, 'type': 'fixed',
           'term_years': 3}
VARIABLE = {'id': 'float', 'label': 'Floating', 'rate': 0.04, 'type': 'variable',
            'term_years': 5}


@pytest.mark.parametrize('option, expected', [
    (FIXED_3, [0.04, 0.04, 0.04, 0.09]), (VARIABLE, [0.04, 0.06, 0.07, 0.08])])
def test_a_renewal_keeps_its_rate_for_its_term(monkeypatch, option, expected):
    """The same in optimize's rate anchors and in compare-scenarios."""
    cfg = load(document(rates(0.05, 0.07, 0.08, 0.09), renewals=[option]))
    anchors = discover_rate_anchors(cfg)
    name = next(k for k, a in anchors.items() if a['label'] == option['label'])
    path = simulate(apply_anchor_preset(cfg, name, anchors)).rate_path
    assert [path.get_rate(y) for y in range(4)] == pytest.approx(expected)

    combination = next(c for c in build_all_overlays(cfg, discover_anchors(cfg))
                       if option['label'] in c['overlay'].label)
    used = paths_used(monkeypatch)
    row = evaluate_overlay(cfg, combination['overlay'], combination['strategy_alloc'])
    HtmlReport([], cfg)._compute_yearly_cashflow(row, STRATEGY_BALANCED)
    assert len(used) == 2
    for months in used:
        assert months[:48:12] == pytest.approx(expected)


# --- one path for one document ---


def paths_used(monkeypatch):
    """The monthly rates of every simulation that runs from here on."""
    monkeypatch.setattr('optimize._WORKERS', 1)  # one process, so the spy sees every run
    used, run = [], FamilySimulation.run

    def spy(self, *args, **kwargs):
        used.append([self.rate_path.get_rate_month(m) for m in range(72)])
        return run(self, *args, **kwargs)

    monkeypatch.setattr(FamilySimulation, 'run', spy)
    return used


@pytest.mark.parametrize('rate_type', ['variable', 'fixed'])
def test_optimize_compare_scenarios_and_the_page_use_one_path(monkeypatch, rate_type):
    cfg = load(document(rates(0.05, 0.06, 0.07, 0.08), rate_type=rate_type))
    combination = build_all_overlays(cfg, discover_anchors(cfg))[0]
    used = paths_used(monkeypatch)

    row = explore('income_scenario', copy.deepcopy(cfg), 'input.json')[0]
    optimized = len(used)
    evaluate_overlay(cfg, combination['overlay'], combination['strategy_alloc'])
    compared = len(used)
    HtmlReport([], cfg)._compute_yearly_cashflow(row, STRATEGY_BALANCED)

    assert 0 < optimized < compared < len(used)
    assert all(path == used[0] for path in used)
    assert used[0][0] == 0.05 and used[0][-1] == 0.08


# --- what the report says ---


def findings(doc, name):
    block = model_fidelity.to_dict(load(doc), 'max_net_benefit')
    return [line for a in block['approximations'] if a['id'] == name
            for line in a['findings']]


def test_the_report_says_where_the_list_stops():
    assert findings(document(rates(0.05, 0.055, 0.06)),
                    'mortgage_rate_path_is_a_belief') == [
        '5.00% signed; 5.50% from 2027; 6.00% from 2028 to the end: '
        'your list stops at 2028']
    assert findings(document({'type': 'fixed', 'rate': 0.06}, rate_type='fixed'),
                    'mortgage_rate_path_is_a_belief') == [
        '5.00% signed; 6.00% from 2028-09 to the end: you declared one rate']
    assert findings(document(rates(0.05)), 'mortgage_rate_path_is_a_belief') == []


def test_the_report_says_that_the_line_keeps_its_signed_rate():
    line = rates(0.0545, 0.0545, 0.06)
    assert findings(document(rates(0.05), line=line), 'heloc_rate_path_not_used') == [
        'heloc_main: 5.45% every year; declared for later years and not used: '
        '5.45%, 6.00%']
    assert findings(document(rates(0.05), line=rates(0.0545)),
                    'heloc_rate_path_not_used') == []


def test_a_saved_configuration_keeps_the_path():
    config = SimulationConfig.from_dict(load(document(rates(0.05, 0.06))))
    assert config.mortgage_rate_path is not None
    assert SimulationConfig.from_dict(
        config.to_dict()).mortgage_rate_path == config.mortgage_rate_path
