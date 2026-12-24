"""How each refinance is repaid and invested, and where that comes from (#763).

A household declares, for each refinance option, how long it repays the loan,
how it splits the money, and how long the money waits before it is invested.
These belong to that option. The commands also try amounts that no option
borrows, and this module holds the one rule for those:

- **The term** is the one that all the options with a cash-out share. When they
  differ, or when there are none, it is an assumed round 25 years.
- **The split, and the delay** (a lag or a schedule, with its parking rate) are
  the ones that all those options share. When they differ, there are none: the
  money fills registered accounts first, right away.

``undeclared_amounts`` works this out once, when the document is loaded, and
its result lives on ``property``. An option's own values travel with it in
``scenarios.refinance``.

An option without a cash-out is not a new loan, so it has no say in the rule.
"""
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from contract_errors import ContractAdaptationError

if TYPE_CHECKING:
    from scenario_overlay import ScenarioOverlay

#: The assumed term of a refinance that nobody declared (DP#13: round, and
#: clearly a placeholder). It matches ``SimulationConfig.amortization_years``.
REFINANCE_AMORTIZATION_PLACEHOLDER_YEARS = 25

SPLIT = 'refinance_advance_deductible_non_reg'
LAG = 'deployment_lag_months'
LAG_RATE = 'deployment_lag_parking_rate'
SCHEDULE = 'deployment_schedule_years'
SCHEDULE_RATE = 'deployment_schedule_parking_rate'

#: The ``property`` keys that say how a refinance's money is invested. An absent
#: key is a value nobody declared, never a zero (DP#32).
_TIMING_KEYS = (LAG, LAG_RATE, SCHEDULE, SCHEDULE_RATE)
ADVANCE_KEYS = (SPLIT,) + _TIMING_KEYS


# ── From the document ───────────────────────────────────────────────────────

def option_scenario(option: Dict[str, Any]) -> Dict[str, Any]:
    """One declared option as ``scenarios.refinance`` carries it."""
    _refuse_two_delays(option)
    scenario = {
        'id': option['id'],
        'label': option['label'],
        'cash_out': option['cash_out'],
        'amortization_years': option['amortization_years'],
        'advance': _advance(option),
    }
    if not option['cash_out'] > 0:
        _refuse_values_without_money(option, scenario['advance'])
    return scenario


def _advance(option: Dict[str, Any]) -> Dict[str, Any]:
    """How the option invests its money, under the ``property`` keys.

    A lag of 0 months, or a schedule of 0 or 1 year, is no delay. A split of $0
    fills registered accounts first, as no split does. These are left out, so
    that they count as the same choice as an option that declares nothing."""
    advance = {}
    if 'advance_split' in option and option['advance_split']['deductible_non_reg'] > 0:
        advance[SPLIT] = option['advance_split']['deductible_non_reg']
    # An absent parking rate is idle cash that earns nothing.
    parking_rate = option.get('parking_rate', 0.0)
    if option.get('deployment_lag_months', 0) > 0:
        advance[LAG] = option['deployment_lag_months']
        advance[LAG_RATE] = parking_rate
    if option.get('deployment_schedule_years', 0) > 1:
        advance[SCHEDULE] = option['deployment_schedule_years']
        advance[SCHEDULE_RATE] = parking_rate
    return advance


def _refuse_two_delays(option: Dict[str, Any]) -> None:
    if 'deployment_lag_months' in option and 'deployment_schedule_years' in option:
        raise ContractAdaptationError(
            f"decisions.mortgage.refinance_options[id={option['id']!r}] declares both "
            f"deployment_lag_months and deployment_schedule_years. They are two ways to "
            f"delay the same money, and its cost would be counted twice. Keep one of "
            f"them for each option (#74).")


def _refuse_values_without_money(option: Dict[str, Any], advance: Dict[str, Any]) -> None:
    """Refuse a split or a delay on an option that borrows nothing. It used to
    be applied to the other options."""
    fields = [name for name, key in [
        ('advance_split', SPLIT), ('deployment_lag_months', LAG),
        ('deployment_schedule_years', SCHEDULE)] if key in advance]
    if fields:
        raise ContractAdaptationError(
            f"decisions.mortgage.refinance_options[id={option['id']!r}] borrows nothing "
            f"(cash_out 0), but says how to invest borrowed money: {', '.join(fields)}. "
            f"Move it to the option with the cash_out it belongs to, or remove it (#763).")


def undeclared_amounts(scenarios: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The ``property`` keys of a refinance whose amount no option declares:
    what every option with a cash-out agrees on, and nothing else."""
    borrowing = [s for s in scenarios if s['cash_out'] > 0]
    if not borrowing:
        return {}
    first = borrowing[0]
    shared = {}
    if all(s['amortization_years'] == first['amortization_years'] for s in borrowing):
        shared['refinance_amortization_years'] = first['amortization_years']
    for keys in ((SPLIT,), _TIMING_KEYS):
        values = _only(first['advance'], keys)
        if all(_only(s['advance'], keys) == values for s in borrowing):
            shared.update(values)
    return shared


def _only(values: Dict[str, Any], keys) -> Dict[str, Any]:
    return {key: values[key] for key in keys if key in values}


# ── To a scenario ───────────────────────────────────────────────────────────

def refinance_amortization_fallback(
        cfg: dict, placeholder: int = REFINANCE_AMORTIZATION_PLACEHOLDER_YEARS) -> int:
    """The term of a refinance whose amount no option declares."""
    shared = cfg.get('property', {}).get('refinance_amortization_years')
    return shared if shared is not None else placeholder


def refinance_overlay(cfg: dict, cash_out: float,
                      candidate: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The ``ScenarioOverlay`` fields that say how ``cash_out`` is repaid and
    invested.

    ``candidate`` is the option behind the amount, when there is one. Without
    it, an amount that one option borrows uses that option's values. Two options
    that borrow it on different terms leave it to the rule for undeclared
    amounts."""
    if not cash_out > 0:
        return {}
    if candidate is None or 'amortization_years' not in candidate:
        same = _options_that_borrow(cfg, cash_out)
        candidate = same[0] if same and all(same_terms(o, same[0]) for o in same) else None
    if candidate is None:
        return {'refinance_amortization_years': refinance_amortization_fallback(cfg)}
    return {'refinance_amortization_years': candidate['amortization_years'],
            'refinance_advance': candidate['advance']}


def _declared(cfg: dict) -> List[Dict[str, Any]]:
    """The household's options that borrow money. One built by hand, without its
    own term, follows the rule for undeclared amounts."""
    return [o for o in cfg.get('scenarios', {}).get('refinance', [])
            if o.get('cash_out', 0) > 0 and 'amortization_years' in o]


def _options_that_borrow(cfg: dict, cash_out: float) -> List[Dict[str, Any]]:
    """The options for this amount, to the dollar."""
    return [o for o in _declared(cfg) if abs(o['cash_out'] - cash_out) < 0.5]


def same_terms(one: Dict[str, Any], other: Dict[str, Any]) -> bool:
    """Whether two options for the same amount are the same loan. Options that
    borrow nothing always are."""
    if not one['cash_out'] > 0:
        return True
    return all(one.get(key) == other.get(key) for key in ('amortization_years', 'advance'))


# ── To the reports ──────────────────────────────────────────────────────────

def refinance_row(cfg: dict, overlay: 'ScenarioOverlay', name_option: bool = True) -> Dict[str, Any]:
    """What a ranked row says about its loan: the term, the source of each value,
    how the money is invested, and the same in sentences. ``cfg`` is the
    household before the refinance.

    A source is ``option`` (the option that borrows this amount), ``all_options``
    (they all agree) or, when they don't, ``assumed`` for the term and
    ``left_out`` for the rest. ``none`` means that no option declares any.
    ``name_option`` is False where the row's label already names the option."""
    cash_out = overlay.cash_out
    if not cash_out > 0:
        return {'refinance_amortization_years': None, 'refinance_amortization_source': None,
                'refinance_split_source': None, 'refinance_timing_source': None,
                'refinance_advance': None, 'refinance_notes': []}
    years = overlay.refinance_amortization_years
    if years is None:
        years = refinance_amortization_fallback(cfg)
    advance = overlay.refinance_advance
    if advance is None:
        advance = _only(cfg['property'], ADVANCE_KEYS)
    same = _options_that_borrow(cfg, cash_out)
    mine = [o for o in same if o['amortization_years'] == years and o['advance'] == advance]
    if mine:
        term = 'option'
        split = 'option' if SPLIT in advance else 'none'
        timing = 'option' if _only(advance, _TIMING_KEYS) else 'none'
        notes = [f'Repaid over {_years(years)}, as your option "{mine[0]["label"]}" says.'
                 if name_option else
                 f"Repaid over {_years(years)}, the term of its refinance option."]
    else:
        term = ('all_options' if cfg['property'].get('refinance_amortization_years') == years
                else 'assumed')
        split = _shared_source(cfg, advance, (SPLIT,))
        timing = _shared_source(cfg, advance, _TIMING_KEYS)
        notes = [_undeclared_term_note(cfg, cash_out, years, term, same, advance)]
        notes += _undeclared_advance_notes(cash_out, advance, split, timing)
    return {'refinance_amortization_years': years, 'refinance_amortization_source': term,
            'refinance_split_source': split, 'refinance_timing_source': timing,
            'refinance_advance': advance, 'refinance_notes': notes}


def _shared_source(cfg: dict, advance: Dict[str, Any], keys) -> str:
    if _only(advance, keys):
        return 'all_options'
    return 'left_out' if any(_only(o['advance'], keys) for o in _declared(cfg)) else 'none'


def _years(years: float) -> str:
    return f"{years:g} year{'' if years == 1 else 's'}"


def _undeclared_term_note(cfg: dict, cash_out: float, years: float, source: str,
                          same: List[Dict[str, Any]], advance: Dict[str, Any]) -> str:
    """``same`` are the options that borrow this amount. The plan uses another
    value than at least one of them, and the note names which."""
    declared = _declared(cfg)
    if same:
        other = [name for name, differs in [
            ('term', any(o['amortization_years'] != years for o in same)),
            ('split', any(_only(o['advance'], (SPLIT,)) != _only(advance, (SPLIT,))
                          for o in same)),
            ('delay', any(_only(o['advance'], _TIMING_KEYS) != _only(advance, _TIMING_KEYS)
                          for o in same))] if differs]
        values = ' and '.join([', '.join(other[:-1]), other[-1]] if other[1:] else other)
        lead = (f"One of your options borrows ${cash_out:,.0f}, but this plan uses another "
                f"{values}." if len(same) == 1 else
                f"Several of your options borrow ${cash_out:,.0f}, and they don't all use "
                f"this plan's {values}.")
    else:
        lead = f"None of your options borrows ${cash_out:,.0f}."
    if source == 'all_options':
        return (f"{lead} It is repaid over {_years(years)}, the term of all your "
                f"refinance options.")
    assumed = f"The {_years(years)} used here are an assumption."
    if not declared:
        return f"You declared no refinance that borrows money. {assumed}"
    if same:
        return f"{lead} {assumed}"
    terms = [f"{t:g}" for t in sorted({o['amortization_years'] for o in declared})]
    listed = f"{', '.join(terms[:-1])} and {terms[-1]}"
    return (f"None of your options borrows ${cash_out:,.0f}, and their terms differ "
            f"({listed} years). {assumed} To use your own term, declare an option for "
            f"this amount.")


def _undeclared_advance_notes(cash_out: float, advance: Dict[str, Any], split: str,
                              timing: str) -> List[str]:
    notes = []
    if split == 'all_options':
        first = min(advance[SPLIT], cash_out)
        notes.append(f"The first ${first:,.0f} goes to the non-registered account, "
                     f"as in all your refinance options.")
    elif split == 'left_out':
        notes.append("Your options do not all split the money the same way, so none of their "
                     "splits is used: registered accounts are filled first.")
    if timing == 'all_options':
        months = advance.get(LAG)
        when = (f"after {months} month{'' if months == 1 else 's'}" if months is not None
                else f"over {_years(advance[SCHEDULE])}")
        notes.append(f"It is invested {when}, as in all your refinance options.")
    elif timing == 'left_out':
        notes.append("Your options do not all invest the money at the same pace, so this "
                     "amount is invested right away.")
    return notes


def undeclared_levels_note(rows: List[Dict[str, Any]]) -> Optional[str]:
    """One line for a table of loan levels: how the levels that no option
    declares are priced. None when there are none."""
    row = next((r for r in rows if r.get('refinance_amortization_source')
                in ('all_options', 'assumed')), None)
    if row is None:
        return None
    starred = any(r.get('refinance_declared') for r in rows)
    line = (f"{'Levels without a ★' if starred else 'New loans'} are repaid over "
            f"{_years(row['refinance_amortization_years'])}, ")
    line += ("the term of all your refinance options."
             if row['refinance_amortization_source'] == 'all_options' else "an assumption.")
    left_out = [name for name, key in [("split", 'refinance_split_source'),
                                       ("delay", 'refinance_timing_source')]
                if row[key] == 'left_out']
    if left_out:
        line += f" They use no {' or '.join(left_out)}, because your options differ."
    return line
