"""Issue #658: a management fee is charged only on the account that declares it.

Every expected amount is worked out by hand: the fee, times the money the
account still holds once the reserve has been set aside. The tests load a
document and run the engine. The household spends 78,000 a year and has no
debt, so a reserve of 2 months is 13,000 and one of 12 months is 78,000.
"""

import copy
import json
from pathlib import Path

import pytest

import input_contract
import rule_registry
import simulation_rules  # noqa: F401  (fills rule_registry.RULES)
from contract_errors import ContractAdaptationError
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from simulation_state import SimState
from test_issue_899_nadult_accumulators import _add_accumulator_adult

EXAMPLE = (Path(__file__).resolve().parent.parent
           / 'examples/lifedraft/single-run-two-adult/input.json')
ONE_PERCENT = {'management_fee': 0.01}
CASH = {'nature': 'cash', 'interest_rate': 0.02, 'holdings': []}
DEPOSIT = {'id': 'promo', 'label': 'promo', 'account_kind': 'non_reg',
           'fund_amount': 40_000.0, 'funding_source': 'non_reg',
           'rate_schedule': [{'rate': 0.03}], 'rate_eligible_cap': 500_000.0,
           'tax_character': 'interest'}


def _config(accounts, reserve_months=0, held_in=None, third_adult=False, years=1):
    """The shipped household, whose accounts are only ``(id, kind, owner,
    balance, other fields)``."""
    doc = json.loads(EXAMPLE.read_text(encoding='utf-8'))
    if third_adult:
        doc = _add_accumulator_adult(doc)
    models = {a['kind']: a for a in doc['accounts']}
    doc['accounts'] = []
    for account_id, kind, owner, balance, declared in accounts:
        account = copy.deepcopy(models['lira' if kind == 'lif' else kind])
        account.update({'id': account_id, 'kind': kind, **declared})
        account['balance']['amount'] = balance
        if kind == 'non_reg':
            account['acb'] = balance
        else:
            account['owner'] = owner
        doc['accounts'].append(account)
    doc['liabilities'] = [x for x in doc['liabilities'] if x['kind'] != 'car_loan']
    for debt in doc['liabilities']:
        debt['balance']['amount'] = 0
    doc['assumptions']['emergency_reserve'].update(
        target_months=reserve_months, held_in=held_in)
    cfg = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    cfg.projection_years = years
    return cfg


def _charged(monkeypatch, cfg):
    """Run the engine. Returns each year's fee and the part deducted."""
    charged = []
    real_rule = rule_registry.RULES['management_fee']

    def recording_rule(ws, ctx):
        applied = real_rule(ws, ctx)
        charged.append((ws.management_fee, ws.management_fee_deductible))
        return applied

    monkeypatch.setitem(rule_registry.RULES, 'management_fee', recording_rule)
    results = FamilySimulation(cfg, adapter=CanadaAdapter(cfg)).run()
    assert len(charged) == cfg.projection_years
    return charged, results


def _first_fee(monkeypatch, *accounts, **kwargs):
    charged, _ = _charged(monkeypatch, _config(accounts, **kwargs))
    return charged[0]


P1 = ('p1_tfsa', 'tfsa', 'p1', 71_000)
P1_OTHER = ('p1_other', 'tfsa', 'p1', 30_000, {})
P2 = ('p2_tfsa', 'tfsa', 'p2', 54_000)


@pytest.mark.parametrize('first, second, fee', [
    (ONE_PERCENT, {}, 710), ({}, ONE_PERCENT, 540), (ONE_PERCENT, ONE_PERCENT, 1_250),
    (ONE_PERCENT, {'management_fee': 0.02}, 710 + 1_080),
])
def test_each_account_pays_its_own_fee(monkeypatch, first, second, fee):
    assert _first_fee(monkeypatch, (*P1, first), (*P2, second)) == (pytest.approx(fee), 0)


def test_the_same_owners_other_account_pays_nothing(monkeypatch):
    assert _first_fee(monkeypatch, (*P1, ONE_PERCENT), P1_OTHER) == (pytest.approx(710), 0)


@pytest.mark.parametrize('first, second, fee', [
    (ONE_PERCENT, {}, 0), ({}, ONE_PERCENT, 540), (ONE_PERCENT, ONE_PERCENT, 540)])
def test_a_reserve_that_empties_the_first_account(monkeypatch, first, second, fee):
    """78,000 is wanted and the first account holds 71,000, so all of it goes."""
    accounts = (*P1, first), (*P2, second)
    assert _first_fee(monkeypatch, *accounts, reserve_months=12, held_in='p1_tfsa') == (
        pytest.approx(fee), 0)


def test_a_reserve_that_takes_part_of_the_account_with_the_fee(monkeypatch):
    """71,000 less 13,000 is 58,000."""
    accounts = (*P1, ONE_PERCENT), (*P2, {})
    assert SimState.initial(_config(
        accounts, reserve_months=2, held_in='p1_tfsa')).emergency_reserve_balance == 13_000
    assert _first_fee(monkeypatch, *accounts, reserve_months=2, held_in='p1_tfsa') == (
        pytest.approx(580), 0)


def test_a_reserve_larger_than_its_account_takes_from_the_same_owner(monkeypatch):
    """10,000 comes from the account that holds it, 3,000 from the owner's other one."""
    assert _first_fee(
        monkeypatch, (*P1, ONE_PERCENT), ('small', 'tfsa', 'p1', 10_000, {}),
        (*P2, {}), reserve_months=2, held_in='small') == (pytest.approx(680), 0)


PORTFOLIO = ('portfolio', 'non_reg', None, 60_000)
SAVINGS = ('savings', 'non_reg', None, 40_000)


def test_a_non_registered_fee_and_its_deduction(monkeypatch):
    assert _first_fee(monkeypatch, (*PORTFOLIO, ONE_PERCENT), (*SAVINGS, {})) == (
        pytest.approx(600), pytest.approx(600))


@pytest.mark.parametrize('months, savings', [(2, CASH), (12, CASH), (2, {})])
def test_a_reserve_in_savings_leaves_the_portfolios_fee(monkeypatch, months, savings):
    assert _first_fee(
        monkeypatch, (*PORTFOLIO, ONE_PERCENT), (*SAVINGS, savings),
        reserve_months=months, held_in='savings') == (
            pytest.approx(600), pytest.approx(600))


def test_a_deposit_product_is_paid_from_the_cash_first(monkeypatch):
    cfg = _config([(*PORTFOLIO, ONE_PERCENT), (*SAVINGS, CASH)])
    cfg.deposit_product = DEPOSIT
    assert SimState.initial(cfg).non_reg_balance == 60_000
    charged, _ = _charged(monkeypatch, cfg)
    assert charged[0] == (pytest.approx(600), pytest.approx(600))


def test_without_a_cash_account_all_pay_for_the_deposit(monkeypatch):
    """40,000 of the 100,000 leaves, so the portfolio keeps 36,000 of its 60,000."""
    cfg = _config([(*PORTFOLIO, ONE_PERCENT), (*SAVINGS, {})])
    cfg.deposit_product = DEPOSIT
    charged, _ = _charged(monkeypatch, cfg)
    assert charged[0] == (pytest.approx(360), pytest.approx(360))


@pytest.mark.parametrize('kind', ['tfsa', 'rrsp'])
@pytest.mark.parametrize('owner', ['ca', 'ac'])
def test_a_childs_or_third_adults_account_is_not_in_the_pot(monkeypatch, kind, owner):
    couple = ('p1_account', kind, 'p1', 100_000, ONE_PERCENT)
    other = ('other', kind, owner, 25_000)
    options = {'third_adult': owner == 'ac'}
    assert _first_fee(monkeypatch, couple, (*other, {}), **options) == (
        pytest.approx(1_000), 0)
    assert _first_fee(monkeypatch, couple, (*other, {'management_fee': 0.0}), **options) == (
        pytest.approx(1_000), 0)
    with pytest.raises(ContractAdaptationError,
                       match=f"'other' declares a management_fee, but its owner '{owner}'.*#602"):
        _config([couple, (*other, ONE_PERCENT)], **options)


@pytest.mark.parametrize('flagged, fee', [(0, 2_100), (1, 950), (2, 600)])
def test_the_three_rrsps_are_one_pot(monkeypatch, flagged, fee):
    accounts = [('p1_rrsp', 'rrsp', 'p1', 210_000), ('p2_rrsp', 'rrsp', 'p2', 95_000),
                ('spousal', 'spousal_rrsp', 'p2', 60_000)]
    assert _first_fee(monkeypatch, *(
        (*a, ONE_PERCENT if n == flagged else {}) for n, a in enumerate(accounts))) == (
            pytest.approx(fee), 0)


def test_an_empty_account_beside_a_funded_one_is_charged_nothing(monkeypatch):
    assert _first_fee(monkeypatch, (*P1, {}), ('p2_tfsa', 'tfsa', 'p2', 0, ONE_PERCENT)) == (0, 0)


def test_a_lira_and_a_lif_are_one_pot(monkeypatch):
    lira, lif = ('lira', 'lira', 'p2', 38_000), ('lif', 'lif', 'p2', 62_000)
    assert _first_fee(monkeypatch, (*lira, ONE_PERCENT), (*lif, {})) == (pytest.approx(380), 0)
    assert _first_fee(monkeypatch, (*lira, {}), (*lif, ONE_PERCENT)) == (pytest.approx(620), 0)


def test_the_fee_does_not_stop_when_the_lira_becomes_a_lif(monkeypatch):
    cfg = _config([('lira', 'lira', 'p2', 100_000, ONE_PERCENT)], years=5)
    cfg.lira_data['conversion_year'] = 2028
    charged, results = _charged(monkeypatch, cfg)
    assert results[1].lif_balance == 0 < results[2].lif_balance
    opening = [100_000] + [r.lira_balance + r.lif_balance for r in results[:-1]]
    assert charged == [(pytest.approx(b * 0.01), 0) for b in opening]
