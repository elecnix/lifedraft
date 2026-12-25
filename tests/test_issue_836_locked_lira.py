"""Issue #836: a LIRA pays for nothing until it becomes a LIF.

Retraite Québec: a LIRA can't pay out income. It can be turned into a LIF, whose yearly
withdrawal has a minimum, and a maximum before 55 in Quebec or at any age elsewhere.
"""

import copy
import json
from pathlib import Path

import pytest

import input_contract
from countries.canada.locked_in_account import lif_maximum_withdrawal
from countries.canada.retirement_transition import (
    DRAWDOWN_ORDER_CANDIDATES,
    plan_drawdown_net,
)
from contract_errors import ContractAdaptationError
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from trajectory_invariants import (
    check_drawdown_meets_net_target,
    check_drawdown_shortfall_surfaced,
)
from year_result import YearResult

EXAMPLE = (Path(__file__).resolve().parent.parent
           / 'examples/lifedraft/single-run-two-adult/input.json')
TIME_STEPS = pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
ORDERS = pytest.mark.parametrize(
    'order', [c['order'] for c in DRAWDOWN_ORDER_CANDIDATES],
    ids=[c['id'] for c in DRAWDOWN_ORDER_CANDIDATES])
SPENDING = 60_000


def _document():
    return json.loads(EXAMPLE.read_text())


def _run(tmp_path, order, time_step, *, converts=None, jurisdiction='quebec', born=1966,
         years=4):
    """The shipped couple, both born in ``born`` and retired in 2026, with 300,000 in a LIRA, 30,000 in
    one TFSA and no other savings to draw on. Nothing grows."""
    doc = _document()
    doc['assumptions'].update(time_step=time_step, return_model={'type': 'fixed', 'rate': 0})
    doc['assumptions']['retirement']['spending_target'] = SPENDING
    for person in doc['people']:
        if person['id'] in ('p1', 'p2'):
            person['birth_date'] = f'{born}-01-02'
            person['incomes'] = []
    for choice in doc['decisions']['retirement_age']:
        choice['candidate_ages'] = [60]
    for account in doc['accounts']:
        if account['kind'] in ('rrsp', 'spousal_rrsp', 'tfsa', 'non_reg', 'fhsa', 'lsif'):
            account['balance']['amount'] = 30_000 if account['id'] == 'p1_tfsa' else 0
            if account.get('acb') is not None:
                account['acb'] = 0
        if account['kind'] == 'lira':
            account['balance']['amount'] = 300_000
            account['lira'].update(conversion_date=converts, jurisdiction=jurisdiction)
    path = tmp_path / 'household.json'
    path.write_text(json.dumps(doc))
    cfg = input_contract.load_and_map(str(path))
    cfg['retirement']['drawdown_order'] = order
    config = SimulationConfig.from_dict(cfg)
    config.projection_years = years
    return FamilySimulation(config).run()


@TIME_STEPS
@ORDERS
def test_a_locked_lira_pays_for_nothing(tmp_path, order, time_step):
    years = _run(tmp_path, order, time_step)
    assert [y.lira_balance for y in years] == pytest.approx([300_000] * 4)


@TIME_STEPS
@ORDERS
def test_the_spending_it_cannot_pay_is_reported(tmp_path, order, time_step):
    """A locked LIRA isn't money left to spend, so what is missing is a shortfall."""
    for year in _run(tmp_path, order, time_step):
        missing = year.drawdown_net_target - year.drawdown_net_delivered
        assert missing > 40_000
        assert year.drawdown_shortfall == pytest.approx(missing, abs=1)


@TIME_STEPS
@ORDERS
def test_it_pays_from_the_year_it_converts(tmp_path, order, time_step):
    years = _run(tmp_path, order, time_step, converts='2028-03-01')
    assert [y.lira_balance for y in years] == pytest.approx([300_000, 300_000, 0, 0])
    assert years[1].drawdown_shortfall > 40_000
    assert years[2].drawdown_shortfall == 0
    assert years[2].drawdown_net_delivered == pytest.approx(years[2].drawdown_net_target, abs=1)
    assert 300_000 - years[2].lif_balance > years[2].drawdown_net_target - 1_000


@TIME_STEPS
@ORDERS
def test_a_federal_lif_pays_no_more_than_its_maximum(tmp_path, order, time_step):
    """It converts in 2027, the year its owner turns 71."""
    years = _run(tmp_path, order, time_step, jurisdiction='federal', born=1956)
    assert years[0].lira_balance == pytest.approx(300_000)
    opening = 300_000
    for calendar_year, year in enumerate(years[1:], start=2027):
        most = lif_maximum_withdrawal(opening, calendar_year - 1956 - 1, calendar_year,
                                      jurisdiction='federal')
        assert opening - year.lif_balance == pytest.approx(most, abs=1)
        assert year.drawdown_net_delivered < year.drawdown_net_target - 5_000
        opening = year.lif_balance


REFUSAL = ("assumptions.retirement.drawdown_order names 'lira', but no money can come out of "
           "a LIRA before it becomes a LIF. Write 'lif' instead.")
EARLIER = (" To use the money before the year its owner turns 71, give the LIRA a "
           "conversion_date ({}).")


@pytest.mark.parametrize('liras, message', [
    ([], REFUSAL),
    ([('quebec', None)], REFUSAL + EARLIER.format('lira_0')),
    ([('federal', None)], REFUSAL),
    ([('ontario', None)], REFUSAL),
    ([('quebec', '2040-03-01')], REFUSAL),
    ([('quebec', None), ('quebec', None)], REFUSAL + EARLIER.format('lira_0, lira_1')),
], ids=['no-lira', 'quebec', 'federal', 'ontario', 'dated', 'two-undated'])
def test_an_order_that_names_the_lira_is_refused(tmp_path, liras, message):
    """Only Quebec's rules let the program convert a LIRA early, and a LIRA that already
    has a date needs no advice."""
    doc = _document()
    doc['assumptions']['retirement']['drawdown_order'] = ['tfsa', 'lira']
    shipped = next(a for a in doc['accounts'] if a['kind'] == 'lira')
    doc['accounts'].remove(shipped)
    for n, (jurisdiction, date) in enumerate(liras):
        account = copy.deepcopy(shipped)
        account['id'] = f'lira_{n}'
        account['lira'].update(jurisdiction=jurisdiction, conversion_date=date)
        doc['accounts'].append(account)
    path = tmp_path / 'household.json'
    path.write_text(json.dumps(doc))
    with pytest.raises(ContractAdaptationError) as refused:
        input_contract.load_and_map(str(path))
    assert str(refused.value) == message


def test_an_order_built_in_code_that_names_the_lira_is_refused():
    with pytest.raises(ValueError, match="names 'lira'.*Use 'lif'"):
        plan_drawdown_net(1_000, ['lira'], {}, non_reg_balance=0, non_reg_acb=0,
                          marginal_rate=0.3)


def test_the_yearly_checks_do_not_count_a_locked_lira():
    year = YearResult(year=0, lira_balance=300_000, drawdown_net_target=40_000)
    assert check_drawdown_meets_net_target([year], {}) == []
    assert len(check_drawdown_shortfall_surfaced([year], {})) == 1
