"""What a couple owes on a year's income, and how much to sell to have a given amount left.

``CoupleTax`` is a return: it takes each adult's income by kind and says what they owe in
all. It knows nothing about a sale. ``smallest_sale`` finds the sale, by comparing the
couple's tax with it and without it. So a new tax rule changes the first and not the second.
"""
import math
from dataclasses import dataclass
from operator import add
from typing import Callable, Dict, List, NamedTuple, Optional, Protocol, Tuple

from countries.canada.retirement import oas_given_back
from tax_calculator import tax_on_income


class Income(NamedTuple):
    """One adult's income in a year, by the kinds that a return treats differently."""
    #: A working adult's taxable income. It can include rent. An emergency sale takes the RRSP
    #: and interest deductions off first. The tax on a forced minimum doesn't.
    pay: float = 0.0
    self_employment: float = 0.0
    rent: float = 0.0
    #: Interest received, such as on a private loan. Not the income inside an account.
    interest: float = 0.0
    qpp_cpp: float = 0.0
    oas: float = 0.0
    employer_pension: float = 0.0
    rrsp: float = 0.0
    rrif_or_lif: float = 0.0
    taxable_gains: float = 0.0
    other: float = 0.0
    #: Lowers net income, so it also protects OAS.
    interest_paid: float = 0.0
    #: Lowers net income too, outside Quebec's limit on investment interest: a rental loss.
    other_deductions: float = 0.0
    #: Lowers taxable income only (line 25200). These are the investment interest and fees of
    #: past years (#570). Quebec has the same dollars in its own carry-forward (Schedule N),
    #: so ``TaxReturn`` takes them off the federal return alone.
    losses_carried_forward: float = 0.0

    def plus(self, kind: str, amount: float) -> 'Income':
        return self._replace(**{kind: getattr(self, kind) + amount})

    def __add__(self, more: 'Income') -> 'Income':
        return Income(*map(add, self, more))

    @property
    def besides_oas(self) -> float:
        """Net income without OAS."""
        return max(0.0, self.pay + self.self_employment + self.rent + self.interest
                   + self.qpp_cpp + self.employer_pension + self.rrsp + self.rrif_or_lif
                   + self.taxable_gains + self.other - self.interest_paid
                   - self.other_deductions)


class Tax(NamedTuple):
    """What one adult owes for the year, in all."""
    income_tax: float = 0.0
    oas_given_back: float = 0.0


class CoupleTax(Protocol):
    """The tax of each adult, from the income of each adult.

    ``most_cash_per_dollar`` is the most that one more dollar of income can leave in the
    couple's hands. It is 1 when tax never falls as income rises. A return where it can
    fall says by how much, or ``smallest_sale`` could step over the answer. Anything that
    makes the tax jump, such as who splits a pension with whom, is settled before the search.
    """
    year: int
    most_cash_per_dollar: float

    def __call__(self, incomes: Dict[str, Income]) -> Dict[str, Tax]: ...


@dataclass(frozen=True)
class BracketTax:
    """Today's tax: each adult's income through the year's brackets, plus the OAS recovery.

    OAS counts toward its own recovery and isn't taxed here."""
    year: int
    brackets: List[Dict]
    oas_threshold: Optional[float] = None
    most_cash_per_dollar: float = 1.0

    def __call__(self, incomes: Dict[str, Income]) -> Dict[str, Tax]:
        return {who: self._one(income) for who, income in incomes.items()}

    def _one(self, income: Income) -> Tax:
        net = income.besides_oas
        given_back = 0.0
        if income.oas > 0.0 and self.oas_threshold is not None:
            given_back = oas_given_back(income.oas, net + income.oas, self.oas_threshold)
        return Tax(tax_on_income(max(0.0, net - income.losses_carried_forward), self.brackets),
                   given_back)


def added_tax(couple_tax: CoupleTax, before: Dict[str, Income],
              after: Dict[str, Income]) -> Dict[str, Tax]:
    """What each adult owes more with the income in ``after`` than with ``before``."""
    without, with_it = couple_tax(before), couple_tax(after)
    return {who: Tax(with_it[who].income_tax - without[who].income_tax,
                     with_it[who].oas_given_back - without[who].oas_given_back)
            for who in after}


#: A gap this small is rounding. It grows with amounts too large to hold it.
_CLOSE = 1e-8
#: Below this gap, a straight line finishes the search.
_NEARLY = 0.01
_MOST_STEPS = 10_000


def smallest_sale(need: float, capacity: float, cash: Callable[[float], float],
                  most_cash_per_dollar: float, year: int) -> Tuple[float, bool]:
    """The smallest total to sell so that ``cash(total)`` reaches ``need``.

    Returns the total, and whether it reaches the need. When nothing does, everything is
    sold. ``cash`` can rise and fall. The search starts from nothing and moves up by the
    gap, divided by the most that a dollar sold can bring in, so it can't pass an answer.

    A tax that takes a whole dollar, or almost, over thousands of dollars can need more steps
    than ``_MOST_STEPS``. That is an error too, never a guess."""
    close = max(_CLOSE, 2 * math.ulp(capacity))
    sold, have = 0.0, cash(0.0)
    for _ in range(_MOST_STEPS):
        gap = need - have
        if gap <= close:
            return sold, True
        if sold >= capacity:
            return capacity, False
        further = min(capacity, sold + gap / most_cash_per_dollar)
        then = cash(further)
        if then - have > most_cash_per_dollar * (further - sold) + 8 * close:
            raise ValueError(
                f"In {year}, selling {further - sold:,.2f} more left {then - have:,.2f} more in "
                f"cash. The tax function says that a dollar sold leaves at most "
                f"{most_cash_per_dollar:g}, so the search could miss the smallest sale.")
        if 0.0 < need - then < _NEARLY and then > have:
            straight = further + (need - then) * (further - sold) / (then - have)
            if straight <= capacity and abs(need - cash(straight)) <= close:
                return straight, True
        sold, have = further, then
    raise RuntimeError(
        f"In {year}, no sale was found that leaves {need:,.2f} after {_MOST_STEPS} steps: "
        f"{sold:,.2f} sold leaves {have:,.2f}.")
