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
