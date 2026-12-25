"""Issue #602, step 2: whose account it is decides the figures, not who comes first.

Each case here is one rule that holds for any household. A row of #602 that
still breaks its rule is marked ``xfail(strict=True)`` with its id, so the fix
has to remove the mark. Everything goes from a household document through the
engine. Figures are fabricated round numbers (DP#4/DP#15).

**The strongest one:** exchange every fact about the two spouses, and the
household must end up the same. The two adults are born on the same day, save
nothing and owe nothing, because the order in which savings fill the accounts
and the deduction for loan interest treat them differently on purpose.
"""
import copy
import itertools
import json
import os
import sys

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)

import input_contract
import simulation_state
from contract_errors import ContractAdaptationError
from objective import objective_cfg, compute_after_tax_estate
from owned_accounts import Group, Kind, OwnedAccounts
from simulation import FamilySimulation
from simulation_config import SimulationConfig

EXAMPLE = os.path.join(ROOT, 'examples', 'lifedraft', 'single-run-two-adult', 'input.json')
TIME_STEPS = ['yearly', 'monthly']
OTHER = {'p1': 'p2', 'p2': 'p1'}
PLAIN = {'category': 'aggregate_bond', 'us_equity_pct': 0.0, 'intl_equity_pct': 0.0,
         'foreign_income': 0.0, 'capital_gains': 0.0, 'mer': 0.0, 'foreign_content': 0.0,
         'withholding_exposure': 0.0, 'turnover': 0.0}


def _cases(*values, broken=None, error=AssertionError):
    """Every combination of ``values``. ``broken`` gives the row of #602 that a
    combination still breaks; the change that fixes the row has to remove it here.
    ``error`` is how those cases fail: any other error is a new fault, and shows."""
    broken = {} if broken is None else broken
    cases = list(itertools.product(*values))
    assert set(broken) <= set(cases)
    return [pytest.param(*case, marks=pytest.mark.xfail(
        strict=True, raises=error, reason=f'#602 {broken[case]}')
        if case in broken else ()) for case in cases]


def _household(accounts, *, pay=(150_000, 40_000), spending=70_000, living=60_000, rate=0.04,
               time_step='yearly', retire=(60, 60), until=80, children=False):
    """A couple, both born in 1980, with only ``accounts``: ((kind, owner, amount), ...)."""
    with open(EXAMPLE) as fh:
        doc = json.load(fh)
    templates = {a['kind']: a for a in doc['accounts']}
    doc['people'] = [p for p in doc['people'] if children or p['id'] in OTHER]
    for person, amount in zip(doc['people'], pay):
        person['birth_date'] = '1980-01-01'
        person['incomes'] = [{**person['incomes'][0], 'amount': amount, 'employer_rrsp_match': None}]
        person['room'] = dict.fromkeys(person['room'])
        if not children:
            person['relationships'] = [r for r in person['relationships'] if r['person'] in OTHER]
    doc['accounts'] = []
    for i, (kind, owner, amount) in enumerate(accounts):
        account = copy.deepcopy(templates[kind])
        account.update(id=f'{kind}_{i}', owner=owner, beneficiary=None, successor_holder=None,
                       holdings=[{'product': 'plain', 'weight': 1.0}])
        account['balance']['amount'] = amount
        if kind == 'non_reg':
            account['acb'] = amount
        doc['accounts'].append(account)
    doc['liabilities'], doc['cash_flows'], doc['private_loans'], doc['gifts'] = [], [], [], []
    doc['provenance'] = {}
    doc['estate']['rollover_overrides'] = []
    doc['household_budget'] = {'annual_living_costs': living}
    doc['decisions']['horizon']['until_age'] = until
    for choice, age in zip(doc['decisions']['retirement_age'], retire):
        choice['candidate_ages'] = [age]
    assumptions = doc['assumptions']
    del assumptions['emergency_reserve']
    assumptions.update(savings_rate=0.0, time_step=time_step, products={'plain': PLAIN},
                       return_model={'type': 'fixed', 'rate': rate})
    assumptions['retirement']['spending_target'] = spending
    assumptions['mortality'] = [m for m in assumptions['mortality'] if children or m['person'] in OTHER]
    return doc


def _run(doc):
    config = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    return FamilySimulation(config, use_readvanceable=False).run(), config


def _opening(doc):
    config = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    return OwnedAccounts.from_state(simulation_state.SimState.initial(config), config)


def _figures(result):
    """What the household has, owes, lacks and pays, whoever it belongs to."""
    return {name: round(getattr(result, name), 2) for name in (
        'total_assets', 'total_debt', 'after_tax_income', 'solvency_shortfall',
        'drawdown_shortfall', 'forced_liquidation_tax', 'forced_withdrawal_tax',
        'drawdown_taxable', 'foreign_withholding_tax')}


# ── Exchange the spouses ─────────────────────────────────────────────────────

def _exchanged(document):
    """The same document with the two adults exchanged, whatever it says about them.

    Every value that names one of them names the other, so a field added to an adult
    is exchanged too. Only the person whose age dates the plan keeps its id: that is
    how a document says who the primary is, and both are born on the same day."""
    def swap(node):
        if isinstance(node, dict):
            return {swap(key): swap(value) for key, value in node.items()}
        if isinstance(node, list):
            return [swap(value) for value in node]
        return OTHER.get(node, node) if isinstance(node, str) else node

    exchanged = swap(document)
    exchanged['decisions']['horizon'] = document['decisions']['horizon']
    exchanged['people'].sort(key=lambda person: person['id'])
    return exchanged


BASE = (('tfsa', 'p1', 20_000), ('tfsa', 'p2', 20_000))
LIVES = {
    'working': dict(retire=(65, 65), until=60, living=10_000),
    # The pay doesn't cover the bills, so accounts are sold while both work.
    'forced_sale': dict(retire=(65, 65), until=60, living=170_000),
    'both_retired': dict(retire=(60, 60), until=80, living=10_000),
    'one_retired': dict(retire=(60, 70), until=68, living=10_000),
}


def test_the_exchange_moves_every_fact_about_an_adult():
    """The two people of the example differ in more than their pay: each one's facts
    must be found under the other's id, and a second exchange gives the document back."""
    document = _household((*BASE, ('rrsp', 'p1', 300_000)), retire=(60, 70))
    exchanged = _exchanged(document)
    facts = [[{k: v for k, v in person.items() if k not in ('id', 'relationships')}
              for person in doc['people']] for doc in (document, exchanged)]
    assert facts[0][0] != facts[0][1]
    assert facts[1] == facts[0][::-1]
    assert {a['id']: a['owner'] for a in exchanged['accounts']} == {
        a['id']: OTHER[a['owner']] for a in document['accounts']}
    assert _exchanged(exchanged) == document


N3 = ('N3. In the first year 37,422 is missing, and the pot is worth 312,000 for a cost of '
      '300,000. Its owner earns 150,000, so half the gain is taxed at 47.46%: 344.69 is '
      "right. 185.80 is the same sale at 25.69%, the other adult's rate")


@pytest.mark.parametrize('kind, life, time_step', _cases(
    ['tfsa', 'fhsa', 'rrsp', 'lira', 'non_reg'], LIVES, TIME_STEPS, broken={
        ('rrsp', 'forced_sale', 'yearly'): 'R2', ('rrsp', 'forced_sale', 'monthly'): 'R2',
        ('non_reg', 'forced_sale', 'yearly'): N3, ('non_reg', 'forced_sale', 'monthly'): N3}))
def test_exchanging_the_spouses_changes_nothing(kind, life, time_step):
    options = {'pay': (150_000, 40_000), 'time_step': time_step, **LIVES[life]}
    accounts = (*BASE, (kind, 'p1', 300_000))
    document = _household(accounts, **options)
    (first, _), (second, _) = _run(document), _run(_exchanged(document))
    assert len(first) == len(second) > 10
    for year, (a, b) in enumerate(zip(first, second)):
        assert _figures(a) == _figures(b), f'projection year {year}'


# ── Every owner counts ───────────────────────────────────────────────────────

@pytest.mark.parametrize('kind, owner', _cases(
    ['tfsa', 'fhsa', 'rrsp', 'lira', 'non_reg'], ['p1', 'p2'],
    broken={('fhsa', 'p1'): 'F13', ('fhsa', 'p2'): 'F7, F13'}))
def test_money_in_an_account_is_in_the_total_and_in_the_estate(kind, owner):
    """At a return of 0, 10,000 more in an account is 10,000 more in the total,
    and more in the estate too, whoever owns it."""
    options = dict(rate=0.0, retire=(65, 65), until=50, living=10_000)
    accounts = (*BASE, (kind, 'p1', 30_000), (kind, 'p2', 30_000))
    more = [(k, o, amount + (10_000 if (k, o, amount) == (kind, owner, 30_000) else 0))
            for k, o, amount in accounts]
    (before, config), (after, richer) = _run(_household(accounts, **options)), _run(_household(more, **options))
    assert after[-1].total_assets - before[-1].total_assets == pytest.approx(10_000)
    assert (compute_after_tax_estate(after, objective_cfg(richer)).net_estate
            - compute_after_tax_estate(before, objective_cfg(config)).net_estate) > 4_000


@pytest.mark.parametrize('kind, time_step', _cases(['tfsa', 'fhsa'], TIME_STEPS, broken={
    ('fhsa', 'yearly'): 'F6 (#596)', ('fhsa', 'monthly'): 'F6 (#596)'}))
def test_retirement_spends_both_owners_accounts_before_it_falls_short(kind, time_step):
    """The household names the account in its order of withdrawals, because the usual
    order leaves the FHSA out. An emergency sale may pay what the withdrawal lacks, so
    the test reads the withdrawal itself."""
    doc = _household(((kind, 'p1', 200_000), (kind, 'p2', 200_000)), spending=80_000,
                     time_step=time_step)
    doc['assumptions']['retirement']['drawdown_order'] = [kind]
    results, _ = _run(doc)
    short = next(r for r in results if r.drawdown_net_target - r.drawdown_net_delivered > 1)
    assert short.total_assets == pytest.approx(0, abs=1)


@pytest.mark.parametrize('kind', _cases(['tfsa', 'fhsa', 'rrsp', 'non_reg'],
                                         broken={('fhsa',): 'F14'}))
def test_a_forced_sale_uses_every_account_before_the_household_is_ruined(kind):
    accounts = ((kind, 'p1', 100_000), (kind, 'p2', 100_000))
    results, _ = _run(_household(accounts, living=200_000, retire=(65, 65), until=60))
    unpaid = next(r for r in results if r.ruined)
    assert unpaid.total_assets == pytest.approx(0, abs=1)


# ── Nobody else's money ──────────────────────────────────────────────────────

@pytest.mark.parametrize('kind', _cases(['tfsa', 'rrsp', 'lira', 'non_reg'],
                                         broken={('lira',): 'L4', ('non_reg',): 'N7'}))
def test_a_childs_account_is_not_the_couples(kind):
    without = _opening(_household(BASE, children=True))
    with_child = _opening(_household((*BASE, (kind, 'ca', 30_000)), children=True))
    assert with_child.total(Group.COUPLE) == without.total(Group.COUPLE)


def test_an_resp_is_kept_or_refused_without_children_in_the_document():
    doc = _household((*BASE, ('resp', 'p1', 30_000)))
    try:
        accounts = _opening(doc)
    except ContractAdaptationError:
        return
    assert accounts.total(Group.COUPLE, Kind.RESP) == 30_000


# ── What is attached to one account ──────────────────────────────────────────

@pytest.mark.parametrize('kind, owner', _cases(['tfsa', 'rrsp', 'fhsa'], ['p1', 'p2'], broken={
    ('rrsp', 'p2'): 'R1', ('fhsa', 'p2'): 'F9'}))
def test_the_reserve_comes_out_of_the_account_that_holds_it(kind, owner):
    accounts = (*BASE, (kind, 'p1', 90_000), (kind, 'p2', 90_000)) if kind != 'tfsa' else (
        (kind, 'p1', 90_000), (kind, 'p2', 90_000))
    doc = _household(accounts)
    held_in = next(a['id'] for a in doc['accounts']
                   if (a['kind'], a['owner'], a['balance']['amount']) == (kind, owner, 90_000))
    plain = _opening(doc)
    doc['assumptions']['emergency_reserve'] = {
        'target_months': 6, 'held_in': held_in, 'instrument': 'cash', 'rate': 0.0, 'replenish_priority': 1}
    changed = {a.id: plain_a.balance - a.balance for a, plain_a in zip(
        _opening(doc).each(Group.COUPLE), plain.each(Group.COUPLE)) if a.balance != plain_a.balance}
    assert changed == {f'{kind}:{owner}': pytest.approx(30_000)}


@pytest.mark.parametrize('kind, owner', _cases(
    ['tfsa', 'rrsp', 'spousal_rrsp', 'fhsa'], ['p1', 'p2'],
    broken={('spousal_rrsp', 'p2'): 'R3'}))
def test_an_accounts_own_return_applies_to_it(kind, owner):
    if (kind, owner) == ('spousal_rrsp', 'p1'):
        pytest.skip('the adapter refuses a spousal RRSP whose annuitant is the primary')
    options = dict(rate=0.0, retire=(65, 65), until=50, living=10_000)
    doc = _household((*BASE, (kind, owner, 100_000)) if kind != 'tfsa' else ((kind, owner, 100_000),), **options)
    flat, _ = _run(doc)
    doc['accounts'][-1]['expected_return'] = 0.05
    grown, _ = _run(doc)
    assert grown[0].total_assets - flat[0].total_assets == pytest.approx(5_000, rel=0.05)


@pytest.mark.parametrize('kind, owner', _cases(
    ['tfsa', 'rrsp', 'spousal_rrsp', 'fhsa'], ['p1', 'p2'],
    broken={('spousal_rrsp', 'p2'): 'R3'}, error=ValueError))
def test_an_accounts_own_fee_is_charged_on_it(kind, owner):
    if (kind, owner) == ('spousal_rrsp', 'p1'):
        pytest.skip('the adapter refuses a spousal RRSP whose annuitant is the primary')
    doc = _household(((kind, owner, 100_000),) if kind == 'tfsa' else (*BASE, (kind, owner, 100_000)),
                     rate=0.0, retire=(65, 65), until=50, living=10_000)
    free, _ = _run(doc)
    doc['accounts'][-1]['management_fee'] = 0.01
    charged, _ = _run(doc)
    assert charged[0].solvency_spending_outflow - free[0].solvency_spending_outflow == pytest.approx(1_000)
