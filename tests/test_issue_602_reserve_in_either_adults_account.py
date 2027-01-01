"""The reserve comes out of the account it's declared in, whoever owns it (#602, R1 and F9).

A reserve in the second adult's RRSP or FHSA was taken from the first adult's. When the
first adult had none, the household silently had no reserve.
"""

import re

import pytest

import input_contract
from contract_errors import ContractAdaptationError
from liquidation_waterfall import summarize_solvency
from next_action import emergency_reserve_shortfall_actions
from objective import compute_after_tax_estate, compute_net_benefit
from simulation_config import SimulationConfig
from simulation_state import SimState
from output_plugins import _print_solvency_report
from test_issue_774_every_account_in_the_estate import account, ran, with_accounts
from test_issue_899_nadult_accumulators import _add_accumulator_adult

RESERVE = 5_000
KINDS = ['rrsp', 'fhsa', 'tfsa']


def household(kind, first, second, reserve_in=None):
    accounts = [account(kind, owner, amount)
                for owner, amount in (('p1', first), ('p2', second)) if amount is not None]
    doc = with_accounts(*accounts, reserve_in=reserve_in)
    if first is None:  # the example's own account would stay
        doc['accounts'] = [a for a in doc['accounts'] if a['id'] != f'p1_{kind}']
    return doc


def balances(kind, year):
    return getattr(year, f'primary_{kind}'), getattr(year, f'spouse_{kind}')


@pytest.mark.parametrize('kind', KINDS)
@pytest.mark.parametrize('owner,left', [('p1', (95_000, 100_000)), ('p2', (100_000, 95_000))])
def test_the_reserve_leaves_its_owners_account(kind, owner, left):
    year = ran(household(kind, 100_000, 100_000, reserve_in=f'{owner}_{kind}'))[0][-1]
    assert year.emergency_reserve_balance == pytest.approx(RESERVE)
    assert balances(kind, year) == pytest.approx(left)


@pytest.mark.parametrize('first', [0, None], ids=['empty', 'not_declared'])
@pytest.mark.parametrize('kind', KINDS)
def test_the_second_adult_can_hold_it_alone(kind, first):
    year = ran(household(kind, first, 100_000, reserve_in=f'p2_{kind}'))[0][-1]
    assert year.emergency_reserve_balance == pytest.approx(RESERVE)
    assert balances(kind, year) == pytest.approx((0, 95_000))


@pytest.mark.parametrize('score', [
    lambda results, cfg: compute_after_tax_estate(results, cfg).net_estate,
    compute_net_benefit], ids=['estate', 'net_benefit'])
@pytest.mark.parametrize('kind', ['rrsp', 'fhsa'])
def test_its_owner_pays_the_tax_at_death(kind, score):
    """The two balances put the adults in different brackets, and setting money aside
    in an account changes neither its value nor its tax."""
    apart = score(*ran(household(kind, 20_000, 300_000, reserve_in=f'p2_{kind}')))
    together = score(*ran(household(kind, 20_000, 300_000)))
    assert apart == pytest.approx(together, abs=0.01)


@pytest.mark.parametrize('kind', KINDS)
def test_the_owner_survives_a_save_and_a_reload(kind):
    doc = household(kind, 100_000, 100_000, reserve_in=f'p2_{kind}')
    cfg = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    again = SimulationConfig.from_dict(cfg.to_dict())
    assert again.emergency_reserve_held_in == f'{kind}_spouse'


@pytest.mark.parametrize('kind', KINDS)
def test_an_account_that_holds_less_than_the_target(kind, capsys):
    """Six months are 30,000, and the account holds 20,000: four months, all of it
    set aside. The report shows the months covered, and what is missing."""
    doc = household(kind, 100_000, 20_000, reserve_in=f'p2_{kind}')
    doc['assumptions']['emergency_reserve']['target_months'] = 6
    results = ran(doc)[0]
    assert results[-1].emergency_reserve_balance == pytest.approx(20_000)
    assert balances(kind, results[-1]) == pytest.approx((100_000, 0))

    _print_solvency_report([{'label': 'as declared', 'solvency': summarize_solvency(results)}])
    assert re.search(r'as declared +4\.0 mo', capsys.readouterr().out)
    action, = emergency_reserve_shortfall_actions(doc)
    assert f"'p2_{kind}': you are 2.0 months short of the 6 months" in action.what


def written_by_hand(held_in, *without):
    """A config no document gives: each adult has 100,000 of each kind, and the
    named members or FHSAs are taken out."""
    doc = with_accounts(*(account(kind, owner, 100_000)
                          for kind in KINDS for owner in ('p1', 'p2')), reserve_in='p1_tfsa')
    cfg = input_contract.to_internal_config(doc)
    members = cfg['family']['members']
    for member in members:
        if f"{member['role']}_fhsa" in without:
            del member['fhsa_balance']
            member.pop('fhsa_room_accumulated', None)
    cfg['family']['members'] = [m for m in members if m['role'] not in without]
    cfg['assumptions']['emergency_reserve']['held_in'] = held_in
    return SimulationConfig.from_dict(cfg)


@pytest.mark.parametrize('held_in,without,owner', [
    ('fhsa_spouse', 'spouse_fhsa', 'spouse'),
    ('fhsa', 'primary_fhsa', 'primary'),
    ('fhsa_spouse', 'spouse', 'spouse'),
    ('rrsp_spouse', 'spouse', 'spouse'),
    ('tfsa_spouse', 'spouse', 'spouse')])
def test_an_account_that_its_owner_does_not_have_is_refused(held_in, without, owner):
    """It came out of the other adult's FHSA, or nothing was set aside."""
    with pytest.raises(ValueError, match=f"'{held_in}', but the {owner} has no such account"):
        SimState.initial(written_by_hand(held_in, without))


def reserve_of_someone_else(owner, kind):
    doc = with_accounts(account('rrsp', 'p1', 100_000), account('fhsa', 'p1', 100_000),
                        reserve_in='p1_tfsa')
    if owner == 'ac':
        doc = _add_accumulator_adult(doc)
    if (owner, kind) not in (('ac', 'tfsa'), ('ac', 'rrsp')):
        doc['accounts'].append({**account(kind, 'p1', 100_000), 'id': f'{owner}_{kind}',
                                'owner': owner, 'beneficiary': None})
    doc['assumptions']['emergency_reserve']['held_in'] = f'{owner}_{kind}'
    return doc


@pytest.mark.parametrize('held_in', ['p1_tfsa', None], ids=['in_the_couples', 'in_none'])
@pytest.mark.parametrize('owner,kind', [
    ('ac', 'tfsa'), ('ac', 'rrsp'), ('ac', 'non_reg'),
    ('ca', 'tfsa'), ('ca', 'rrsp'), ('ca', 'fhsa'), ('ca', 'non_reg')])
def test_a_reserve_in_someone_elses_account_loads_once_corrected(owner, kind, held_in):
    """It came out of the couple's money. The message gives both corrections."""
    doc = reserve_of_someone_else(owner, kind)
    with pytest.raises(ContractAdaptationError,
                       match=f"'{owner}_{kind}', which belongs to '{owner}'.*held_in: null"):
        input_contract.to_internal_config(doc)
    doc['assumptions']['emergency_reserve']['held_in'] = held_in
    assert ran(doc)[0][-1].emergency_reserve_balance == pytest.approx(RESERVE)


def shared(*owners):
    doc = with_accounts(reserve_in='joint_nonreg')
    pot = next(a for a in doc['accounts'] if a['id'] == 'joint_nonreg')
    pot['balance']['amount'] = pot['acb'] = 100_000
    pot['owner'] = {'joint': [{'person': person, 'pct': pct} for person, pct in owners]}
    return doc


@pytest.mark.parametrize('owners,primary_share', [
    ([('p1', 0.5), ('ca', 0.5)], 1.0),
    ([('p2', 0.5), ('ca', 0.5)], 0.0),
    ([('p1', 0.25), ('p2', 0.25), ('ca', 0.5)], 0.5),
    ([('p1', 0.6), ('p2', 0.2), ('ca', 0.2)], 0.75)])
def test_an_account_shared_with_someone_else_loads(owners, primary_share):
    """The couple's own shares decide whose rate taxes the interest."""
    cfg = SimulationConfig.from_dict(input_contract.to_internal_config(shared(*owners)))
    assert cfg.emergency_reserve_primary_share == pytest.approx(primary_share)
    assert ran(shared(*owners))[0][-1].emergency_reserve_balance == pytest.approx(RESERVE)


def test_an_account_shared_only_by_others_is_refused():
    with pytest.raises(ContractAdaptationError, match="belongs to 'ca' and 'cb'"):
        input_contract.to_internal_config(shared(('ca', 0.5), ('cb', 0.5)))
