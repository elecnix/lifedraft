"""What is owed on the home, by the couple and by others (issue #696).

Pure arithmetic on the config's ``property`` block: no imports, so that every layer
can use it.
"""
from __future__ import annotations


def owed_by_others(home_debt_of_others: list, years: int = 0) -> float:
    """What people outside the couple owe on the home after ``years`` years (#696).

    The couple doesn't pay it, but the lender counts it. The last amount stays: 0
    once a mortgage is repaid, or what they have drawn on a line of credit.
    """
    if not home_debt_of_others:
        return 0.0
    return home_debt_of_others[min(years, len(home_debt_of_others) - 1)]


def mortgage_on_the_home(prop: dict) -> float:
    """What the home already secures before a refinance: the couple's mortgage and
    what others owe on the home (#696). ``prop`` is a config's ``property`` block; a
    missing key is nothing owed (DP#32)."""
    return (prop.get('mortgage_balance', 0)
            + owed_by_others(prop.get('home_debt_of_others', [])))


def room_on_own_share(*, house_value: float, home_share: float,
                      charge_ltv_limit: float, owed: float) -> float:
    """What the couple can still borrow against its own share of the home (#768).

    This limit is our assumption, not a legal rule: the couple doesn't borrow against
    the part of the home that others own. ``owed`` is the couple's own debt on the
    home. Without another owner only the lender's limit applies.
    """
    if home_share >= 1:
        return float('inf')
    return max(0.0, house_value * home_share * charge_ltv_limit - owed)
