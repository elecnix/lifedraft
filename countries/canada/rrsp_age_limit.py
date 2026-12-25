"""The age after which nobody can contribute to an RRSP (issue #820).

A plan must mature by the end of the year its owner turns 71, so that year is the last
one for a contribution. The age that counts is the plan owner's: a spousal RRSP stays
open while the spouse who owns it is young enough, whatever the payer's age. A
deduction for an earlier contribution has no age limit. Source: CRA guide T4040, "Age
limit for contributing to an RRSP".
"""

from __future__ import annotations

LAST_CONTRIBUTION_AGE = 71


def can_contribute_to_rrsp_of(member: dict, calendar_year: int) -> bool:
    """Whether an RRSP owned by ``member`` still takes contributions that year.

    A member without a birth year is treated as young enough, as the RRIF minimum
    treats them. An input document always gives a birth date.
    """
    birth_year = member.get('birth_year')
    if not birth_year:
        return True
    return calendar_year - birth_year <= LAST_CONTRIBUTION_AGE


def open_rrsps(primary: dict, spouse: dict, calendar_year: int) -> dict[str, bool]:
    """The two ``FamilyState`` fields that say whose RRSP is open that year."""
    return {
        'primary_rrsp_open': can_contribute_to_rrsp_of(primary, calendar_year),
        'spouse_rrsp_open': can_contribute_to_rrsp_of(spouse, calendar_year),
    }
