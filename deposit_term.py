"""When the money in a deposit can be taken out (issue #721)."""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Dict


def check_cashable(product: Dict) -> None:
    """Refuse a deposit that would stay closed forever, and a step that never starts or lasts over a century."""
    for number, step in enumerate(product['rate_schedule'][:-1], 1):
        if 'duration_days' not in step and 'duration_years' not in step:
            raise ValueError(
                f"deposit product {product['id']!r}: step {number} of its rate_schedule has no duration, so it "
                f"never ends and the steps after it never start. Give it a duration, or make it the last step "
                f"(issue #721).")
    for number, step in enumerate(product['rate_schedule'], 1):
        for field, unit, most in (('duration_years', 'years', 100), ('duration_days', 'days', 36_525)):
            if field in step and step[field] > most:
                raise ValueError(
                    f"deposit product {product['id']!r}: step {number} of its rate_schedule lasts {step[field]} "
                    f"{unit}, and a step can't last more than 100 years (36,525 days). Check its duration, "
                    f"or leave it out if the last step has no end (issue #721).")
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
    days = 0.0  # The part of a day that the steps so far leave over: rounding each step would add days.
    for step in product['rate_schedule']:
        if 'duration_years' in step:
            part, whole = math.modf(step['duration_years'])
            if whole and (end.month, end.day) == (2, 29):
                end -= timedelta(days=1)
            end = end.replace(year=end.year + int(whole))
            days += part * 365
        elif 'duration_days' in step:
            days += step['duration_days']
        whole_days = math.floor(days)
        end += timedelta(days=whole_days)
        days -= whole_days
    if days > 1e-6:
        end += timedelta(days=1)
    return end.year if (end.month, end.day) == (1, 1) else end.year + 1
