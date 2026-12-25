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


def _config(*accounts, time_step='yearly', other_holdings=True):
    """The shipped household, with these locked-in accounts in place of its LIRA."""
    doc = json.loads(EXAMPLE.read_text(encoding='utf-8'))
    doc['assumptions']['time_step'] = time_step
    lira = next(a for a in doc['accounts'] if a['kind'] == 'lira')
    doc['accounts'] = [a for a in doc['accounts'] if a['kind'] != 'lira']
    if not other_holdings:  # so that only these accounts have foreign tax
        for account in doc['accounts']:
            account['holdings'] = []
    for n, declared in enumerate(accounts):
        account = json.loads(json.dumps(lira))
        account.update({**declared, 'id': f'locked_{n}'})
        account['balance'] = {'amount': declared.get('balance', 100_000),
                              'as_of': doc['as_of']}
        if account['kind'] == 'lira':  # a LIF is already open (issue #814)
            account['lira']['conversion_date'] = f'{CONVERSION}-03-01'
        doc['accounts'].append(account)
    cfg = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    cfg.projection_years = 6
    return cfg


def _growth_and_tax(*accounts, **kwargs):
    """Each year's return on the locked-in money, after its forced withdrawal,
    and the foreign tax withheld as a share of the same money."""
    cfg = _config(*accounts, **kwargs)
    results = {START + r.year - 1: r
               for r in FamilySimulation(cfg, adapter=CanadaAdapter(cfg)).run()}
    held = {year: r.lira_balance + r.lif_balance for year, r in results.items()}
    if any(account.get('kind', 'lira') == 'lira' for account in accounts):
        assert results[CONVERSION - 1].lira_balance > 0 == results[CONVERSION].lira_balance
    else:
        assert results[START].lif_withdrawal > 0
    assert results[CONVERSION + 1].lif_withdrawal > 0
    invested = {year: held[year - 1] - results[year].lif_withdrawal for year in YEARS}
    return ({year: held[year] / invested[year] - 1 for year in YEARS},
            {year: results[year].foreign_withholding_tax / invested[year]
             for year in YEARS})


def _growth(*accounts, **kwargs):
    return _growth_and_tax(*accounts, **kwargs)[0]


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


# 2% of foreign dividends, 40% of them from outside the United States and taxed
# at 15% there: 0.12% of the balance. The other account declares no holdings.
@pytest.mark.parametrize('accounts, tax', [
    ([{'kind': 'lira', 'holdings': FOREIGN}], 0.0012),
    ([{'kind': 'lif', 'holdings': FOREIGN}], 0.0012),
    ([{'kind': 'lira', 'holdings': [], 'balance': 90_000},
      {'kind': 'lif', 'holdings': FOREIGN, 'balance': 10_000}], 0.00012),
    ([{'kind': 'lira', 'holdings': []},
      {'kind': 'lif', 'holdings': FOREIGN, 'balance': 0}], 0),
])
def test_the_tax_on_its_foreign_holdings_does_not_stop(accounts, tax):
    growth, withheld = _growth_and_tax(*accounts, other_holdings=False)
    assert growth == pytest.approx(dict.fromkeys(YEARS, 0.06 - tax), abs=1e-9)
    assert withheld == pytest.approx(dict.fromkeys(YEARS, tax), abs=1e-9)


def test_two_locked_in_accounts_are_one_pot():
    """4% on 30,000 of the 40,000 is 3% on the whole."""
    growth = _growth({'kind': 'lira', 'balance': 30_000, 'mer': 0.04},
                     {'kind': 'lif', 'balance': 10_000})
    assert growth == pytest.approx(dict.fromkeys(YEARS, 0.03), abs=1e-9)
