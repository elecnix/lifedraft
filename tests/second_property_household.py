"""A household whose second property can be checked with a calculator.

Nothing grows and no price rises. Both adults work and spend far more than they
earn, so every extra dollar in or out moves the TFSA by one dollar, with no tax.
The home is paid off, unless ``home_loan()`` is one of the loans. The property is worth 400,000 and has no gain. Unless a test
says otherwise, its loan is 300,000 at 0%.
"""

import json
from pathlib import Path

import input_contract
from simulation import FamilySimulation
from simulation_config import SimulationConfig

EXAMPLE = (Path(__file__).resolve().parent.parent
           / 'examples/lifedraft/single-run-two-adult/input.json')
START = 2026
BUY = 2028
SELL = 2031
VALUE = 400_000
LOAN = 300_000
CLOSING_COSTS = 10_000
SELLING_COSTS = 20_000
RENT = 30_000
RENTAL_EXPENSES = 8_000
LIVING_COSTS = 220_000


def money(amount):
    return {'amount': amount, 'as_of': '2026-06-30'}


def household(*properties, loans=()):
    doc = json.loads(EXAMPLE.read_text(encoding='utf-8'))
    doc['assumptions'].update(
        return_model={'type': 'fixed', 'rate': 0.0}, savings_rate=0.0,
        inflation=0.0, salary_growth=0.0, default_non_reg_yield=0.0)
    del doc['assumptions']['emergency_reserve']
    for person in doc['people']:
        for income in person['incomes']:
            income['employer_rrsp_match'] = None
    doc['accounts'] = [a for a in doc['accounts'] if a['kind'] in ('tfsa', 'non_reg')]
    for account in doc['accounts']:
        account['balance'] = money(2_000_000 if account['kind'] == 'tfsa' else 0)
        account['holdings'] = []
        if account['kind'] == 'non_reg':
            account['acb'] = 0
    doc['estate']['rollover_overrides'] = []
    doc['cash_flows'] = []
    doc['household_budget'] = {'annual_living_costs': LIVING_COSTS}
    for choice in doc['decisions']['retirement_age']:
        choice['candidate_ages'] = [70]
    doc['properties'] += properties
    doc['liabilities'] = list(loans)
    return doc


def second_property(kind='recreational', *, bought=True, loan=None, rate=0.0,
                    years=25, sold=False, selling_costs=SELLING_COSTS,
                    yearly_costs=None, owner=None):
    """A cottage, or a rental with ``kind='rental'``, owned half and half."""
    prop = {
        'id': 'second', 'kind': kind, 'value': money(VALUE), 'acb': VALUE,
        'owner': owner or both(), 'designated_principal_residence_years': []}
    if kind == 'rental':
        prop['rental'] = {'gross_rent_annual': RENT,
                          'expenses_annual': RENTAL_EXPENSES, 'as_of': '2026-06-30'}
    if bought:
        prop['purchase'] = {'date': f'{BUY}-06-30', 'closing_costs': CLOSING_COSTS}
        if loan is not None:
            prop['purchase']['financing'] = {
                'mortgage_amount': loan, 'rate': rate, 'rate_type': 'fixed',
                'amortization_years': years}
    if sold:
        prop['sale'] = {'year': SELL, 'selling_costs': selling_costs}
    if yearly_costs is not None:
        prop['carrying_costs'] = {'annual_amount': yearly_costs,
                                  'fraction_of_value': None}
    return prop


def owed_at_the_start(balance=LOAN, monthly=1_000, owner=None, kind='mortgage'):
    """A debt on the second property that exists when the projection begins."""
    debt = {'id': 'second_loan', 'owner': owner or both(), 'kind': kind,
            'balance': money(balance), 'rate': 0.0, 'rate_type': 'fixed',
            'collateral': 'second'}
    if kind == 'mortgage':
        debt.update(amortization={'years': 25, 'payment_monthly': monthly},
                    renewal_date='2030-09-01', term_start_date='2025-09-01')
    else:
        debt.update(limit=100_000, rate_type='variable', readvanceable=False,
                    capitalize_interest=False)
    return debt


def home_loan():
    """100,000 owed on the home, so a second loan can't take the home's place."""
    return {'id': 'home_loan', 'owner': both(), 'kind': 'mortgage',
            'balance': money(100_000), 'rate': 0.045, 'rate_type': 'fixed',
            'amortization': {'years': 25, 'payment_monthly': 555},
            'renewal_date': '2030-09-01', 'term_start_date': '2025-09-01',
            'collateral': 'principal_residence'}


def both():
    return {'joint': [{'person': 'p1', 'pct': 0.5}, {'person': 'p2', 'pct': 0.5}]}


def config(doc, years=10):
    cfg = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    cfg.projection_years = years
    return cfg


def run(doc, years=10):
    """The yearly results by calendar year."""
    return {START + r.year - 1: r for r in FamilySimulation(config(doc, years)).run()}


def without_it(*loans):
    """The same household without the second property.

    It is short of more cash each year than the net rent, so the rent never
    leaves a surplus, which the engine drops (#624).
    """
    results = run(household(loans=loans))
    assert all(r.solvency_shortfall > RENT - RENTAL_EXPENSES for r in results.values())
    return results


def net_worth(result):
    return result.total_assets - result.total_debt


def accounts(result):
    return result.total_tfsa + result.non_reg_balance
