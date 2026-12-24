"""Which rate the mortgage pays, month by month (issue #762).

The signed rate applies for as long as the contract fixes it: a variable
mortgage for the first year, a fixed one until its renewal. After that, the
declared ``assumptions.rate_paths.mortgage`` applies. A list holds one rate per
calendar year, from the first year of the projection, and its last rate is kept
to the end. A path of type ``fixed`` is one rate for every later year.

The answer travels as ``property.mortgage_rate_path``::

    {'start_year': 2026,
     'signed_rate': 0.05,             # the rate the path was declared beside
     'rates': [0.05, 0.055, 0.06],    # one per year, or a single later rate
     'tranches': [{'weight': 1.0, 'rate': 0.05, 'signed_months': 12,
                   'variable': True}]}

``monthly_rates`` is its only reader, and
``countries.canada.rate_model.mortgage_rate_path`` turns its answer into the
path that every simulation uses. Pure functions (DP#3).
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Tuple

FIRST_YEAR_MONTHS = 12
SAME_RATE = 1e-9


class ContradictoryMortgagePathError(ValueError):
    """A variable mortgage whose declared list starts at another rate (#762)."""


def _signed_months(tranche: Dict[str, Any], start_year: int) -> int:
    """How many months, from January of ``start_year``, the signed rate lasts."""
    if tranche['rate_type'] == 'variable':
        return FIRST_YEAR_MONTHS
    renewal = date.fromisoformat(tranche['renewal_date'])
    if renewal <= date.fromisoformat(tranche['as_of']):
        # Already renewed: the declared rate is the new contract's.
        return FIRST_YEAR_MONTHS
    months = (renewal.year - start_year) * 12 + renewal.month - 1
    return months + (1 if renewal.day > 1 else 0)


def declared_path(path: Dict[str, Any], facility: Dict[str, Any],
                  start_year: int) -> Dict[str, Any]:
    """The mortgage's rate path, from the document's belief and its contract.

    Raises:
        ContradictoryMortgagePathError: a variable mortgage's list starts at
            another rate than the signed one.
    """
    is_list = path['type'] != 'fixed'
    rates = list(path['path']) if is_list else [path['rate']]
    tranches = facility['rate_tranches']
    total = sum(t['balance'] for t in tranches)
    weights = ([t['balance'] / total for t in tranches] if total > 0
               else [1.0 / len(tranches)] * len(tranches))
    variable = [(w, t) for w, t in zip(weights, tranches)
                if t['rate_type'] == 'variable']
    if is_list and rates and variable:
        signed = (sum(w * t['rate'] for w, t in variable)
                  / sum(w for w, _ in variable))
        if abs(rates[0] - signed) > SAME_RATE:
            raise ContradictoryMortgagePathError(
                f"liability {facility['id']!r} is a variable mortgage signed at "
                f"{signed:.2%}, but assumptions.rate_paths.mortgage.path starts "
                f"at {rates[0]:.2%}. The list's first rate is this year's, so it "
                f"must be the signed one. Correct the list: its later rates are "
                f"what this mortgage is charged from next year (issue #762).")
    return {
        'start_year': start_year,
        'signed_rate': facility['rate'],
        'rates': rates,
        'tranches': [
            {'weight': w, 'rate': t['rate'],
             'signed_months': _signed_months(t, start_year),
             'variable': t['rate_type'] == 'variable'}
            for w, t in zip(weights, tranches)],
    }


def renewed_path(path: Dict[str, Any], rate: float, rate_type: str,
                 term_years: float) -> Dict[str, Any]:
    """The path once the mortgage is renewed today at ``rate``.

    A fixed mortgage pays its own rate for its term, then the path as declared.
    A variable one moves the whole path by the difference from the rate the path
    was declared beside.
    """
    variable = rate_type == 'variable'
    return {**path, 'tranches': [{
        'weight': 1.0, 'rate': path['signed_rate'] if variable else rate,
        'signed_months': (FIRST_YEAR_MONTHS if variable
                          else round(term_years * 12)),
        'variable': variable}],
        'signed_rate': path['signed_rate'] if variable else rate}


def renew_mortgage(property_cfg: Dict[str, Any], rate: float,
                   rate_type: Optional[str], term_years: Optional[float]) -> None:
    """Sign the mortgage at ``rate``, in place.

    With no type, this only changes the rate of the contract that is there.
    """
    property_cfg['mortgage_rate'] = rate
    path = property_cfg.get('mortgage_rate_path')
    if path is not None and rate_type is not None:
        property_cfg['mortgage_rate_path'] = renewed_path(
            path, rate, rate_type, term_years)


def mortgage_terms(row: Dict[str, Any], base_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """The mortgage a result row was run with, as ``ScenarioOverlay`` arguments.

    A row that names no rate ran at the household's own.
    """
    rate = row.get('mortgage_rate')
    if rate is None:
        # DP#13: the same placeholder the optimizer's overlay uses for a
        # household with no mortgage.
        rate = base_cfg['property'].get('mortgage_rate', 0.05)
    return {'mortgage_rate': rate,
            'mortgage_rate_type': row.get('mortgage_rate_type'),
            'mortgage_term_years': row.get('mortgage_term_years')}


def monthly_rates(path: Optional[Dict[str, Any]],
                  mortgage_rate: float) -> List[Tuple[int, float]]:
    """``[(first month, rate), ...]``: each change, from month 0.

    Month 0 is January of the projection's first year. ``mortgage_rate`` is the
    rate this run signs. When a scenario changed it, a variable mortgage's whole
    path moves by the same difference, and a fixed one's until its renewal.
    """
    if path is None or not path['rates']:
        return [(0, mortgage_rate)]
    rates, tranches = path['rates'], path['tranches']
    moved = mortgage_rate - path['signed_rate']
    last = max(12 * len(rates), *(t['signed_months'] for t in tranches))
    changes: List[Tuple[int, float]] = []
    for month in range(last + 1):
        believed = rates[min(month // 12, len(rates) - 1)]
        if all(month < t['signed_months'] for t in tranches):
            rate = mortgage_rate
        else:
            rate = sum(
                t['weight'] * (t['rate'] + moved if month < t['signed_months']
                               else believed + (moved if t['variable'] else 0.0))
                for t in tranches)
        if not changes or abs(rate - changes[-1][1]) > SAME_RATE:
            changes.append((month, rate))
    return changes


def describe_path(path: Optional[Dict[str, Any]],
                  mortgage_rate: float) -> Optional[str]:
    """The rates a changing mortgage pays, for a report. None when it is flat."""
    changes = monthly_rates(path, mortgage_rate)
    if path is None or len(changes) == 1:
        return None
    parts = [f"{mortgage_rate:.2%} signed"]
    for month, rate in changes[1:]:
        year, part = path['start_year'] + month // 12, month % 12
        start = f"{year}" if part == 0 else f"{year}-{part + 1:02d}"
        parts.append(f"{rate:.2%} from {start}")
    last_year = path['start_year'] + len(path['rates']) - 1
    why = (f": your list stops at {last_year}" if len(path['rates']) > 1
           else ": you declared one rate")
    return "; ".join(parts) + " to the end" + why


def move_declared_list(before: Dict[str, Any], doc: Dict[str, Any],
                       pointer: str) -> None:
    """Move the mortgage's path in ``doc`` with its changed signed rate.

    A what-if on ``liabilities[i].rate`` of a variable mortgage asks about the
    whole contract. Without this it would be refused, because the list would
    start at the old rate.
    """
    parts = pointer.strip('/').split('/')
    if len(parts) != 3 or parts[0] != 'liabilities' or parts[2] != 'rate':
        return
    liability = doc['liabilities'][int(parts[1])]
    if liability['kind'] != 'mortgage' or liability['rate_type'] != 'variable':
        return
    # The list is the blend of the variable tranches of one charge, so one
    # tranche moves it by its share.
    tranches = [li['balance']['amount'] for li in doc['liabilities']
                if li['kind'] == 'mortgage' and li['rate_type'] == 'variable'
                and li.get('collateral') == liability.get('collateral')]
    share = (liability['balance']['amount'] / sum(tranches)
             if len(tranches) > 1 else 1.0)
    was = before['liabilities'][int(parts[1])]['rate']
    moved = (liability['rate'] - was) * share
    path = doc['assumptions']['rate_paths']['mortgage']
    if path['type'] == 'fixed':
        path['rate'] += moved
    else:
        path['path'] = [rate + moved for rate in path['path']]
