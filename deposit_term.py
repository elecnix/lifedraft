"""When the money in a deposit can be taken out (issue #721)."""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Dict


def check_cashable(product: Dict) -> None:
    """Refuse a deposit that would stay closed forever."""
    has_term = any('duration_days' in step or 'duration_years' in step for step in product['rate_schedule'])
    if product.get('cashable_during_term') is False and not has_term:
        raise ValueError(
            f"deposit product {product['id']!r} says that it can't be cashed during its term, but no step of "
            f"its rate_schedule has a duration. Give the term a duration, or remove cashable_during_term (issue #721).")


def first_cashable_year(product: Dict, start_year: int) -> int:
    """The first year in which the deposit can pay a bill.

    The deposit is funded on 1 January of ``start_year``. Its term is every step that has a
    duration. A year in which the term is still running is closed whole, because the yearly
    check can't say when in the year a bill came.

    ``cashable_during_term`` decides when it is declared. Without it, a term keeps the deposit
    closed: a promotional rate and a locked term are declared in the same way.
    """
    check_cashable(product)
    if product.get('cashable_during_term'):
        return start_year
    end = date(start_year, 1, 1)
    for step in product['rate_schedule']:
        if 'duration_days' in step:
            end += timedelta(days=math.ceil(step['duration_days']))
        elif 'duration_years' in step:
            part, whole = math.modf(step['duration_years'])
            end = end.replace(year=end.year + int(whole)) + timedelta(days=math.ceil(part * 365))
        else:
            break
    return end.year if (end.month, end.day) == (1, 1) else end.year + 1
