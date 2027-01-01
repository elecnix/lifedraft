"""An account that is empty at the start follows the household's rollover choice (#776).

The estate weights that choice by the balances at the start. With nothing in them it used
0, so an RRSP or a LIRA filled later never passed to the surviving spouse. A cottage takes
the choice made for the non-registered accounts, so an empty joint account changed its tax.
"""

import copy
import json
from pathlib import Path

import pytest

import input_contract
from objective import compute_after_tax_estate, objective_cfg
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_774_every_account_in_the_estate import account, estate, with_accounts

EXAMPLE = json.loads((
    Path(__file__).resolve().parents[1] / 'examples/lifedraft/minimal-two-adult/input.json'
).read_text(encoding='utf-8'))


def fractions(doc):
    return input_contract.to_internal_config(doc)['estate']


def with_joint_account(amount, rollover):
    doc = with_accounts(rollover=rollover)
    pot = next(a for a in doc['accounts'] if a['kind'] == 'non_reg')
    pot['balance']['amount'] = pot['acb'] = amount
    return doc


def without_accounts(kind, rollover):
    doc = with_accounts(rollover=rollover)
    doc['accounts'] = [a for a in doc['accounts'] if a['kind'] != kind]
    return doc


@pytest.mark.parametrize('rollover', [True, False])
@pytest.mark.parametrize('amount', [0, 1])
@pytest.mark.parametrize('kind,field', [('rrsp', 'registered_rolled_fraction'),
                                        ('lira', 'registered_rolled_fraction'),
                                        ('lif', 'registered_rolled_fraction'),
                                        ('fhsa', 'fhsa_rolled_fraction')])
def test_the_starting_balance_does_not_change_the_choice(kind, field, amount, rollover):
    # The example has no LIF. It has the same fields as a LIRA.
    pot = account('lira' if kind == 'lif' else kind, 'p1', amount)
    doc = with_accounts({**pot, 'kind': kind}, rollover=rollover)
    assert fractions(doc)[field] == float(rollover)


@pytest.mark.parametrize('rollover', [True, False])
@pytest.mark.parametrize('amount', [0, 1])
def test_an_empty_joint_account_follows_the_choice(amount, rollover):
    doc = with_joint_account(amount, rollover)
    assert fractions(doc)['non_reg_rolled_fraction'] == float(rollover)


@pytest.mark.parametrize('rollover', [True, False])
def test_an_account_opened_later_follows_the_choice(rollover):
    """Nothing registered or non-registered is declared at all."""
    assert fractions(with_accounts(rollover=rollover))[
        'registered_rolled_fraction'] == float(rollover)
    assert fractions(without_accounts('non_reg', rollover))[
        'non_reg_rolled_fraction'] == float(rollover)


@pytest.mark.parametrize('rollover', [True, False])
@pytest.mark.parametrize('kind,field', [('rrsp', 'registered_rolled_fraction'),
                                        ('fhsa', 'fhsa_rolled_fraction')])
def test_an_exception_on_an_empty_account_counts(kind, field, rollover):
    doc = with_accounts(account(kind, 'p1', 0), rollover=rollover)
    doc['estate']['rollover_overrides'] = [
        {'account': f'p1_{kind}', 'spousal_rollover': not rollover}]
    assert fractions(doc)[field] == float(not rollover)


def test_a_cottage_passes_to_the_spouse_whatever_the_joint_account_holds():
    """300,000 of gain, owned by the first to die, who has no other income."""
    def left(amount):
        doc = with_joint_account(amount, True)
        doc['properties'].append({
            'id': 'cottage', 'owner': 'p1', 'kind': 'recreational',
            'value': {'amount': 500_000, 'as_of': '2026-06-30'}, 'acb': 200_000,
            'designated_principal_residence_years': []})
        return estate(doc)
    assert fractions(with_joint_account(0, True))['non_reg_rolled_fraction'] == 1.0
    assert left(0).net_estate == pytest.approx(left(1).net_estate, abs=1.01)


def test_one_dollar_at_the_start_does_not_move_the_estate():
    """The engine fills the RRSP over 15 years, whether it held 0 or 1 at the start."""
    def after_fifteen_years(start):
        doc = copy.deepcopy(EXAMPLE)
        doc['estate'].update(default_spousal_rollover=True, rollover_overrides=[])
        # The labour-sponsored fund would set the weights by its own balance.
        doc['accounts'] = [a for a in doc['accounts'] if a['kind'] != 'lsif']
        for a in doc['accounts']:
            if a['kind'] == 'rrsp' and a['owner'] == 'p1':
                a['balance']['amount'] = start
        cfg = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
        cfg.projection_years = 15
        results = FamilySimulation(cfg).run()
        assert results[-1].primary_rrsp > 200_000
        return compute_after_tax_estate(results, objective_cfg(cfg)).net_estate
    assert after_fifteen_years(0) == pytest.approx(after_fifteen_years(1), abs=10)
