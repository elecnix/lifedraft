"""Issue #617: a declared return is earned only on the money left in the account.

The yearly growth was the declared rate times the OPENING balance, whatever had
been withdrawn since. The smaller the pot got, the higher its rate.
"""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import input_contract
import simulation_state
from countries.canada.adapter import CanadaAdapter
from rules_growth import _pot_gross_rate
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_498_cash_nature import _grow_one_year, _load, _mixed_pot_doc

EXAMPLE = (Path(__file__).resolve().parent.parent
           / 'examples/lifedraft/single-run-two-adult/input.json')
YEARS = 25


def _run(tmp_path, kinds=(), *, household_rate=0.06, older=True, **declared):
    """The shipped example, 20 years ``older`` if it must live off its accounts.

    ``declared`` goes on every account whose kind is in ``kinds``.
    """
    doc = json.loads(EXAMPLE.read_text(encoding='utf-8'))
    for person in doc['people']:
        if older and person['id'] in ('p1', 'p2'):
            year, rest = person['birth_date'].split('-', 1)
            person['birth_date'] = f'{int(year) - 20}-{rest}'
    doc['assumptions']['return_model']['rate'] = household_rate
    marked = [a for a in doc['accounts'] if a['kind'] in kinds]
    assert bool(marked) == bool(kinds)
    for account in marked:
        account.update(declared)
    path = tmp_path / 'input.json'
    path.write_text(json.dumps(doc), encoding='utf-8')
    cfg = SimulationConfig.from_dict(input_contract.load_and_map(str(path)))
    cfg.projection_years = YEARS
    return FamilySimulation(cfg, adapter=CanadaAdapter(cfg)).run()


POTS = {
    'tfsa': (('tfsa',), 'total_tfsa', 125_000),
    # Without the spousal RRSP: a return declared on one is not read yet (#602).
    'rrsp': (('rrsp',), 'total_rrsp', 305_000),
    'non_reg': (('non_reg',), 'non_reg_balance', 85_000),
}


def _assert_same_every_year(plain, declared, field, opening):
    left = [getattr(r, field) for r in plain]
    # The fault only shows once the pot is below its opening balance.
    assert any(0 < balance < opening for balance in left)
    for a, b in zip(plain, declared, strict=True):
        assert getattr(b, field) == pytest.approx(getattr(a, field), abs=0.01), a.year
        assert b.total_assets == pytest.approx(a.total_assets, abs=0.01), a.year


@pytest.mark.parametrize('pot', POTS)
def test_declaring_the_households_own_return_changes_nothing(tmp_path, pot):
    kinds, field, opening = POTS[pot]
    # The older couple empties its TFSAs in the first year. The younger one moves
    # part of them to its emergency reserve, and keeps the rest.
    older = pot != 'tfsa'
    _assert_same_every_year(
        _run(tmp_path, older=older),
        _run(tmp_path, kinds, older=older, expected_return=0.06), field, opening)


def test_a_product_with_the_households_return_changes_nothing(tmp_path):
    """Fonds FTQ carries its own 7.3%, through the same code."""
    _assert_same_every_year(
        _run(tmp_path, household_rate=0.073),
        _run(tmp_path, ('rrsp',), household_rate=0.073, product='fonds_ftq'),
        'total_rrsp', 305_000)


@pytest.mark.parametrize('declared', [0.10, 0.01])
def test_the_cash_in_a_shrinking_pot_never_earns_the_declared_return(tmp_path, declared):
    """The pot opened with 50,000 in cash and 50,000 invested at a declared rate.

    At 60,000 left, 30,000 is invested. Only that part gets the difference with
    the household's 7%. At a declared 1%, the pot used to lose money.
    """
    doc = _mixed_pot_doc(invested_fields={'expected_return': declared})
    cfg = SimulationConfig.from_dict(_load(doc, tmp_path))
    ws, _ = _grow_one_year(cfg, pot=60_000.0, atr=0.062)
    assert ws.non_reg_cash_share == 0.5
    assert ws.new_nonreg_bal - 60_000 == pytest.approx(
        30_000 * 0.03 * (1 - 0.40) + 30_000 * (0.062 + (declared - 0.07)))


def test_no_fhsa_grows_faster_than_the_highest_rate(tmp_path, monkeypatch):
    """The pot can be too small with no withdrawal at all (two FHSA owners).

    The spouse's 25,000 declares 10%, and the pot holds only the primary's 5,000.
    Which owner earns the 10% is #597, so this checks only the limit.
    """
    doc = json.loads(EXAMPLE.read_text(encoding='utf-8'))
    fhsa = {'kind': 'fhsa', 'acb': None, 'beneficiary': None, 'successor_holder': None,
            'holdings': [{'product': 'synthetic_fixed_income_index', 'weight': 1.0}],
            'fhsa': {'opened_date': '2023-05-01', 'first_time_buyer_since': '2023-05-01'}}
    as_of = doc['as_of']
    doc['accounts'] = [a for a in doc['accounts'] if a['kind'] != 'fhsa'] + [
        {**fhsa, 'id': 'p1_fhsa', 'owner': 'p1', 'balance': {'amount': 5_000, 'as_of': as_of}},
        {**fhsa, 'id': 'p2_fhsa', 'owner': 'p2', 'balance': {'amount': 25_000, 'as_of': as_of},
         'expected_return': 0.10}]
    path = tmp_path / 'input.json'
    path.write_text(json.dumps(doc), encoding='utf-8')
    cfg = SimulationConfig.from_dict(input_contract.load_and_map(str(path)))
    cfg.projection_years = 5

    balances = [[5_000, 25_000]]
    real_step = simulation_state.simulate_year_pure

    def recording_step(*args, **kwargs):
        result, state = real_step(*args, **kwargs)
        store = state.jurisdiction_state['canada']['adult_fhsa']
        assert not any(entry['lifetime_used'] for entry in store.values())
        balances.append([entry['balance'] for entry in store.values()])
        return result, state

    monkeypatch.setattr(simulation_state, 'simulate_year_pure', recording_step)
    FamilySimulation(cfg, adapter=CanadaAdapter(cfg)).run()
    assert len(balances) == 6
    for before, after in zip(balances, balances[1:]):
        for old, new in zip(before, after, strict=True):
            assert 0 < new / old - 1 <= 0.10 + 1e-9, (before, after)


@pytest.mark.parametrize('rates', [(0.03,), (0.09,), (-0.04,), (0.02, 0.09)])
@pytest.mark.parametrize('left', [1.0, 5_000.0, 99_999.0, 100_000.0, 250_000.0])
def test_the_rate_stays_between_the_declared_ones_and_the_households(rates, left):
    each = 100_000.0 / len(rates)
    ctx = SimpleNamespace(
        investment_return=0.06,
        config=SimpleNamespace(account_return_overrides={'tfsa': {
            'override_balance': 100_000.0,
            'weighted_rate_sum': sum(each * r for r in rates)}}))
    rate = _pot_gross_rate(ctx, 'tfsa', left)
    assert min(*rates, 0.06) - 1e-12 <= rate <= max(*rates, 0.06) + 1e-12
