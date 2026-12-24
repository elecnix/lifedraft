"""Issue #671: a LIRA that becomes a LIF is still the same money.

It earns the year's return once in the year of the conversion, and what the
household declared on the account still applies afterwards. Every test runs the
engine. The general return is 6%, and the conversion happens in 2028.
"""

import json
from pathlib import Path

import pytest

import input_contract
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig

EXAMPLE = (Path(__file__).resolve().parent.parent
           / 'examples/lifedraft/single-run-two-adult/input.json')
START = 2026
CONVERSION = 2028
YEARS = range(START + 1, START + 6)
FOREIGN = [{'product': 'synthetic_global_equity_index', 'weight': 1.0}]


def _config(*accounts, time_step='yearly'):
    """The shipped household, with these locked-in accounts in place of its LIRA."""
    doc = json.loads(EXAMPLE.read_text(encoding='utf-8'))
    doc['assumptions']['time_step'] = time_step
    lira = next(a for a in doc['accounts'] if a['kind'] == 'lira')
    doc['accounts'] = [a for a in doc['accounts'] if a['kind'] != 'lira']
    for n, declared in enumerate(accounts):
        account = json.loads(json.dumps(lira))
        account.update({**declared, 'id': f'locked_{n}'})
        account['balance'] = {'amount': declared.get('balance', 100_000),
                              'as_of': doc['as_of']}
        account['lira']['conversion_date'] = f'{CONVERSION}-03-01'
        doc['accounts'].append(account)
    cfg = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    cfg.projection_years = 6
    return cfg


def _growth(*accounts, **kwargs):
    """What the locked-in money earned each year, after its forced withdrawal."""
    cfg = _config(*accounts, **kwargs)
    results = {START + r.year - 1: r
               for r in FamilySimulation(cfg, adapter=CanadaAdapter(cfg)).run()}
    held = {year: r.lira_balance + r.lif_balance for year, r in results.items()}
    assert results[CONVERSION - 1].lif_balance == 0 < results[CONVERSION].lif_balance
    assert results[CONVERSION + 1].lif_withdrawal > 0
    return {year: held[year] / (held[year - 1] - results[year].lif_withdrawal) - 1
            for year in YEARS}


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
@pytest.mark.parametrize('declared, rate', [
    ({}, 0.06),
    ({'mer': 0.02}, 0.04),
    # Below its opening balance, the whole account earns its declared return (#617).
    ({'expected_return': -0.05}, -0.05),
    ({'expected_return': -0.05, 'mer': 0.02}, -0.07),
    ({'kind': 'lif', 'mer': 0.02}, 0.04),
])
def test_it_earns_the_same_rate_before_during_and_after(declared, rate, time_step):
    growth = _growth(declared, time_step=time_step)
    assert growth == pytest.approx(dict.fromkeys(YEARS, rate), abs=1e-9)


@pytest.mark.parametrize('kind', ['lira', 'lif'])
def test_the_tax_on_its_foreign_holdings_does_not_stop(kind):
    growth = _growth({'kind': kind, 'holdings': FOREIGN})
    before = growth[CONVERSION - 1]
    assert 0 < before < 0.06
    assert growth == pytest.approx(dict.fromkeys(YEARS, before), abs=1e-9)


def test_two_locked_in_accounts_are_one_pot():
    """4% on 30,000 of the 40,000 is 3% on the whole."""
    growth = _growth({'kind': 'lira', 'balance': 30_000, 'mer': 0.04},
                     {'kind': 'lif', 'balance': 10_000})
    assert growth == pytest.approx(dict.fromkeys(YEARS, 0.03), abs=1e-9)
