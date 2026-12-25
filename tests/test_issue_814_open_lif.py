"""Issue #814: a life income fund (LIF) declared as already open pays from the first year.

A minimum is due every year after the year the fund is set up (CRA circular IC78-18,
paragraph 10), on the balance and the age at the beginning of the year (paragraph 11).
Below 71 the factor is 1 / (90 - age); 71 and over is the CRA's table.
"""

import copy
import json
from pathlib import Path

import pytest

import input_contract
from contract_errors import ContractAdaptationError
from simulation import FamilySimulation
from simulation_config import SimulationConfig

START = 2026
RATE = 0.06
EXAMPLE = (Path(__file__).resolve().parent.parent
           / 'examples/lifedraft/single-run-two-adult/input.json')
TIME_STEPS = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])


def _account(kind, balance=100_000, opened=None, owner='p2', **declared):
    return {'kind': kind, 'balance': balance, 'date': opened, 'owner': owner,
            'declared': declared}


def _run(tmp_path, *accounts, age_reached=65, time_step='yearly', years=8):
    """The shipped household with these locked-in accounts in place of its own. Both
    adults reach ``age_reached`` in 2026, unless it gives an age for each."""
    doc = json.loads(EXAMPLE.read_text())
    doc['assumptions'].update(time_step=time_step,
                              return_model={'type': 'fixed', 'rate': RATE})
    lira = next(a for a in doc['accounts'] if a['kind'] == 'lira')
    ages = age_reached if isinstance(age_reached, dict) else dict.fromkeys(
        ('p1', 'p2'), age_reached)
    for person in doc['people']:
        if person['id'] in ages:
            person['birth_date'] = f"{START - ages[person['id']]}-09-02"
    doc['accounts'].remove(lira)
    for n, declared in enumerate(accounts):
        account = copy.deepcopy(lira)
        account.update(id=f'locked_{n}', kind=declared['kind'], owner=declared['owner'],
                       holdings=[], **declared['declared'])
        account['balance']['amount'] = declared['balance']
        account['lira']['conversion_date'] = declared['date']
        doc['accounts'].append(account)
    path = tmp_path / 'household.json'
    path.write_text(json.dumps(doc))
    config = SimulationConfig.from_dict(input_contract.load_and_map(str(path)))
    config.projection_years = years
    return FamilySimulation(config).run()


@TIME_STEPS
@pytest.mark.parametrize('age_reached, factor', [(65, 1 / 26), (72, 0.0528), (80, 0.0658)])
def test_an_open_lif_pays_its_minimum_from_the_first_year(
        tmp_path, time_step, age_reached, factor):
    first = _run(tmp_path, _account('lif'), age_reached=age_reached,
                 time_step=time_step, years=1)[0]
    assert first.lif_withdrawal == pytest.approx(100_000 * factor, abs=0.01)
    assert first.lira_balance == 0.0
    assert first.lif_balance > 0.0


@TIME_STEPS
def test_a_lira_stays_locked_until_its_owner_turns_71(tmp_path, time_step):
    years = _run(tmp_path, _account('lira'), time_step=time_step)
    assert [y.lif_withdrawal > 0 for y in years] == [False] * 7 + [True]
    assert [y.lif_balance > 0 for y in years] == [False] * 6 + [True] * 2
    assert years[0].lira_balance == pytest.approx(100_000 * (1 + RATE))


@TIME_STEPS
@pytest.mark.parametrize('opened, pays', [('2026-01-15', False), ('2025-12-15', True)])
def test_the_year_it_opens_has_no_minimum(tmp_path, time_step, opened, pays):
    first, second = _run(tmp_path, _account('lif', opened=opened), time_step=time_step,
                         years=2)
    assert (first.lif_withdrawal > 0) is pays
    assert first.lira_balance == 0.0
    assert first.lif_balance == pytest.approx(
        (100_000 - first.lif_withdrawal) * (1 + RATE), abs=0.01)
    assert second.lif_withdrawal == pytest.approx(first.lif_balance / 25, abs=0.01)


def test_a_lif_that_opens_later_is_refused(tmp_path):
    with pytest.raises(ContractAdaptationError, match="locked_0.*lif.*2028-03-01"):
        _run(tmp_path, _account('lif', opened='2028-03-01'))


def test_two_lifs_must_agree_on_whether_a_minimum_is_due(tmp_path):
    with pytest.raises(ContractAdaptationError, match="locked_0.*locked_1"):
        _run(tmp_path, _account('lif', opened='2026-01-15'), _account('lif'))


@TIME_STEPS
@pytest.mark.parametrize('lif_owner', ['p2', 'p1'], ids=['same-adult', 'couple'])
def test_a_lif_pays_while_a_lira_waits_and_they_join_later(tmp_path, time_step, lif_owner):
    """The two together hold and pay what each does on its own, in every year. The LIRA
    converts in 2028."""
    lif = _run(tmp_path, _account('lif', 60_000), time_step=time_step, years=6)
    lira = _run(tmp_path, _account('lira', 40_000, '2028-03-01'), time_step=time_step, years=6)
    both = _run(tmp_path, _account('lif', 60_000, owner=lif_owner),
                _account('lira', 40_000, '2028-03-01'), time_step=time_step, years=6)
    assert lira[1].lira_balance > 0 == lira[2].lira_balance
    for one, other, year in zip(lif, lira, both):
        for name in ('lif_withdrawal', 'lif_balance', 'lira_balance'):
            assert getattr(year, name) == pytest.approx(
                getattr(one, name) + getattr(other, name), abs=0.01), (year.year, name)


def test_a_couple_of_different_ages_is_refused(tmp_path):
    """The program holds a single locked-in balance, so it can't use two ages."""
    with pytest.raises(ContractAdaptationError, match="disagree on owner birth year"):
        _run(tmp_path, _account('lif', owner='p1'), _account('lira'),
             age_reached={'p1': 68, 'p2': 65})


def test_a_return_declared_on_one_account_counts_for_its_share(tmp_path):
    """The LIF, 60,000 of the 100,000, is declared at 1%: 3% for the two together."""
    first = _run(tmp_path, _account('lif', 60_000, opened='2026-01-15', expected_return=0.01),
                 _account('lira', 40_000), years=1)[0]
    assert first.lif_balance == pytest.approx(60_000 * 1.03, abs=0.01)
    assert first.lira_balance == pytest.approx(40_000 * 1.03, abs=0.01)


@pytest.mark.parametrize('lira', [0, 40_000], ids=['alone', 'beside-a-lira'])
def test_the_first_year_can_draw_up_to_the_maximum(tmp_path, monkeypatch, lira):
    """On the LIF's balance of January 1 alone: the LIRA is still locked."""
    from countries.canada.locked_in_account import lif_maximum_withdrawal
    from rule_registry import RULES

    seen = []
    rule = RULES['lira_lif']

    def record(ws, ctx):
        fired = rule(ws, ctx)
        seen.append(ws.lif_maximum_withdrawal)
        return fired

    monkeypatch.setitem(RULES, 'lira_lif', record)
    accounts = [_account('lif', 60_000)] + ([_account('lira', lira)] if lira else [])
    _run(tmp_path, *accounts, years=1)
    # The owner is 64 on January 1.
    assert seen == [pytest.approx(
        lif_maximum_withdrawal(60_000, 64, START, jurisdiction='quebec'), abs=0.01)]
    assert seen[0] > 60_000 / 26
