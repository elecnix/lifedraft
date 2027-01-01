"""A household whose results can be checked with a calculator.

Nothing grows and no price rises. Both adults work and spend far more than they
earn, so every extra dollar in or out moves the TFSA by one dollar, with no tax.
The home is worth 650,000, has no gain, and is paid off unless ``home_loan()`` is
one of the loans.
"""

import json
from pathlib import Path

import input_contract
from simulation import FamilySimulation
from simulation_config import SimulationConfig

EXAMPLE = (Path(__file__).resolve().parent.parent
           / 'examples/lifedraft/single-run-two-adult/input.json')
START = 2026
SELL = 2031
HOME = 650_000
SELLING_COSTS = 20_000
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


def home_loan():
    """100,000 owed on the home."""
    return {'id': 'home_loan', 'owner': both(), 'kind': 'mortgage',
            'balance': money(100_000), 'rate': 0.045, 'rate_type': 'fixed',
            'amortization': {'years': 25, 'payment_monthly': 555},
            'renewal_date': '2030-09-01', 'term_start_date': '2025-09-01',
            'collateral': 'principal_residence'}


def sell_the_home(doc):
    """The home, worth 650,000 with no gain, is sold in ``SELL``."""
    home = next(p for p in doc['properties'] if p['kind'] == 'principal')
    home['sale'] = {'year': SELL, 'selling_costs': SELLING_COSTS}
    return doc


def both():
    return {'joint': [{'person': 'p1', 'pct': 0.5}, {'person': 'p2', 'pct': 0.5}]}


def config(doc, years=10):
    cfg = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    cfg.projection_years = years
    return cfg


def run(doc, years=10, time_step='yearly', **simulation):
    """The yearly results by calendar year."""
    cfg = config(doc, years)
    cfg.time_step = time_step
    return {START + r.year - 1: r for r in FamilySimulation(cfg, **simulation).run()}


def net_worth(result):
    return result.total_assets - result.total_debt


def accounts(result):
    return result.total_tfsa + result.non_reg_balance
