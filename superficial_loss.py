"""The superficial-loss window primitive (issue #141, ITA s.53(1)(c)).

## The rule being modelled

ITA s.53(1)(c): when a taxpayer disposes of capital property at a loss and
-- within 30 calendar days ending 30 days after the disposition -- the
taxpayer OR AN AFFILIATED PERSON acquires property that is "the same or
identical" to it, the capital loss is DENIED for the year. The denied loss
is not destroyed: under s.53(1)(f) it is added to the adjusted cost base of
the repurchased property, so the loss resurfaces on a LATER, genuine
disposition. (ITA s.53(1)(g.1)'s stop-loss on deferred-interest/bond
premium dispositions is out of scope for this slice.)

## The abstraction (disclosed via model_fidelity)

The statutory window is 61 days wide. The engine's step is a YEAR, and the
engine cannot see intra-year timing. This module therefore evaluates the
window at two annual steps:

- A loss of year Y is compared with the purchases of year Y, then of year Y+1. Each purchase
  denies the part of the loss that it matches. What no purchase matched by the end of Y+1 is
  allowed in Y+1, one year late.

## The part that is denied

When the household buys back less than it sold, only a part of the loss is denied: the
smallest of what was sold, what was bought and what is still held, over what was sold. CRA's
bulletin IT-456R gives that formula for shares sold and bought. The condition that the
property is still owned at the end of the period is in CRA's guide T4037. Neither gives an
example with both. The engine reads "still held" at the end of the year.

The parts compare numbers of units, so the rule restates each sale and purchase at the price
of the end of the year.

The errors go in both directions. A sale in January and a purchase in December are more
than 30 days apart, and the engine still denies the loss. A purchase that was held 30 days
after the sale and sold before the end of the year denies a loss, and the engine allows it.
The engine also misses a purchase in December before a sale in January.

"Still held" is read for each account that bought, not for the household. The two accounts can
also have different returns or fees. A loss made in one and bought back in the other is then
compared at two prices, which moves the denied part by the ratio of the two.

A purchase is a contribution to the household's non-registered account, the proceeds of its
home, what is left of a RRIF or LIF minimum, a tax refund or RESP money invested there, the
distributions that it reinvests, or a readvance invested in the borrowed portfolio. The price of
a sold rental isn't counted yet (#754), nor are the distributions that the borrowed portfolio
reinvests (https://github.com/elecnix/lifedraft/issues/437). Cash in the account is neither
bought back nor sold at a loss.

The other purchases come once, on a day that the engine doesn't know, so they count in full.
Distributions are paid all through the year, so only 30 days' worth counts on each side of a
sale. The engine sells at the price of the end of the year. The last 30 days of a year therefore
count against that year's loss, and the first 30 days of the next year against the same loss, if
it is still held. This is an average: a real quarterly payment is inside the window or it isn't.
For a real sale in the middle of the year, both sides fall in that year, but the engine denies
half of that part one year later.

RESP money and a tax refund are invested first. When the year's bills then need a sale, they
still count as bought, up to what the account still holds. The part of a RRIF minimum that pays
the bills is never invested, so it doesn't count.

A spouse's purchase counts too,
because spouses are affiliated persons (s.251.1). The engine doesn't track each security, so it
compares by DECLARATION (see below), not by ticker.

## Identity of property: declared substitute pairs

Absent any declaration, a repurchase in the window is treated as identical
(the conservative default -- DP#32: absence must not silently grant the
favourable reading). The household can declare that its repurchases are of
a NON-identical substitute (e.g. XEQT vs VEQT -- different issuers, s.53's
"identical" limb not met) via ``decisions.superficial_loss.substitute_pairs``
(e.g. ``[["XEQT", "VEQT"]]``). At the engine's current granularity a
non-empty declaration means "repurchases in the window are of the declared
non-identical substitutes", so the loss is allowed: the declaration is an
assertion of fact about what the household actually bought, not an
optimization lever (DP#30: the simulator models consequences; the
declarative pair list annotates that fact).

Pure functions only (DP#3); no engine state is constructed here -- the
registered ``superficial_loss`` rule (rules_superficial_loss.py) reads and
writes YearWorkingState, and this module stays the arithmetic + summarizer.
"""

from __future__ import annotations

from typing import Dict, List, NamedTuple, Sequence

# A loss: {'owner': <role>, 'amount': <the whole loss>, 'sold': <what the investments sold
# for>, 'account': 'non_reg' or 'borrowed', the account that sold}. A held loss also has 'year', the year of the sale.
Loss = Dict


class Window(NamedTuple):
    """What one year does with the losses, in whole dollars."""
    denied: Dict[str, float]      # by owner
    released: Dict[str, float]    # by owner: held since last year, and now allowed
    held: List[Loss]              # this year's losses, decided next year
    cost_added: Dict[str, float]  # by account: what the denied part adds to its cost


def classify_window(losses: Sequence[Loss], opening_held: Sequence[Loss], bought: Dict[str, float],
                    bought_evenly: Dict[str, float], still_held: Dict[str, float],
                    substitutes_declared: bool, year: int) -> Window:
    """Deny the part of each loss that the household bought back.

    Args:
        losses: this year's losses, in the order of the sales.
        opening_held: last year's losses that no purchase has denied yet.
        bought: what each account bought at once this year.
        bought_evenly: what each account buys in 30 days, all through the year. It counts twice:
            the first 30 days against last year's losses, the last 30 against this year's.
        still_held: what each account holds at the end of the year. It can't deny more.
        substitutes_declared: the household says that it buys something that isn't identical,
            so nothing is denied or held. The caller allows this year's losses at once.
        year: the calendar year, kept with a loss that is held.

    ``sold`` and ``bought`` are dollars at one price, so that they compare numbers of units.
    The oldest loss comes first. A dollar bought denies one loss only. The part of last year's
    loss that isn't denied is released. The part of this year's loss is held.

    A negative amount, or a loss without its owner or its account, raises ValueError (DP#32).
    """
    for loss in (*opening_held, *losses):
        if not isinstance(loss, dict) or not {'owner', 'amount', 'sold', 'account'} <= loss.keys():
            raise ValueError(f"superficial_loss: malformed loss {loss!r}, expected owner, amount, sold and account")
        if loss['amount'] <= 0.0 or loss['sold'] < 0.0:
            raise ValueError(f"superficial_loss: {loss!r} must have a positive amount, and a sale of 0 or more")
    if any('year' not in loss for loss in opening_held):
        raise ValueError(f"superficial_loss: a held loss has no year: {list(opening_held)!r}")
    for purchases in (bought, bought_evenly, still_held):
        if any(amount < 0.0 for amount in purchases.values()):
            raise ValueError(f"superficial_loss: a purchase must be 0 or more, got {purchases!r}")

    if substitutes_declared:
        return Window({}, _by_owner(opening_held), [], {})
    at_once, holds = dict(bought), dict(still_held)
    denied: List[Loss] = []
    cost_added: Dict[str, float] = {}

    def keep(loss: Loss, evenly: Dict[str, float]) -> Loss:
        """What is left of the loss once each account's purchases have denied their part."""
        amount, sold = loss['amount'], loss['sold']
        for left, account in [(left, account) for account in at_once for left in (evenly, at_once)]:
            matched = min(sold, left[account], holds[account])
            if matched > 0.0:
                part = amount * matched / sold
                left[account] -= matched
                holds[account] -= matched
                amount, sold = amount - part, sold - matched
                denied.append({**loss, 'amount': part})
                cost_added[account] = cost_added.get(account, 0.0) + part
        return {**loss, 'amount': amount, 'sold': sold}

    first_days, last_days = dict(bought_evenly), dict(bought_evenly)
    released = [keep(loss, first_days) for loss in opening_held]
    held = [{'year': year, **keep(loss, last_days)} for loss in losses]
    return Window(_by_owner(denied), _by_owner(released),
                  [loss for loss in held if loss['amount'] > 0.0], cost_added)


def _by_owner(losses: Sequence[Loss]) -> Dict[str, float]:
    total: Dict[str, float] = {}
    for loss in losses:
        if loss['amount'] > 0.0:
            total[loss['owner']] = total.get(loss['owner'], 0.0) + loss['amount']
    return total


def summarize_superficial_loss(results) -> Dict:
    """Fold a trajectory's ``YearResult`` list into the superficial-loss
    facts a household needs (issue #141's model_fidelity disclosure).

    Returns::

        {
          'engaged':           bool,   # any year denied or held a loss
          'first_denied_year': int|None,
          'denied_total':      float, # raw dollars denied across the run
          'acb_added_total':   float, # s.53(1)(f) ACB additions (== denied)
          'pending_years':     int,   # steps a loss spent held over
        }

    ``first_denied_year`` is the PROJECTION index (the trajectory's own
    clock -- YearResult carries no calendar year; the caller's surface
    labels it accordingly, mirroring #170).

    Pure function (DP#3); the optimize caller records the worst-across-
    scenarios reduction onto ``assumptions.superficial_loss`` for the
    fidelity caveat -- the same bridge as #707/#170 (DP#9: one spelling).
    """
    engaged = False
    first_denied_year = None
    denied_total = 0.0
    acb_added_total = 0.0
    pending_years = 0

    def _f(row, name):
        # The optimize row's year_by_year carries asdict()-serialized dicts
        # (issue #248); a caller holding YearResults passes objects. Both
        # spellings, one summarizer (DP#9).
        return row.get(name, 0.0) if isinstance(row, dict) \
            else getattr(row, name, 0.0)

    for row in results:
        denied = _f(row, 'superficial_loss_denied')
        acb = _f(row, 'superficial_loss_acb_added')
        held = _f(row, 'superficial_loss_pended')
        if denied > 0.0 or acb > 0.0 or held > 0.0:
            engaged = True
        denied_total += denied
        acb_added_total += acb
        pending_years += 1 if held > 0.0 else 0
        if denied > 0.0 and first_denied_year is None:
            first_denied_year = _f(row, 'year')
    return {
        'engaged': engaged,
        'first_denied_year': first_denied_year,
        'denied_total': denied_total,
        'acb_added_total': acb_added_total,
        'pending_years': pending_years,
    }


def worst_superficial_loss(rows) -> Dict:
    """Reduce ranked-scenario superficial-loss summaries to the ONE summary
    the run-wide caveat names: the scenario that denied the MOST raw loss
    dollars; ties break to the earliest first-denied year. An empty or
    all-clear row set returns the all-clear summary (DP#32: "nothing was
    denied" is a checked result, not an absence). Mirrors
    ``rules_contributions.worst_rrsp_refusal`` (#170)."""
    engaged = [r for r in rows
               if isinstance(r, dict) and r.get('engaged')]
    if not engaged:
        return {'engaged': False, 'first_denied_year': None,
                'denied_total': 0.0, 'acb_added_total': 0.0,
                'pending_years': 0}
    return max(
        engaged,
        key=lambda row: (row.get('denied_total', 0.0),
                         -(row.get('first_denied_year')
                           if row.get('first_denied_year') is not None
                           else float('inf'))))
