"""Which rate the mortgage pays, month by month (issue #762).

The signed rate applies for as long as the contract fixes it: a variable
mortgage for the first year, a fixed one until its renewal. After that, the
declared ``assumptions.rate_paths.mortgage`` applies. A list holds one rate per
calendar year, from the first year of the projection, and its last rate is kept
to the end. A path of type ``fixed`` is one rate for every later year.

The answer travels as ``property.mortgage_rate_path``::

    {'start_year': 2026,
     'signed_rate': 0.05,             # what the whole mortgage pays today
     'declared_beside': 0.05,         # this year's rate, as the path sees it
     'rates': [0.05, 0.055, 0.06],    # one per year, or a single later rate
     'tranches': [{'weight': 1.0, 'rate': 0.05, 'variable': True,
                   'signed_months': 12,     # how long the signed rate applies
                   'term_months': 32,       # when the contract is renewed
                   'spread': 0.0,           # what a variable one adds to the path
                   'deductible': False}],
     'renewals_passed': []}           # fixed contracts whose renewal is behind us

Only this module reads it. ``countries.canada.rate_model.mortgage_rate_path`` turns
``monthly_rates`` into the path that every simulation uses, and the interest
deduction asks ``deductible_rate``. Pure functions (DP#3).
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Tuple

FIRST_YEAR_MONTHS = 12
SAME_RATE = 1e-9
# A document gives its rates to the hundredth of a percent, or finer.
SAME_DECLARED_RATE = 0.00005


class ContradictoryMortgagePathError(ValueError):
    """A declared list that can't go with the mortgage's contract (#762)."""


def _move(rate: float, moved: float) -> float:
    """``rate`` once a scenario moves it. It stops at 0, unless it was declared
    below 0."""
    return max(rate + moved, min(rate, 0.0))


def _renewed(tranche: Dict[str, Any], as_of: date) -> bool:
    return date.fromisoformat(tranche['renewal_date']) <= as_of


def _term_months(tranche: Dict[str, Any], start_year: int, as_of: date) -> int:
    """How many months, from January of ``start_year``, until the renewal."""
    if _renewed(tranche, as_of):
        # The declared rate is the new contract's, whose end isn't declared.
        return FIRST_YEAR_MONTHS
    renewal = date.fromisoformat(tranche['renewal_date'])
    months = (renewal.year - start_year) * 12 + renewal.month - 1
    return months + (1 if renewal.day > 1 else 0)


def _tranche(weight: float, rate: float, variable: bool, term_months: int,
             beside: float, deductible: bool) -> Dict[str, Any]:
    """One part of the mortgage, under its own contract."""
    return {'weight': weight, 'rate': rate, 'variable': variable,
            'signed_months': FIRST_YEAR_MONTHS if variable else term_months,
            'term_months': term_months,
            'spread': rate - beside if variable else 0.0,
            'deductible': deductible}


def declared_path(path: Dict[str, Any], facility: Dict[str, Any],
                  start_year: int, as_of: date) -> Dict[str, Any]:
    """The mortgage's rate path, from the document's belief and its contract.

    ``as_of`` is the document's own date: a contract renewed by then is the one
    that its rate describes.

    Raises:
        ContradictoryMortgagePathError: the list is empty, or a variable
            mortgage's list starts at another rate than the signed one.
    """
    is_list = path['type'] != 'fixed'
    rates = list(path['path']) if is_list else [path['rate']]
    if not rates:
        raise ContradictoryMortgagePathError(
            "assumptions.rate_paths.mortgage.path is empty, so the rates of liability "
            f"{facility['id']!r} after its contract aren't known. Declare one rate "
            "per calendar year, from this year's (issue #762).")
    tranches = facility['rate_tranches']
    total = sum(t['balance'] for t in tranches)
    weights = ([t['balance'] / total for t in tranches] if total > 0
               else [1.0 / len(tranches)] * len(tranches))
    variable = [(w, t) for w, t in zip(weights, tranches)
                if t['rate_type'] == 'variable']
    if is_list and variable:
        signed = (sum(w * t['rate'] for w, t in variable)
                  / sum(w for w, _ in variable))
        if abs(rates[0] - signed) > SAME_DECLARED_RATE:
            raise ContradictoryMortgagePathError(
                f"liability {facility['id']!r} is a variable mortgage signed at "
                f"{signed:.2%}, but assumptions.rate_paths.mortgage.path starts "
                f"at {rates[0]:.2%}. The list's first rate is this year's, so it "
                f"must be the signed one. Correct the list: its later rates are "
                f"what this mortgage is charged from next year (issue #762).")
    # What a variable rate signed today is compared with. A list gives this year's
    # rate; one later rate doesn't, so it goes with the variable part's signed rate.
    if variable:
        beside = (sum(w * t['rate'] for w, t in variable)
                  / sum(w for w, _ in variable))
    else:
        beside = rates[0]
    return {
        'start_year': start_year,
        'signed_rate': facility['rate'],
        'declared_beside': beside,
        'rates': rates,
        'tranches': [
            _tranche(w, t['rate'], t['rate_type'] == 'variable',
                     _term_months(t, start_year, as_of), beside, t['deductible'])
            for w, t in zip(weights, tranches)],
        'renewals_passed': [t['renewal_date'] for t in tranches
                            if t['rate_type'] != 'variable' and _renewed(t, as_of)],
    }


def renewed_path(path: Dict[str, Any], rate: float, rate_type: str,
                 term_years: float) -> Dict[str, Any]:
    """The path once the mortgage is renewed today at ``rate``.

    A fixed mortgage pays its own rate for its term, then the path as declared.
    A variable one keeps its difference from the rate declared for this year, so
    it follows the path's rises and falls.
    """
    # The whole charge has one rate now, so the part borrowed to invest has it too.
    return {**path, 'signed_rate': rate, 'renewals_passed': [],
            'tranches': [_tranche(1.0, rate, rate_type == 'variable',
                                  round(term_years * 12),
                                  path['declared_beside'], True)]}


def split_path(path: Dict[str, Any], parts: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The path once the mortgage is split into ``parts``.

    A part is ``{'amount', 'rate', 'rate_type', 'deductible'}``. One without a
    type keeps the contract that is there, at its own rate. A fixed one is
    renewed when that contract is, because a part declares no term.
    """
    total = sum(part['amount'] for part in parts)
    term = max(t['term_months'] for t in path['tranches'])
    tranches = []
    for part in parts:
        weight = part['amount'] / total
        if part['rate_type'] is not None:
            tranches.append(_tranche(
                weight, part['rate'], part['rate_type'] == 'variable', term,
                path['declared_beside'], part['deductible']))
            continue
        moved = part['rate'] - path['signed_rate']
        tranches += [{**t, 'weight': weight * t['weight'], 'rate': t['rate'] + moved,
                      'spread': t['spread'] + (moved if t['variable'] else 0.0),
                      'deductible': part['deductible']} for t in path['tranches']]
    return {**path, 'tranches': tranches,
            'signed_rate': sum(p['amount'] * p['rate'] for p in parts) / total}


def one_rate_for_every_year(cfg: Dict[str, Any], rate: float) -> None:
    """Charge ``rate`` to the end, in place, whatever was signed or declared.

    For a scenario that is itself a belief about every year's rate. The declared
    rates it sets aside are recorded, so that the report can name them.
    """
    cfg['property']['mortgage_rate'] = rate
    path = cfg['property'].pop('mortgage_rate_path', None)
    if path is not None:
        cfg.setdefault('assumptions', {})['mortgage_rate_path_set_aside'] = {
            'rate': rate, 'signed_rate': path['signed_rate'], 'rates': path['rates']}


def describe_set_aside(cfg: Dict[str, Any]) -> Optional[str]:
    """What ``one_rate_for_every_year`` replaced, for a report. None when nothing."""
    aside = (cfg['assumptions'].get('mortgage_rate_path_set_aside')
             if 'assumptions' in cfg else None)
    if aside is None:
        return None
    declared = ", ".join(f"{rate:.2%}" for rate in aside['rates'])
    return (f"{aside['rate']:.2%} every year. Not used: {aside['signed_rate']:.2%} "
            f"signed, and {declared} declared")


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


def _tranche_rate(tranche: Dict[str, Any], path: Dict[str, Any], month: int,
                  moved: float) -> float:
    if month < tranche['signed_months']:
        return _move(tranche['rate'], moved)
    rates = path['rates']
    believed = rates[min(month // 12, len(rates) - 1)]
    if tranche['variable']:
        return _move(believed, tranche['spread'] + moved)
    return believed


def deductible_rate(path: Optional[Dict[str, Any]], mortgage_rate: float,
                    year: int) -> Optional[float]:
    """What the part borrowed to invest pays in ``year``, on average.

    None when no part of the path is declared deductible.
    """
    parts = [] if path is None else [t for t in path['tranches'] if t['deductible']]
    weight = sum(t['weight'] for t in parts)
    if weight == 0:
        return None
    moved = mortgage_rate - path['signed_rate']
    return sum(t['weight'] * _tranche_rate(t, path, month, moved) for t in parts
               for month in range(12 * year, 12 * year + 12)) / (12 * weight)


def monthly_rates(path: Optional[Dict[str, Any]],
                  mortgage_rate: float) -> List[Tuple[int, float]]:
    """``[(first month, rate), ...]``: each change, from month 0.

    Month 0 is January of the projection's first year. ``mortgage_rate`` is the
    rate this run signs. When a scenario changed it, a variable mortgage's whole
    path moves by the same difference, and a fixed one's until its renewal. A
    moved rate stops at 0.
    """
    if path is None:
        return [(0, mortgage_rate)]
    rates, tranches = path['rates'], path['tranches']
    moved = mortgage_rate - path['signed_rate']
    last = max(12 * len(rates), *(t['signed_months'] for t in tranches))
    changes: List[Tuple[int, float]] = []
    for month in range(last + 1):
        if all(month < t['signed_months'] for t in tranches):
            rate = mortgage_rate
        else:
            rate = sum(t['weight'] * _tranche_rate(t, path, month, moved)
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
    start at the old rate. The list is the home mortgage's, so another property's
    mortgage leaves it alone.
    """
    parts = pointer.strip('/').split('/')
    if len(parts) != 3 or parts[0] != 'liabilities' or parts[2] != 'rate':
        return
    liability = doc['liabilities'][int(parts[1])]
    if liability['kind'] != 'mortgage' or liability['rate_type'] != 'variable':
        return
    homes = {p['id'] for p in doc['properties'] if p['kind'] == 'principal'}
    charge = [li for li in doc['liabilities']
              if li['kind'] == 'mortgage' and li.get('collateral') in homes]
    if charge and liability.get('collateral') not in homes:
        return
    # The list is the blend of the variable tranches of one charge, so one
    # tranche moves it by its share.
    tranches = [li['balance']['amount'] for li in charge if li['rate_type'] == 'variable']
    share = (liability['balance']['amount'] / sum(tranches)
             if len(tranches) > 1 else 1.0)
    was = before['liabilities'][int(parts[1])]['rate']
    moved = (liability['rate'] - was) * share
    path = doc['assumptions']['rate_paths']['mortgage']
    if path['type'] == 'fixed':
        path['rate'] = _move(path['rate'], moved)
    else:
        path['path'] = [_move(rate, moved) for rate in path['path']]
