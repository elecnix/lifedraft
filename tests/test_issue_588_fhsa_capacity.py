"""Issue #588: a couple is never allocated more FHSA money than its owners can take.

An owner can put in the smaller of their contribution room and what is left of
their lifetime limit. The allocator got the couple's total room and the couple's
total lifetime amount instead, and took the smaller of the two totals. When one
owner had room but no lifetime amount left, the excess was allocated to the FHSA
and reached no account.

Every run saves 12% of a couple's 180,000 of pay, FHSA first, with no return.
Figures are fabricated round numbers (DP#4/DP#15).
"""
import logging
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from test_issue_586_fhsa_owners import TIME_STEPS, _balances, _config, _run, states  # noqa: F401
from trajectory_invariants import assert_invariant


def _couple(primary, spouse, **config):
    return _config(primary=primary, spouse_fhsa=spouse, **config)


UNEQUAL_ROOM = ({'fhsa_room_accumulated': 16_000}, {'fhsa_room_accumulated': 1_000})
UNEQUAL_LIMITS = ({'fhsa_room_accumulated': 8_000, 'fhsa_lifetime_limit': 2_000},
                  {'fhsa_room_accumulated': 8_000})


@pytest.mark.parametrize('time_step', TIME_STEPS)
@pytest.mark.parametrize('owners, fhsa, balances', [
    # Year 5: the first owner has room but has used their 40,000; the second can
    # take one year's 8,000. Year 6: the second owner's last 7,000.
    pytest.param(UNEQUAL_ROOM, [17_000, 16_000, 16_000, 16_000, 8_000, 7_000],
                 [40_000, 40_000], id='one_owner_reaches_the_lifetime_limit_first'),
    # 2,000 for the first owner in year 1 and 8,000 a year for the second.
    pytest.param(UNEQUAL_LIMITS, [10_000, 8_000, 8_000, 8_000, 8_000, 0],
                 [2_000, 40_000], id='one_owner_has_a_lower_lifetime_limit'),
    # Both owners reach both limits together, so the two totals were right.
    pytest.param(({'fhsa_room_accumulated': 8_000}, {'fhsa_room_accumulated': 8_000}),
                 [16_000, 16_000, 16_000, 16_000, 16_000, 0], [40_000, 40_000], id='equal_owners'),
    pytest.param(({'fhsa_room_accumulated': 8_000}, None),
                 [8_000, 8_000, 8_000, 8_000, 8_000, 0], [40_000], id='one_owner'),
])
def test_the_fhsa_is_allocated_what_its_owners_can_take(states, owners, fhsa, balances, time_step):  # noqa: F811
    results = _run(_couple(*owners, years=6, time_step=time_step))
    assert [r.contributions['fhsa'] for r in results] == pytest.approx(fhsa)
    assert _balances(states[-1]) == pytest.approx(balances)
    for r in results:
        assert sum(r.contributions.values()) == pytest.approx(r.annual_savings), (
            f'year {r.year}: savings the FHSA cannot take go to another account')
    assert_invariant('contributions_booked_or_refused', results, {'start_year': 2026})


@pytest.mark.parametrize('first_limit, warned', [(0, False), (40_000, True)])
def test_the_unused_room_warning_needs_an_owner_who_can_contribute(caplog, first_limit, warned):
    """One owner with room but no lifetime amount, the other with a lifetime
    amount but no room: nobody can contribute, so no room is left unused."""
    config = _couple({'fhsa_room_accumulated': 8_000, 'fhsa_lifetime_limit': first_limit},
                     {'fhsa_room_accumulated': 0, 'fhsa_balance': 1_000}, years=1)
    with caplog.at_level(logging.WARNING):
        _run(config, fhsa_pct=0.0, non_reg_pct=1.0)
    assert ('declares FHSA contribution room' in caplog.text) is warned
