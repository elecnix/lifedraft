"""Issue #893: per-adult FHSA CONTRIBUTION/allocation + LIRA/LIF 2-owner
conversion -- the Step 4 (#700/#704) follow-up.

Step 4 landed the per-adult FHSA/LIRA/LIF STORES (keyed by entity id, primary
first) plus a growth pass, but left two behaviours single-slot:

  1. FHSA CONTRIBUTION: only slot 0 (the primary) was funded/room-allocated; a
     second adult's FHSA compounded but took no new contribution and accrued no
     room. This fixes that -- the household FHSA budget (now sized against
     what every owner can take, #588) fills slot 0 first, then spills the remainder
     into each further owner's OWN FHSA, capped to that owner's OWN room and
     lifetime limit, with each owner's room re-accruing the annual limit.

  2. LIRA -> LIF CONVERSION: only slot 0 converted at the statutory age; a
     further owner's LIRA was carried flat (no growth, no conversion). This adds
     a pure per-owner conversion pass so EACH further owner's CRI/LIRA grows and
     converts to a LIF at ITS OWN birth-year-driven age (or elected year), using
     its own reference rate and jurisdiction.

Isomorphism note: both paths are no-ops for a household with <=1 owner of each
kind (the golden path) -- slot 0 keeps the byte-identical single-slot compute
and the further-owner passes have no slot to touch. Guarded by
test_golden_trajectory_581.
"""
from countries.canada.adapter import CanadaAdapter  # registers the LIF provider
from owned_accounts import Group, Kind, OwnedAccounts
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from simulation_state import SimState
from strategy import AllocationStrategy
from canada_state_accessors import (
    step_further_fhsa_owners, convert_further_adult_locked_in, _canada_fhsa_limits,
)

_LIFETIME = _canada_fhsa_limits()[2]


# ── per-owner FHSA contribution/allocation (step_further_fhsa_owners) ────────

def _two_fhsa_prior():
    return {
        'primary': {'balance': 0.0, 'room': 8_000.0,
                    'lifetime_used': 0.0, 'lifetime_limit': _LIFETIME},
        'spouse': {'balance': 0.0, 'room': 8_000.0,
                   'lifetime_used': 0.0, 'lifetime_limit': _LIFETIME},
    }


def _spouse_only(store):
    """The owners after the first, as the ``fhsa`` rule receives them."""
    return {'spouse': store['spouse']}


def test_further_adult_fhsa_receives_a_contribution_against_its_own_room():
    """What the primary could not absorb of the household budget funds the
    spouse's OWN FHSA up to the spouse's OWN room, and that room re-accrues."""
    new, booked = step_further_fhsa_owners(
        _spouse_only(_two_fhsa_prior()), contribution=8_000.0, growth=0.0, annual_limit=8_000.0)
    assert new['spouse']['balance'] == 8_000.0
    assert new['spouse']['lifetime_used'] == 8_000.0
    assert new['spouse']['room'] == 8_000.0  # 8000 - 8000 used, + 8000 annual
    assert booked == 8_000.0


def test_further_adult_fhsa_contribution_is_capped_by_its_own_lifetime():
    prior = _two_fhsa_prior()
    prior['spouse']['lifetime_used'] = _LIFETIME - 2_000.0  # only 2k of room left
    new, booked = step_further_fhsa_owners(
        _spouse_only(prior), contribution=8_000.0, growth=0.0, annual_limit=8_000.0)
    assert new['spouse']['balance'] == 2_000.0
    assert booked == 2_000.0  # not the 8,000 offered
    assert new['spouse']['lifetime_used'] == _LIFETIME


def test_further_adult_fhsa_with_no_overflow_only_grows():
    """Regression: with no leftover budget, a further owner's FHSA still just
    compounds (the Step 4 growth-only behaviour), never fabricating a room."""
    prior = _two_fhsa_prior()
    prior['spouse']['balance'] = 30_000.0
    new, booked = step_further_fhsa_owners(
        _spouse_only(prior), contribution=0.0, growth=0.10, annual_limit=None)
    assert new['spouse']['balance'] == 30_000.0 * 1.10
    assert booked == 0.0
    assert new['spouse']['lifetime_used'] == 0.0
    assert new['spouse']['room'] == 8_000.0  # annual_limit None => no re-accrual


def _capacity(canada):
    state = SimState(jurisdiction_state={'canada': canada})
    config = SimulationConfig(family_members=[{'role': 'primary'}, {'role': 'spouse'}])
    return OwnedAccounts.from_state(state, config).capacity(Group.COUPLE, Kind.FHSA)


def test_capacity_applies_each_owners_limits_before_adding():
    canada = {'adult_fhsa': _two_fhsa_prior()}
    assert _capacity(canada) == 16_000.0
    # The first owner keeps their room but has used the whole lifetime limit.
    canada['adult_fhsa']['primary']['lifetime_used'] = _LIFETIME
    assert _capacity(canada) == 8_000.0


def test_capacity_is_the_owners_own_figure_for_a_single_owner():
    canada = {'adult_fhsa': {
        'primary': {'balance': 0.0, 'room': 8_000.0,
                    'lifetime_used': 0.0, 'lifetime_limit': _LIFETIME}}}
    assert _capacity(canada) == 8_000.0
    canada['adult_fhsa']['primary']['lifetime_used'] = _LIFETIME - 3_000.0
    assert _capacity(canada) == 3_000.0


# ── per-owner LIRA -> LIF conversion (convert_further_adult_locked_in) ───────

def _locked_in_stores(spouse_birth, *, conversion_year=0):
    lira = {
        'primary': {'balance': 100_000.0, 'birth_year': 1980,
                    'jurisdiction': 'quebec', 'reference_rate': 0.05,
                    'conversion_year': 0},
        'spouse': {'balance': 100_000.0, 'birth_year': spouse_birth,
                   'jurisdiction': 'quebec', 'reference_rate': 0.05,
                   'conversion_year': conversion_year},
    }
    lif = {
        'primary': {'balance': 0.0, 'birth_year': 0,
                    'jurisdiction': 'quebec', 'reference_rate': 0.05},
        'spouse': {'balance': 0.0, 'birth_year': 0,
                   'jurisdiction': 'quebec', 'reference_rate': 0.05},
    }
    return lira, lif


def test_further_adult_lira_converts_to_lif_at_its_own_age():
    # Spouse born 1955 -> turns 71 in 2026: mandatory conversion this year.
    lira, lif = _locked_in_stores(1955)
    new_lira, new_lif = convert_further_adult_locked_in(
        lira, lif, calendar_year=2026, investment_return=0.0)
    assert new_lira['spouse']['balance'] == 0.0
    assert new_lif['spouse']['balance'] > 0.0
    assert new_lif['spouse']['birth_year'] == 1955
    # Slot 0 (the primary) is driven by the single-slot compute, NOT this pass.
    assert new_lira['primary'] == lira['primary']
    assert new_lif['primary'] == lif['primary']


def test_further_adult_lira_grows_until_its_conversion_age():
    # Spouse born 1980 -> far from 71 in 2026: the LIRA just compounds.
    lira, lif = _locked_in_stores(1980)
    new_lira, new_lif = convert_further_adult_locked_in(
        lira, lif, calendar_year=2026, investment_return=0.10)
    assert new_lira['spouse']['balance'] == 100_000.0 * 1.10
    assert new_lif['spouse']['balance'] == 0.0


def test_two_owners_convert_independently_each_at_its_own_age():
    """Primary (slot 0) is out of scope for this pass; two FURTHER owners with
    different birth years convert in different years -- proving per-owner, not
    household-wide, conversion."""
    lira = {
        'primary': {'balance': 100_000.0, 'birth_year': 1980,
                    'jurisdiction': 'quebec', 'reference_rate': 0.05,
                    'conversion_year': 0},
        'older': {'balance': 100_000.0, 'birth_year': 1955,
                  'jurisdiction': 'quebec', 'reference_rate': 0.05,
                  'conversion_year': 0},
        'younger': {'balance': 100_000.0, 'birth_year': 1975,
                    'jurisdiction': 'quebec', 'reference_rate': 0.05,
                    'conversion_year': 0},
    }
    lif = {k: {'balance': 0.0, 'birth_year': 0, 'jurisdiction': 'quebec',
               'reference_rate': 0.05} for k in lira}
    new_lira, new_lif = convert_further_adult_locked_in(
        lira, lif, calendar_year=2026, investment_return=0.0)
    # 1955 owner (age 71) converts; 1975 owner (age 51) does not.
    assert new_lira['older']['balance'] == 0.0
    assert new_lif['older']['balance'] > 0.0
    assert new_lira['younger']['balance'] == 100_000.0
    assert new_lif['younger']['balance'] == 0.0


def test_further_adult_already_converted_lif_compounds_in_a_later_year():
    """A further owner who converted in a PRIOR year (LIRA already 0, LIF holds
    the balance) simply compounds their LIF the next year -- the forced minimum
    withdrawal for a further owner is the deferred #698-706 decumulation work."""
    lira = {
        'primary': {'balance': 100_000.0, 'birth_year': 1980,
                    'jurisdiction': 'quebec', 'reference_rate': 0.05,
                    'conversion_year': 0},
        'spouse': {'balance': 0.0, 'birth_year': 1955,
                   'jurisdiction': 'quebec', 'reference_rate': 0.05,
                   'conversion_year': 0},
    }
    lif = {
        'primary': {'balance': 0.0, 'birth_year': 0,
                    'jurisdiction': 'quebec', 'reference_rate': 0.05},
        'spouse': {'balance': 80_000.0, 'birth_year': 1955,
                   'jurisdiction': 'quebec', 'reference_rate': 0.05},
    }
    new_lira, new_lif = convert_further_adult_locked_in(
        lira, lif, calendar_year=2027, investment_return=0.10)
    assert new_lira['spouse']['balance'] == 0.0
    assert new_lif['spouse']['balance'] == 80_000.0 * 1.10


def test_further_adult_lif_grows_defensively_while_its_lira_not_yet_converted():
    """Defensive path: a further owner holding BOTH an unconverted LIRA (too
    young to convert this year) and a pre-existing LIF -- the LIRA grows and the
    LIF grows alongside it (no conversion, no withdrawal)."""
    lira = {
        'primary': {'balance': 100_000.0, 'birth_year': 1980,
                    'jurisdiction': 'quebec', 'reference_rate': 0.05,
                    'conversion_year': 0},
        'spouse': {'balance': 50_000.0, 'birth_year': 1985,
                   'jurisdiction': 'quebec', 'reference_rate': 0.05,
                   'conversion_year': 0},
    }
    lif = {
        'primary': {'balance': 0.0, 'birth_year': 0,
                    'jurisdiction': 'quebec', 'reference_rate': 0.05},
        'spouse': {'balance': 20_000.0, 'birth_year': 1985,
                   'jurisdiction': 'quebec', 'reference_rate': 0.05},
    }
    new_lira, new_lif = convert_further_adult_locked_in(
        lira, lif, calendar_year=2026, investment_return=0.10)
    assert new_lira['spouse']['balance'] == 50_000.0 * 1.10  # LIRA compounds
    assert new_lif['spouse']['balance'] == 20_000.0 * 1.10   # LIF grows defensively


def test_single_owner_locked_in_is_a_no_op_for_the_further_adult_pass():
    """Absence-is-no-op: with only slot 0 present the pass touches nothing, so
    the golden single-LIRA household cannot move."""
    lira = {'primary': {'balance': 100_000.0, 'birth_year': 1955,
                        'jurisdiction': 'quebec', 'reference_rate': 0.05,
                        'conversion_year': 0}}
    lif = {'primary': {'balance': 0.0, 'birth_year': 0,
                       'jurisdiction': 'quebec', 'reference_rate': 0.05}}
    new_lira, new_lif = convert_further_adult_locked_in(
        lira, lif, calendar_year=2026, investment_return=0.10)
    assert new_lira == lira
    assert new_lif == lif


# ── end-to-end: a dual-FHSA household funds BOTH owners' FHSAs ───────────────

def _dual_fhsa_config():
    """Two high-income adults, both owning an FHSA with room. A high savings
    rate plus an FHSA-directed strategy funds enough to fill BOTH owners' room
    (the household FHSA budget is sized against what every owner can take)."""
    return {
        'family': {'members': [
            {'role': 'primary', 'birth_year': 1985, 'gross_income': 200_000,
             'fhsa_room_accumulated': 8_000},
            {'role': 'spouse', 'birth_year': 1985, 'gross_income': 200_000,
             'fhsa_room_accumulated': 8_000},
        ]},
        'assumptions': {'start_year': 2026, 'projection_years': 1,
                        'investment_return': 0.0, 'salary_growth': 0.0},
        'property': {'house_value': 0, 'mortgage_balance': 0,
                     'margin_available': 0, 'heloc_readvance': False},
        'savings': {'rate': 0.30},
        'tax': {'province': 'qc', 'year': 2026},
    }


def test_dual_fhsa_household_funds_both_owners_end_to_end():
    cfg = SimulationConfig.from_dict(_dual_fhsa_config())
    strategy = AllocationStrategy(name='FHSA-first', fhsa_pct=1.0)
    sim = FamilySimulation(cfg, strategy=strategy, adapter=CanadaAdapter(cfg),
                           use_readvanceable=False, deduct_later=False)
    sim.run()
    store = sim._state.jurisdiction_state['canada']['adult_fhsa']
    # Both owners received a real contribution (balance well above their $0
    # opening), not just growth -- the spouse's FHSA is funded, not carried.
    assert store['primary']['balance'] > 0.0
    assert store['spouse']['balance'] > 0.0
