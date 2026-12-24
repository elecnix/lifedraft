"""Issue #534 — the RESP contribution is sized by the CESG rule, not a constant.

Before this change the annual RESP allocation was capped at the BASE match
($2,500 a beneficiary) on both allocation paths, whatever the household
declared. ESDC pays up to $1,000 of basic CESG in one year once unused room
exists, i.e. on up to $5,000 of contribution — so the catch-up a family
actually has was unreachable, and every ``resp_pct`` above saturation produced
the same dollars.

What this file pins:

1. ``resp_rules.resp_contribution_capacity`` answers "how many dollars can this
   beneficiary still earn a grant on" from room, the annual cap, the lifetime
   cap and the $50,000 limit — and reports the room that will expire unused
   instead of promising it.
2. The fold pays the catch-up: a year whose ask exceeds the base match receives
   more than $500 of CESG, and a year with room can allocate more than $2,500.
3. A household that fills the match every year is byte-for-byte unchanged, so
   the golden trajectory cannot move.
4. The room-accrual blind spot (a beneficiary who predates the projection) is
   declared in the model-fidelity output rather than papered over.

DP#11: the rule is unit-tested directly; the composition is tested by driving
``FamilySimulation.run()``. DP#15: fabricated round numbers, role-based names.

NOTE: this module must NOT call ``logging.disable(...)``. It did in an earlier
revision to silence the year-threshold warnings, and because the setting is
process-global it muted WARNING logs for every test that ran afterwards in the
same pytest worker -- CI failed on five ``assertLogs`` tests (HELOC rate,
private loans, CPP source, non-reg fallback) that had nothing to do with RESP.
"""

import pytest

from countries.canada.adapter import CanadaAdapter
from countries.canada.resp_rules import (
    CESG_CATCHUP_ANNUAL_MAX,
    CESG_ELIGIBILITY_END_AGE,
    RESPCalculator,
    RESPChild,
    grant_room_accrued,
    grant_room_available,
    resp_contribution_capacity,
    resp_contribution_split,
)
from model_fidelity import active_approximations
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy, StrategyType

START_YEAR = 2026

# A beneficiary born this year is 10 at the projection start: the model sees
# no grant history at all, which is the conservative case the rule is built on.
CHILD_BIRTH_YEAR = 2016


def _calc():
    return RESPCalculator()


# ── 1. The rule ────────────────────────────────────────────────────────────


class TestContributionCapacity:
    """The capacity is read off the CESG rules, never off a constant."""

    def test_a_beneficiary_with_unused_room_can_contribute_the_catch_up(self):
        """Unused room raises the year's grant cap to $1,000, i.e. $5,000 of
        contribution — the dollars the old base-match ceiling forbade."""
        child = RESPChild(
            name="child_a", birth_year=2010,
            total_cesg_received=4_500,          # $2,700 of the $7,200 left
            total_before_age_15=2_500,          # the 16-17 test is met
        )
        cap = resp_contribution_capacity(_calc(), child, START_YEAR)
        assert cap["room_available"] == 2_700
        assert cap["annual_grant_cap"] == 1_000
        assert cap["contribution_capacity"] == 5_000

    def test_a_beneficiary_without_unused_room_is_capped_at_the_base_match(self):
        """No room means the base match only: $2,500 buys $500, and that is the
        whole year — the historical behaviour, preserved. (The room was used as
        it accrued: three years accrued, three years paid.)"""
        child = RESPChild(
            name="child_a", birth_year=2024,
            total_cesg_received=1_500,          # 2024-2026 room, all used
        )
        cap = resp_contribution_capacity(_calc(), child, START_YEAR)
        assert cap["room_available"] == 0
        assert cap["contribution_capacity"] == 2_500

    def test_a_first_year_beneficiary_is_limited_by_the_room_that_exists(self):
        """Room accrues $500 a year from birth. A newborn has one year of it,
        which pays $500 of grant — $2,500 of contribution, not the $5,000 a
        family with several years of room can claim."""
        child = RESPChild(name="child_a", birth_year=START_YEAR)
        cap = resp_contribution_capacity(_calc(), child, START_YEAR)
        assert cap["room_available"] == 500
        assert cap["contribution_capacity"] == 2_500

    def test_unreachable_room_is_reported_not_promised(self):
        """THE motivating case: $2,700 of room, two years of window left,
        $1,000 a year. $2,000 is reachable; the other $700 expires unused and
        the rule says so instead of promising it."""
        child = RESPChild(
            name="child_a", birth_year=2010,    # 16 in 2026: 2026 and 2027
            total_cesg_received=4_500,
            total_before_age_15=2_500,
        )
        cap = resp_contribution_capacity(_calc(), child, START_YEAR)
        assert cap["years_remaining"] == 2
        assert cap["contribution_capacity"] == 5_000
        assert cap["unreachable_room"] == 700
        # Two years at $1,000 cannot consume $2,700 of room.
        assert cap["years_remaining"] * CESG_CATCHUP_ANNUAL_MAX < cap["room_available"]

    def test_lifetime_remaining_clamps_the_capacity(self):
        """Room cannot outlive the $7,200 lifetime maximum: $200 of CESG left
        buys $1,000 of contribution, not $5,000."""
        child = RESPChild(
            name="child_a", birth_year=2010,
            total_cesg_received=7_000,          # $200 of lifetime left
            total_before_age_15=2_500,
        )
        cap = resp_contribution_capacity(_calc(), child, START_YEAR)
        assert cap["lifetime_remaining"] == 200
        assert cap["contribution_capacity"] == 1_000

    def test_lifetime_contribution_limit_clamps_the_capacity(self):
        """The $50,000 per-beneficiary contribution limit binds before room."""
        child = RESPChild(
            name="child_a", birth_year=2010,
            total_cesg_received=4_500,
            total_before_age_15=2_500,
            total_contributions=48_000,
        )
        cap = resp_contribution_capacity(_calc(), child, START_YEAR)
        assert cap["contribution_capacity"] == 2_000

    def test_a_beneficiary_past_the_window_has_no_grant_capacity(self):
        """After the year the child turns 17 there is no grant to earn."""
        child = RESPChild(
            name="child_a",
            birth_year=START_YEAR - CESG_ELIGIBILITY_END_AGE - 1,
            total_cesg_received=0,
        )
        cap = resp_contribution_capacity(_calc(), child, START_YEAR)
        assert cap["eligible"] is False
        assert cap["contribution_capacity"] == 0
        assert cap["annual_grant_cap"] == 0

    def test_room_accrues_only_from_the_years_the_model_sees(self):
        """A model that starts mid-childhood counts the room it observed, and
        no more: inventing the pre-projection years would be a favourable
        default (DP#32). Seeding that history is #295."""
        child = RESPChild(
            name="child_a", birth_year=CHILD_BIRTH_YEAR,
            room_accrual_start_year=START_YEAR,
        )
        assert grant_room_accrued(child, START_YEAR) == 500
        assert grant_room_available(child, START_YEAR) == 500
        # A child born inside the projection accrues from birth.
        born_later = RESPChild(name="child_b", birth_year=START_YEAR + 2)
        assert grant_room_accrued(born_later, START_YEAR + 4) == 1_500


class TestContributionSplit:
    """Money follows the capacity, so the closed window stops taking half."""

    def test_split_is_proportional_to_capacity(self):
        assert resp_contribution_split(4_200, [2_500, 5_000]) == [1_400, 2_800]

    def test_equal_capacities_reproduce_the_even_split(self):
        """The golden household's two equal beneficiaries see no change."""
        assert resp_contribution_split(5_000, [2_500, 2_500]) == [2_500, 2_500]

    def test_excess_over_capacity_is_spread_evenly(self):
        """Beyond every beneficiary's capacity the contribution is
        unsubsidised; it is still allocated (the older child's sheltered
        savings), just not earned as a grant."""
        assert resp_contribution_split(7_000, [2_500, 2_500]) == [3_500, 3_500]

    def test_a_household_with_no_beneficiary_cannot_be_split(self):
        assert resp_contribution_split(1_000, []) == []

    def test_zero_weights_fall_back_to_an_even_split(self):
        """No beneficiary with any capacity: there is no grant to chase, so
        the pot is divided evenly rather than dropped (DP#32: a zero weight
        is a value, not a missing input)."""
        assert resp_contribution_split(1_000, [0.0, 0.0]) == [500.0, 500.0]


# ── 2. The fold ────────────────────────────────────────────────────────────


def _config(projection_years, *, savings_rate=0.02, salary_growth=0.30,
            children=None, time_step=None):
    """A household whose RESP ask grows past the base match.

    Income is above the CESG additional thresholds on purpose, so every dollar
    of grant here is BASIC CESG — the component the catch-up is about.
    """
    cfg = {
        'family': {
            'members': [
                {'role': 'primary', 'birth_year': 1985, 'gross_income': 150_000,
                 'retirement_age': 65, 'rrsp_room_accumulated': 0,
                 'tfsa_room_accumulated': 0},
            ],
            'children': children or [{'name': 'child_a', 'birth_year': CHILD_BIRTH_YEAR}],
        },
        'accounts': {'resp_current_balance': 0},
        'assumptions': {
            'start_year': START_YEAR,
            'projection_years': projection_years,
            'investment_return': 0.05,
            'salary_growth': salary_growth,
            'frozen_brackets': True,
        },
        'property': {
            'house_value': 500_000, 'mortgage_balance': 0, 'mortgage_rate': 0.04,
            'amortization_years': 25, 'margin_available': 0, 'ltv_max': 0.8,
        },
        'savings': {'rate': savings_rate},
        'tax': {'province': 'qc'},
    }
    if time_step:
        cfg['assumptions']['time_step'] = time_step
    return cfg


def _run(cfg: dict, resp_pct: float):
    sim_cfg = SimulationConfig.from_dict(cfg)
    strategy = AllocationStrategy(
        name='probe', strategy_type=StrategyType.CUSTOM,
        rrsp_pct=0.0, spousal_rrsp_pct=0.0, tfsa_pct=0.0, fhsa_pct=0.0,
        resp_pct=resp_pct, non_reg_pct=1.0 - resp_pct,
    )
    sim = FamilySimulation(sim_cfg, strategy=strategy, adapter=CanadaAdapter(sim_cfg),
                           use_readvanceable=False, deduct_later=False)
    results = sim.run()
    return results, sim


class TestFoldPaysTheCatchUp:
    """DP#26: drive the fold and assert the engine's own output."""

    def _per_year(self, years, resp_pct=0.6):
        """(contribution, CESG) added by the LAST year, read off the fold.

        Running the same household for N and N-1 years and differencing the
        beneficiary's cumulative state is how a per-year figure is observed
        without re-deriving the grant in the test.
        """
        _, sim_n = _run(_config(years), resp_pct)
        _, sim_prev = _run(_config(years - 1), resp_pct)
        ch, prev = sim_n.resp_children[0], sim_prev.resp_children[0]
        return (ch.total_contributions - prev.total_contributions,
                ch.total_cesg_received - prev.total_cesg_received)

    def test_a_year_with_room_contributes_more_than_the_base_match(self):
        """The pre-#534 ceiling was $2,500 a beneficiary, full stop. The third
        year asks for more, and the engine now gives it."""
        contribution, _ = self._per_year(3)
        assert contribution > 2_500, (
            f"year 3 contributed ${contribution:,.0f}; the catch-up ceiling "
            f"must exceed the $2,500 base match")
        assert contribution == 3_042

    def test_the_fold_pays_more_than_500_of_cesg_in_a_catch_up_year(self):
        """$500 is the most a no-room year can pay; the third year pays more,
        which is the accumulated room being used."""
        _, cesg = self._per_year(3)
        assert cesg > 500, f"year 3 paid ${cesg:,.0f} of CESG; expected a catch-up"
        assert cesg == pytest.approx(608.4)

    def test_the_catch_up_stops_when_the_room_is_exhausted(self):
        """By year 5 the room is gone and the year is back to $500 on $2,500 —
        the ceiling is the rule, not a permanently raised constant."""
        contribution, cesg = self._per_year(5)
        assert contribution == 2_500
        assert cesg == 500

    def test_a_short_horizon_earns_more_than_the_base_match_path_could(self):
        """Within three years the base-match-only path pays $360 + $468 + $500
        = $1,328: the last year's ask is clipped at $2,500, so $500 is the most
        it can pay. The rule path pays $1,436.40, because the room the first two
        years left over is claimed in the third."""
        _, sim = _run(_config(3), 0.6)
        child = sim.resp_children[0]
        assert child.total_cesg_received > 1_328
        assert child.total_cesg_received == pytest.approx(1_436.4)
        assert child.total_cesg_received <= RESPCalculator.CESG_LIFETIME_MAX

    def test_a_household_that_fills_the_match_every_year_is_unchanged(self):
        """The golden trajectory's shape: $2,500 and $500 a year, every year.
        If this moves, #534 changed a household it was not meant to touch."""
        _, sim = _run(_config(3, savings_rate=0.30, salary_growth=0.0), 0.07)
        child = sim.resp_children[0]
        assert child.total_contributions == 3 * 2_500
        assert child.total_cesg_received == 3 * 500

    def test_a_monthly_run_allocates_the_same_annual_capacity(self):
        """DP#9: one rule, two time steps. The annual capacity is divided by
        twelve per month, so twelve months cannot exceed the year."""
        _, yearly = _run(_config(1), 0.6)
        _, monthly = _run(_config(1, time_step='monthly'), 0.6)
        assert (monthly.resp_children[0].total_contributions
                == yearly.resp_children[0].total_contributions)
        assert (monthly.resp_children[0].total_cesg_received
                == yearly.resp_children[0].total_cesg_received)


class TestClosedWindowSibling:
    """A beneficiary past 17 keeps a share, but earns nothing — and takes less
    than half of the money that can still earn a grant."""

    def _two_children(self):
        return _config(1, children=[
            {'name': 'child_a', 'birth_year': CHILD_BIRTH_YEAR},
            {'name': 'child_b', 'birth_year': START_YEAR - 19},
        ])

    def test_the_closed_window_earns_no_grant(self):
        _, sim = _run(self._two_children(), 0.6)
        by_name = {c.name: c for c in sim.resp_children}
        assert by_name['child_b'].total_cesg_received == 0
        assert by_name['child_b'].total_contributions > 0

    def test_the_open_window_still_earns_its_grant(self):
        _, sim = _run(self._two_children(), 0.6)
        by_name = {c.name: c for c in sim.resp_children}
        assert by_name['child_a'].total_cesg_received > 0


# ── 3. The declared blind spot ─────────────────────────────────────────────


class TestRoomAccrualIsDeclared:
    """A caveat with no target figure is not a caveat (DP#32)."""

    def test_the_caveat_fires_when_a_beneficiary_predates_the_projection(self):
        active = {a.id for a in active_approximations(_config(1), None)}
        assert 'resp_grant_room_accrues_only_inside_the_projection' in active

    def test_the_caveat_is_silent_when_every_beneficiary_is_born_inside(self):
        cfg = _config(1, children=[{'name': 'child_a', 'birth_year': START_YEAR}])
        active = {a.id for a in active_approximations(cfg, None)}
        assert 'resp_grant_room_accrues_only_inside_the_projection' not in active

    def test_the_caveat_names_the_beneficiary_and_its_birth_year(self):
        from model_fidelity import FidelityContext
        entry = next(a for a in active_approximations(_config(1), None)
                     if a.id == 'resp_grant_room_accrues_only_inside_the_projection')
        findings = entry.findings_for(FidelityContext(cfg=_config(1), objective_name=None))
        assert len(findings) == 1
        assert 'child_a' in findings[0]
        assert str(CHILD_BIRTH_YEAR) in findings[0]


class TestCaveatEdgeCases:
    """The caveat must fire on UNKNOWN input, not just on a dated child.

    #670's rule applies to the fidelity registry too: an undated beneficiary
    (no ``birth_year``, no ``age``) and a config with no ``start_year`` are
    unknown, not absent — the reader still needs the caveat.
    """

    def _active_ids(self, cfg):
        return {a.id for a in active_approximations(cfg, None)}

    def test_an_undated_child_still_raises_the_caveat(self):
        cfg = _config(1, children=[{'name': 'child_a'}])
        assert 'resp_grant_room_accrues_only_inside_the_projection' in self._active_ids(cfg)

    def test_an_undated_child_is_named_and_says_the_birth_year_is_unknown(self):
        from model_fidelity import FidelityContext
        cfg = _config(1, children=[{'name': 'child_a'}])
        entry = next(a for a in active_approximations(cfg, None)
                     if a.id == 'resp_grant_room_accrues_only_inside_the_projection')
        findings = entry.findings_for(FidelityContext(cfg=cfg, objective_name=None))
        assert len(findings) == 1
        assert 'child_a' in findings[0]
        assert 'unknown' in findings[0]

    def test_a_config_without_a_start_year_still_raises_the_caveat(self):
        cfg = _config(1)
        del cfg['assumptions']['start_year']
        assert 'resp_grant_room_accrues_only_inside_the_projection' in self._active_ids(cfg)

    def test_a_child_with_no_label_is_called_a_beneficiary(self):
        from model_fidelity import FidelityContext
        cfg = _config(1, children=[{'birth_year': CHILD_BIRTH_YEAR}])
        entry = next(a for a in active_approximations(cfg, None)
                     if a.id == 'resp_grant_room_accrues_only_inside_the_projection')
        findings = entry.findings_for(FidelityContext(cfg=cfg, objective_name=None))
        assert findings[0].startswith('a beneficiary:')

    def test_a_child_declared_by_age_only_is_dated_from_the_start_year(self):
        """`age` is the other way a contract dates a child; the caveat must
        read it rather than treating the child as undated."""
        from model_fidelity import FidelityContext
        cfg = _config(1, children=[{'name': 'child_a', 'age': 2}])
        entry = next(a for a in active_approximations(cfg, None)
                     if a.id == 'resp_grant_room_accrues_only_inside_the_projection')
        findings = entry.findings_for(FidelityContext(cfg=cfg, objective_name=None))
        assert findings == [
            f"child_a: born {START_YEAR - 2}, so grant room accrued before the "
            f"projection start is not modelled"
        ]

    def test_a_children_mapping_is_read_like_a_list(self):
        """The contract may key children by id rather than list them."""
        cfg = _config(1)
        cfg['family']['children'] = {
            'child_a': {'birth_year': CHILD_BIRTH_YEAR},
        }
        assert 'resp_grant_room_accrues_only_inside_the_projection' in self._active_ids(cfg)

    def test_a_household_with_no_children_never_raises_the_caveat(self):
        cfg = _config(1)
        cfg['family']['children'] = []
        assert 'resp_grant_room_accrues_only_inside_the_projection' not in self._active_ids(cfg)
