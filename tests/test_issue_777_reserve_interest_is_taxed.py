"""The interest of a reserve held outside a registered account is taxed each year (#777).

It grew at its full rate wherever it was held, though the input's own description of
`held_in` says that a non-registered account is taxed on its yield.
"""

import pytest

import input_contract
import model_fidelity
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_774_every_account_in_the_estate import account, with_accounts

RESERVE, RATE = 5_000, 0.04


def document(held_in, owner=None):
    """One month of 60,000 a year is set aside, so the reserve starts at 5,000."""
    doc = with_accounts(account('rrsp', 'p1', 100_000), account('fhsa', 'p1', 20_000),
                        reserve_in='p1_tfsa')
    doc['assumptions']['emergency_reserve'].update(held_in=held_in, rate=RATE)
    pot = next(a for a in doc['accounts'] if a['kind'] == 'non_reg')
    pot['balance']['amount'] = pot['acb'] = 50_000
    if owner is not None:
        pot['owner'] = owner
    return doc


def first_year(held_in, owner=None):
    cfg = SimulationConfig.from_dict(
        input_contract.to_internal_config(document(held_in, owner)))
    cfg.projection_years = 1
    return FamilySimulation(cfg).run()[0]


@pytest.mark.parametrize('held_in', ['p1_tfsa', 'p1_rrsp', 'p1_fhsa'])
def test_a_registered_reserve_keeps_all_its_interest(held_in):
    assert first_year(held_in).emergency_reserve_balance == pytest.approx(
        RESERVE * (1 + RATE), abs=0.01)


@pytest.mark.parametrize('held_in,owner,primary_share', [
    ('joint_nonreg', None, 0.5),
    ('joint_nonreg', 'p1', 1.0),
    ('joint_nonreg', 'p2', 0.0),
    (None, None, 0.5),
], ids=['joint', 'first_adult', 'second_adult', 'outside_every_account'])
def test_any_other_reserve_pays_its_owners_tax(held_in, owner, primary_share):
    year = first_year(held_in, owner=owner)
    assert year.primary_marginal > year.spouse_marginal > 0.25
    rate = (primary_share * year.primary_marginal
            + (1 - primary_share) * year.spouse_marginal)
    assert year.emergency_reserve_balance == pytest.approx(
        RESERVE + RESERVE * RATE * (1 - rate), abs=0.01)


def test_the_owners_survive_a_save_and_a_reload():
    doc = document('joint_nonreg', owner='p2')
    cfg = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    assert cfg.emergency_reserve_primary_share == 0.0
    again = SimulationConfig.from_dict(cfg.to_dict())
    assert again.emergency_reserve_primary_share == 0.0


def without_a_share(held_in):
    """A config written by hand can leave out who owns the reserve. A document can't."""
    cfg = input_contract.to_internal_config(document(held_in))
    del cfg['assumptions']['emergency_reserve']['primary_share']
    cfg = SimulationConfig.from_dict(cfg)
    cfg.projection_years = 1
    return cfg


@pytest.mark.parametrize('held_in', ['joint_nonreg', None])
def test_a_couple_has_to_say_who_owns_it(held_in):
    """All of its interest was taxed to the first adult."""
    with pytest.raises(ValueError, match='emergency_reserve.primary_share'):
        FamilySimulation(without_a_share(held_in)).run()


def test_a_registered_reserve_needs_no_share():
    year = FamilySimulation(without_a_share('p1_tfsa')).run()[0]
    assert year.emergency_reserve_balance == pytest.approx(RESERVE * (1 + RATE), abs=0.01)


def test_the_report_can_be_written_without_a_share():
    notes = model_fidelity.active_approximations(without_a_share(None).to_dict())
    assert 'reserve_outside_every_account_is_shared_equally' not in [a.id for a in notes]


def test_the_report_says_when_the_owner_is_assumed():
    def told(held_in):
        cfg = input_contract.to_internal_config(document(held_in))
        return 'reserve_outside_every_account_is_shared_equally' in [
            a.id for a in model_fidelity.active_approximations(cfg)]
    assert [told(None), told('joint_nonreg'), told('p1_tfsa')] == [True, False, False]
