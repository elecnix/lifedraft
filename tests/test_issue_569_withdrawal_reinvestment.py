"""Issue #569: withdrawn registered money follows the declared destination rule.

A RESP action supplies its net proceeds as ``free_cash``.  Those proceeds are a
new investable amount, not a non-registered contribution by definition: the
scenario's declared contribution strategy must be able to place them in TFSA or
RRSP room, with only the overflow landing in non-registered.  Every assertion
below drives the real annual or monthly fold (DP#11); figures are fabricated
round numbers (DP#4/DP#15).
"""

import pytest

from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy

PROCEEDS = 40_000.0


def _config(*, rrsp_room=0.0, tfsa_room=0.0, time_step='annual'):
    return SimulationConfig(
        projection_years=6,
        investment_return=0.06,
        house_value=0.0,
        mortgage_balance=0.0,
        mortgage_rate=0.05,
        start_year=2026,
        savings_rate=0.0,
        time_step=time_step,
        family_members=[{
            'role': 'primary',
            'gross_income': 100_000.0,
            'birth_year': 1985,
            'rrsp_room_accumulated': rrsp_room,
            'tfsa_room_accumulated': tfsa_room,
        }],
        children=[],
    )


def _strategy(destination):
    targets = {
        'rrsp_pct': 0.0,
        'spousal_rrsp_pct': 0.0,
        'tfsa_pct': 0.0,
        'fhsa_pct': 0.0,
        'resp_pct': 0.0,
        'non_reg_pct': 0.0,
    }
    targets[destination] = 1.0
    return AllocationStrategy(
        name=f'reinvest_{destination}', spousal_splitting=False, **targets)


def _run(config, destination):
    return FamilySimulation(
        config, strategy=_strategy(destination), free_cash=PROCEEDS).run()


def test_resp_proceeds_follow_the_declared_tfsa_rule():
    rows = _run(_config(tfsa_room=PROCEEDS), 'tfsa_pct')

    assert rows[0].contributions['primary_tfsa'] == pytest.approx(PROCEEDS)
    assert rows[0].contributions['non_reg'] == pytest.approx(0.0)
    assert rows[0].primary_tfsa > PROCEEDS
    assert rows[0].non_reg_balance == pytest.approx(0.0)


def test_tfsa_room_changes_terminal_wealth_not_just_the_cash_label():
    with_room = _run(_config(tfsa_room=PROCEEDS), 'tfsa_pct')
    without_room = _run(_config(tfsa_room=0.0), 'tfsa_pct')

    assert without_room[0].contributions['primary_tfsa'] == pytest.approx(0.0)
    assert without_room[0].contributions['non_reg'] == pytest.approx(PROCEEDS)
    assert with_room[-1].total_assets > without_room[-1].total_assets


def test_proceeds_above_tfsa_room_spill_to_non_reg_without_disappearing():
    room = 10_000.0
    rows = _run(_config(tfsa_room=room), 'tfsa_pct')

    assert rows[0].contributions['primary_tfsa'] == pytest.approx(room)
    assert rows[0].contributions['non_reg'] == pytest.approx(PROCEEDS - room)
    assert sum(rows[0].contributions.values()) == pytest.approx(PROCEEDS)


def test_equal_tfsa_and_rrsp_room_puts_the_proceeds_in_tfsa():
    rows = _run(
        _config(rrsp_room=PROCEEDS, tfsa_room=PROCEEDS), 'tfsa_pct')

    assert rows[0].contributions['primary_tfsa'] == pytest.approx(PROCEEDS)
    assert rows[0].contributions['primary_rrsp'] == pytest.approx(0.0)


def test_the_same_declared_rule_can_reinvest_in_rrsp_room():
    rows = _run(_config(rrsp_room=PROCEEDS), 'rrsp_pct')

    assert rows[0].contributions['primary_rrsp'] == pytest.approx(PROCEEDS)
    assert rows[0].contributions['primary_tfsa'] == pytest.approx(0.0)
    assert rows[0].contributions['non_reg'] == pytest.approx(0.0)
    assert rows[0].rrsp_tax_savings > 0.0


def test_monthly_fold_reinvests_in_tfsa_rather_than_cash():
    rows = _run(
        _config(tfsa_room=PROCEEDS, time_step='monthly'), 'tfsa_pct')

    # The monthly lump-sum pre-step is not appended as a YearResult, so assert
    # its observable year-0 balance rather than its contribution audit row.
    assert rows[0].primary_tfsa > PROCEEDS
    assert rows[0].non_reg_balance == pytest.approx(0.0)
