"""Issue #602, step 1: one interface for accounts, where every account names its owners.

The first half reads real households through it: a document goes through the
engine, and each account comes back with its own person's balance. The second
half checks the methods that change a collection, on small hand-written stores.
Figures are fabricated round numbers (DP#4/DP#15).
"""
import dataclasses
import json
import os
import sys

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)

import contract_people
import input_contract
import simulation_state
from owned_accounts import Group, Kind, Limits, OwnedAccounts
from simulation import FamilySimulation
from simulation_config import SimulationConfig

COUPLE, EXTRA, CHILDREN = Group.COUPLE, Group.EXTRA_ADULTS, Group.CHILDREN
# The balance of a standalone labour-sponsored fund never enters the projection
# (#643). This is the only kind that is lost: when it is fixed, or when another
# kind goes missing, the tests that use this fail.
NOT_HELD = {'lsif'}
COUPLE_CONFIG = SimulationConfig(family_members=[
    {'id': 'p1', 'role': 'primary'}, {'id': 'p2', 'role': 'spouse'}])
EXAMPLES = os.path.join(ROOT, 'examples', 'lifedraft')


def _document():
    with open(os.path.join(EXAMPLES, 'single-run-two-adult', 'input.json')) as fh:
        return json.load(fh)


def _config(doc):
    return SimulationConfig.from_dict(input_contract.to_internal_config(doc))


def _opening(config):
    return OwnedAccounts.from_state(simulation_state.SimState.initial(config), config)


def _by_owner(accounts, group, kind):
    return {a.owners: a.balance for a in accounts.each(group, kind)}


# ── Reading a household ──────────────────────────────────────────────────────

def test_every_declared_balance_is_found_under_its_owner():
    doc = _document()
    del doc['assumptions']['emergency_reserve']  # it is carved out of the TFSA it is held in
    declared = {}
    for account in doc['accounts']:
        key = (account['kind'], account['owner'] if isinstance(account['owner'], str) else None)
        declared[key] = declared.get(key, 0) + account['balance']['amount']
    accounts = _opening(_config(doc))

    # Every kind that names one owner comes back under that owner.
    found = {(a.kind.value, a.owners[0][0]): a.balance
             for a in accounts.each(COUPLE) if a.owners and a.balance}
    joint = {(kind, None) for kind in ('non_reg', 'resp')}
    assert found == {key: amount for key, amount in declared.items()
                     if key not in joint and key[0] not in NOT_HELD}
    # And every kind adds up to what was declared, except the ones not held.
    totals = {}
    for (kind, _), amount in declared.items():
        totals[kind] = totals.get(kind, 0) + amount
    held = {kind.value: accounts.total(COUPLE, kind) for kind in Kind}
    assert {kind for kind, amount in totals.items() if held.get(kind) != pytest.approx(amount)} == NOT_HELD


def test_every_kind_a_document_may_declare_is_held():
    """Only the kinds that the adapter refuses, and NOT_HELD, may be missing."""
    with open(os.path.join(ROOT, 'schema', 'countries', 'canada', 'input_schema.json')) as fh:
        declarable = set(json.load(fh)['$defs']['account_kind']['enum'])
    accepted = declarable - contract_people._ENGINE_UNREPRESENTABLE_KINDS
    assert accepted - {kind.value for kind in Kind} == NOT_HELD


def test_a_pot_whose_owners_are_not_recorded_cannot_be_read_as_nobodys():
    """``owners`` is None there, and a loop over None raises. An empty tuple
    would let a rule tax nobody, in silence."""
    accounts = _opening(_config(_document()))
    (pot,) = accounts.each(COUPLE, Kind.NON_REG)
    assert pot.owners is None
    with pytest.raises(TypeError):
        list(pot.owners)


@pytest.mark.parametrize('monthly', [False, True], ids=['yearly', 'monthly'])
def test_the_accounts_add_up_to_the_reported_assets_every_year(monthly, monkeypatch):
    states = []
    real = simulation_state.simulate_year_pure

    def record(*args, **kwargs):
        out = real(*args, **kwargs)
        states.append(out[1])
        return out
    monkeypatch.setattr(simulation_state, 'simulate_year_pure', record)

    doc = _document()
    doc['assumptions']['time_step'] = 'monthly' if monthly else 'yearly'
    config = _config(doc)
    results = FamilySimulation(config).run()
    assert len(states) == len(results) > 40
    for result, state in zip(results, states):
        canada = state.jurisdiction_state['canada']
        outside = (canada['sm_investment_balance'] + state.emergency_reserve_balance
                   + state.deposit_product_balance + sum(state.property_equities))
        accounts = OwnedAccounts.from_state(state, config)
        assert accounts.total(COUPLE) + outside == pytest.approx(result.total_assets)
        assert state.total_assets() == pytest.approx(result.total_assets)


def _stores(**canada):
    return simulation_state.SimState(jurisdiction_state={'canada': canada})


def _two_fhsas():
    return _stores(
        adult_rrsp={'p1': {'own': 100, 'own_room': 50, 'spousal_as_annuitant': 0.0},
                    'p2': {'own': 200, 'own_room': 60, 'spousal_as_annuitant': 40}},
        adult_tfsa={'p1': {'balance': 10, 'room': 7}, 'p2': {'balance': 20, 'room': 5}},
        adult_fhsa={
            'p1': {'balance': 1_000, 'room': 8_000, 'lifetime_used': 37_000, 'lifetime_limit': 40_000},
            'p2': {'balance': 2_000, 'room': 6_000, 'lifetime_used': 0, 'lifetime_limit': 40_000}})


def _adults(**own):
    return {'adult_rrsp': {p: {'own': amount, 'own_room': 1, 'spousal_as_annuitant': 0.0}
                           for p, amount in own.items()}}


def _child(base):
    """A child's stored accounts, where no two figures are equal."""
    fields = ('rrsp_balance', 'tfsa_balance', 'fhsa_balance', 'non_reg_balance', 'non_reg_acb',
              'rrsp_room', 'tfsa_room', 'fhsa_room', 'fhsa_lifetime_remaining')
    return {name: base + i for i, name in enumerate(fields)}


def test_an_extra_adult_and_a_child_are_never_counted_with_the_couple():
    config = SimulationConfig(
        family_members=[*COUPLE_CONFIG.family_members, {'id': 'p3', 'role': 'adult'}],
        children=[{'id': 'c1'}, {'id': 'c2'}])
    state = _stores(**_adults(p1=100, p2=200, p3=4_000), child_accounts=[_child(10), _child(50)])
    accounts = OwnedAccounts.from_state(state, config)
    assert accounts.total(COUPLE) == 300
    assert accounts.total(EXTRA) == 4_000
    assert [accounts.capacity(g, Kind.RRSP) for g in Group] == [2, 1, 15 + 55]
    assert [a.balance for a in accounts.each(CHILDREN) if a.owners == (('c2', 1.0),)] == [50, 51, 52, 53]
    assert accounts.each(CHILDREN, Kind.NON_REG)[1].terms.cost_base == 54
    assert (accounts.limits('c2', Kind.TFSA).room, accounts.limits('c2', Kind.FHSA)) == (
        56, Limits(room=57, lifetime_limit=58))
    # The household's own total has always had the extra adults, not the children.
    assert state.total_assets() == 4_300
    assert accounts.total_without_children() == 4_300


def test_an_adult_is_not_the_spouse_because_they_come_second():
    config = SimulationConfig(family_members=[
        {'id': 'p1', 'role': 'primary'}, {'id': 'p3', 'role': 'adult'}])
    accounts = OwnedAccounts.from_state(_stores(**_adults(p1=100, p3=4_000)), config)
    assert (accounts.total(COUPLE), accounts.total(EXTRA)) == (100, 4_000)


def test_a_state_without_canadian_stores_holds_only_the_shared_pots():
    state = simulation_state.SimState(jurisdiction_state={'canada': None}, non_reg_balance=500)
    accounts = OwnedAccounts.from_state(state, COUPLE_CONFIG)
    assert accounts.total(COUPLE) == accounts.total(COUPLE, Kind.NON_REG) == 500


def test_without_a_config_no_group_can_be_read():
    """The state doesn't record who is in the couple, or whose child is whose."""
    accounts = OwnedAccounts.from_state(_two_fhsas())
    for call in (lambda: accounts.total(COUPLE), lambda: accounts.capacity(CHILDREN, Kind.TFSA),
                 lambda: accounts.contribute('tfsa:p1', 1, 'p1')):
        with pytest.raises(ValueError, match='config'):
            call()


@pytest.mark.parametrize('config, state, why', [
    (COUPLE_CONFIG, _stores(**_adults(p1=1, p9=1)), 'p9'),
    # None and a name can't be sorted; the message must still name both.
    (COUPLE_CONFIG, _stores(adult_rrsp={None: _adults(x=1)['adult_rrsp']['x'], **_adults(p9=1)['adult_rrsp']}),
     "None, 'p9'"),
    (COUPLE_CONFIG, _stores(child_accounts=[_child(0)]), 'state holds 1 .* config has 0'),
    # Not "no room": the engine stores an entry for every child, even an empty one.
    (dataclasses.replace(COUPLE_CONFIG, children=[{'id': 'c1'}]), _stores(), 'state holds 0 .* config has 1'),
    (dataclasses.replace(COUPLE_CONFIG, children=[{'id': 'p2'}]), _stores(), 'share an id')])
def test_a_state_that_does_not_match_its_config_is_an_error(config, state, why):
    """Otherwise the money is left out, or lands on someone else."""
    with pytest.raises(ValueError, match=why):
        OwnedAccounts.from_state(state, config)


def test_ids_that_cannot_be_compared_still_give_the_message():
    config = SimulationConfig(family_members=[
        {'id': 'p1', 'role': 'primary'}, {'id': None, 'role': 'a'}, {'id': None, 'role': 'b'}])
    with pytest.raises(ValueError, match='share an id'):
        OwnedAccounts.from_state(_stores(), config)


def test_a_name_is_accepted_and_an_unknown_one_is_an_error():
    """A plain string must never match nothing and read as 0."""
    accounts = OwnedAccounts.from_state(_two_fhsas(), COUPLE_CONFIG)
    assert accounts.total('couple', 'fhsa') == 3_000
    assert accounts.capacity('couple', 'fhsa') == 9_000
    for call in (lambda: accounts.total('spouses'), lambda: accounts.total(COUPLE, 'rrif'),
                 lambda: accounts.capacity(COUPLE, 'rrif')):
        with pytest.raises(ValueError):
            call()


# ── Limits ───────────────────────────────────────────────────────────────────

def test_capacity_takes_the_smaller_limit_of_each_person_then_adds():
    accounts = OwnedAccounts.from_state(_two_fhsas(), COUPLE_CONFIG)
    # p1 has 3,000 of lifetime left, p2 has 6,000 of room. The household totals
    # would allow 14,000.
    assert accounts.capacity(COUPLE, Kind.FHSA) == 9_000
    assert accounts.capacity(COUPLE, Kind.RRSP) == 110


def test_a_spousal_rrsp_uses_the_contributors_rrsp_room():
    accounts = OwnedAccounts.from_state(_two_fhsas(), COUPLE_CONFIG)
    assert accounts.limits('p1', Kind.SPOUSAL_RRSP) == accounts.limits('p1', Kind.RRSP)
    with pytest.raises(ValueError, match='spousal_rrsp'):
        accounts.capacity(COUPLE, Kind.SPOUSAL_RRSP)  # it would count that room twice

    after, booked = accounts.contribute('spousal_rrsp:p2', 80, 'p1')
    assert booked == 50
    assert after.total(COUPLE, Kind.SPOUSAL_RRSP) == 90
    assert after.limits('p1', Kind.RRSP).room == 0
    assert after.limits('p2', Kind.RRSP).room == 60


@pytest.mark.parametrize('kind', [Kind.LIRA, Kind.LIF, Kind.RESP, Kind.NON_REG])
def test_a_kind_without_personal_limits_is_refused(kind):
    accounts = OwnedAccounts.from_state(_two_fhsas(), COUPLE_CONFIG)
    with pytest.raises(ValueError, match=kind.value):
        accounts.limits('p1', kind)
    with pytest.raises(ValueError, match=kind.value):
        accounts.capacity(COUPLE, kind)
    with pytest.raises(ValueError, match=kind.value):
        accounts.fill(kind, 1, ['p1'])


# ── Changing a collection ────────────────────────────────────────────────────

def test_a_contribution_moves_the_balance_and_both_limits_together():
    accounts = OwnedAccounts.from_state(_two_fhsas(), COUPLE_CONFIG)
    after, booked = accounts.contribute('fhsa:p2', 2_500, 'p2')
    assert booked == 2_500
    assert _by_owner(after, COUPLE, Kind.FHSA) == {(('p1', 1.0),): 1_000, (('p2', 1.0),): 4_500}
    assert after.limits('p2', Kind.FHSA) == Limits(room=3_500, lifetime_used=2_500, lifetime_limit=40_000)
    assert after.limits('p1', Kind.FHSA) == accounts.limits('p1', Kind.FHSA)
    assert accounts.total(COUPLE, Kind.FHSA) == 3_000, 'the original must not change'


def test_a_contribution_to_the_non_registered_pot_raises_its_cost_base():
    state = simulation_state.SimState(non_reg_balance=900, non_reg_acb=600)
    after, booked = OwnedAccounts.from_state(state, COUPLE_CONFIG).contribute('non_reg', 100, 'p2')
    (pot,) = after.each(COUPLE, Kind.NON_REG)
    assert (booked, pot.balance, pot.terms.cost_base) == (100, 1_000, 700)


@pytest.mark.parametrize('account, amount, contributor, why', [
    ('tfsa:p2', 1, 'p1', 'own'),          # nobody else's room can be used
    ('spousal_rrsp:p2', 1, 'p2', 'spousal'),  # that is the annuitant, not the contributor
    ('spousal_rrsp:p2', 1, 'p3', 'spousal'),  # nor is it a third adult
    ('spousal_rrsp:p3', 1, 'p1', 'spousal'),  # a third adult is nobody's spouse here
    ('spousal_rrsp:p4', 1, 'p3', 'spousal'),  # two adults outside the couple aren't known to be spouses
    ('lira:p1', 1, 'p1', 'lira'),
    ('tfsa:p1', -1, 'p1', 'negative')])
def test_a_contribution_that_is_not_allowed_is_refused(account, amount, contributor, why):
    """Everyone has RRSP room, so only the rule itself can refuse."""
    config = dataclasses.replace(COUPLE_CONFIG, family_members=[
        *COUPLE_CONFIG.family_members, {'id': 'p3', 'role': 'adult'}, {'id': 'p4', 'role': 'adult'}])
    state = _two_fhsas()
    canada = state.jurisdiction_state['canada']
    for pid in ('p3', 'p4'):
        canada['adult_rrsp'][pid] = {'own': 0, 'own_room': 70, 'spousal_as_annuitant': 0.0}
    canada['adult_lira'] = {'p1': {'balance': 5, 'birth_year': 1970}}
    with pytest.raises(ValueError, match=why):
        OwnedAccounts.from_state(state, config).contribute(account, amount, contributor)


@pytest.mark.parametrize('offered', [0, 2_000, 5_000, 9_000, 20_000])
def test_fill_books_the_smaller_of_the_offer_and_the_capacity(offered):
    accounts = OwnedAccounts.from_state(_two_fhsas(), COUPLE_CONFIG)
    for order in (['p1', 'p2'], ['p2', 'p1']):
        after, booked, left = accounts.fill(Kind.FHSA, offered, order)
        assert sum(booked.values()) == min(offered, 9_000)
        assert left == offered - sum(booked.values())
        assert after.total(COUPLE, Kind.FHSA) == 3_000 + sum(booked.values())
        first = 3_000 if order[0] == 'p1' else 6_000
        assert booked[order[0]] == min(offered, first)


def test_a_negative_amount_is_refused_even_with_nobody_to_fill():
    accounts = OwnedAccounts.from_state(_two_fhsas(), COUPLE_CONFIG)
    with pytest.raises(ValueError, match='negative'):
        accounts.fill(Kind.FHSA, -1, [])


def test_an_account_without_a_lifetime_limit_records_no_lifetime_use():
    accounts = OwnedAccounts.from_state(_two_fhsas(), COUPLE_CONFIG)
    after, _ = accounts.contribute('tfsa:p1', 3, 'p1')
    assert after.limits('p1', Kind.TFSA) == Limits(room=4)


def test_a_missing_lifetime_limit_is_the_one_set_by_law():
    state = _stores(adult_fhsa={'p1': {'balance': 0, 'room': 8_000}})
    assert OwnedAccounts.from_state(state, COUPLE_CONFIG).limits('p1', Kind.FHSA).lifetime_limit == 40_000


def test_a_new_balance_or_new_limits_change_one_entry_only():
    accounts = OwnedAccounts.from_state(_two_fhsas(), COUPLE_CONFIG)
    grown = accounts.with_balance('tfsa:p2', 21)
    assert grown.total(COUPLE, Kind.TFSA) == 31
    assert grown.total(COUPLE) == accounts.total(COUPLE) + 1
    assert grown.limits('p2', Kind.TFSA) == accounts.limits('p2', Kind.TFSA)

    january = accounts.with_limits('p2', Kind.TFSA, Limits(room=7_005))
    assert january.capacity(COUPLE, Kind.TFSA) == 7_012
    assert january.total(COUPLE) == accounts.total(COUPLE)


def test_a_new_balance_is_refused_for_non_registered_money():
    """After a withdrawal, the old cost base would hide part of the taxable gain."""
    state = simulation_state.SimState(non_reg_balance=1_000, non_reg_acb=800)
    with pytest.raises(ValueError, match='cost base'):
        OwnedAccounts.from_state(state, COUPLE_CONFIG).with_balance('non_reg', 500)


def test_an_unknown_account_or_person_is_an_error():
    accounts = OwnedAccounts.from_state(_two_fhsas(), COUPLE_CONFIG)
    for call in (lambda: accounts.with_balance('tfsa:p9', 1),
                 lambda: accounts.with_limits('p9', Kind.TFSA, Limits(room=1)),
                 lambda: accounts.limits('p9', Kind.TFSA),
                 lambda: accounts.contribute('fhsa:p9', 1, 'p9'),
                 lambda: accounts.contribute('non_reg', 1, 'p9'),
                 lambda: accounts.fill(Kind.TFSA, 1, ['p9'])):
        with pytest.raises(KeyError, match='p9'):
            call()


def test_a_locked_in_account_keeps_what_only_it_has():
    state = _stores(
        adult_lira={'p2': {'balance': 5, 'birth_year': 1970, 'jurisdiction': 'quebec',
                           'reference_rate': 0.05, 'conversion_year': 2030}},
        adult_lif={'p2': {'balance': 6, 'birth_year': 1970, 'jurisdiction': 'quebec',
                          'reference_rate': 0.05}},
        resp_balances=[30], resp_contributions=[20], resp_cesg=[4], resp_qesi=[2])
    accounts = OwnedAccounts.from_state(state, COUPLE_CONFIG)
    (lira,), (lif,), (resp,) = (accounts.each(COUPLE, k) for k in (Kind.LIRA, Kind.LIF, Kind.RESP))
    assert (lira.owners, lira.terms.birth_year, lira.terms.conversion_year) == ((('p2', 1.0),), 1970, 2030)
    assert (lif.terms.jurisdiction, lif.terms.reference_rate) == ('quebec', 0.05)
    assert (resp.terms.contributions, resp.terms.cesg, resp.terms.qesi) == (20, 4, 2)
