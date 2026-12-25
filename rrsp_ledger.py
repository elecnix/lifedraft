#!/usr/bin/env python3
"""RRSP ledger — plain-list per-contribution deduction ledger (DP#25).

Jurisdiction-agnostic. The canonical per-contribution RRSP deduction
ledger. Stores entries as plain dicts so the simulation fold carries
no Canada-specific class.
"""


def lowest_taxed_floor(brackets: list) -> float:
    """The income below which a deduction saves no tax (issue #286).

    The ``min`` of the lowest bracket taxed at a positive rate, taken from the
    LOADED brackets (DP#2/#13: never a hard-coded figure). Raises
    ``ValueError`` on empty brackets or brackets with no positive rate --
    a cap that cannot be derived must fail loudly, not default to zero.
    """
    if not brackets:
        raise ValueError("lowest_taxed_floor: no tax brackets supplied (#286).")
    for b in brackets:
        if b['rate'] > 0:
            return b['min']
    raise ValueError(
        "lowest_taxed_floor: no bracket has a positive rate, so no deduction "
        "can save tax and the useful-deduction cap is undefined (#286).")


def current_bracket_floor(income: float, brackets: list) -> float:
    """The ``min`` of the bracket a deduction from ``income`` first removes
    income from: the bracket with ``min < income <= max`` (``max`` 0 means
    unbounded, as in ``tax_calculator.tax_on_income``). ``income`` at or
    below the first bracket's floor returns that floor. Raises ``ValueError``
    on empty brackets (issue #286)."""
    if not brackets:
        raise ValueError("current_bracket_floor: no tax brackets supplied (#286).")
    for b in brackets:
        upper = b['max'] if b['max'] else float('inf')
        if income <= upper:
            return b['min']
    return brackets[-1]['min']


# Issue #286: the largest remainder (in dollars) a claim treats as float
# noise rather than money. Summing and subtracting non-round contribution
# amounts leaves residues around 1e-13; splitting one off as an "undeducted"
# entry would report a phantom carry-forward. A micro-dollar is far below any
# amount a return reports (cents) and far above float residue at these
# magnitudes.
SPLIT_EPSILON = 1e-6

#: Whose contributions each adult deducts: what the first adult puts in a spousal RRSP is
#: the first adult's deduction.
DEDUCTED_BY = {'primary': ('primary', 'spousal'), 'spouse': ('spouse',)}


def _is_claimable(entry: dict, year: int, roles: tuple) -> bool:
    """An undeducted entry of ``roles`` that may be claimed in ``year``.

    Issue #488: an entry carrying ``claimable_from`` (a declared contribution
    whose deduction the contributor deferred) is claimable only from that
    projection year on. An entry without the key -- every modelled
    savings-flow contribution and every opening-position seed -- is claimable
    as soon as it exists, exactly as before."""
    if entry['deducted'] or entry['role'] not in roles:
        return False
    # Issue #495: a scheduled slice is claimed only by claim_scheduled, in
    # its own year; no policy path may take it, early or late.
    if 'claim_in' in entry:
        return False
    return 'claimable_from' not in entry or entry['claimable_from'] <= year


class RRSPListLedger:
    """Plain-list RRSP ledger wrapper (jurisdiction-agnostic, DP#25).

    The canonical per-contribution RRSP deduction ledger. Stores entries as
    plain dicts (DP#25: jurisdiction-agnostic) so the simulation fold carries
    no Canada-specific class. The dead countries.canada.rrsp_ledger clone that
    once shadowed this was removed (#744, DP#9).
    """
    def __init__(self, entries: list = None):
        self._entries = entries or []

    @property
    def contributions(self):
        """Access entries list."""
        return self._entries

    @contributions.setter
    def contributions(self, value):
        self._entries = value

    def undeducted_total(self) -> float:
        """Total undeducted contribution amount."""
        return sum(e['amount'] for e in self._entries if not e['deducted'])

    def total_deducted(self) -> float:
        """Total deducted contribution amount."""
        return sum(e['amount'] for e in self._entries if e['deducted'])

    def total_tax_savings(self) -> float:
        """Total tax savings from all deducted contributions."""
        return sum(
            e['amount'] * (e.get('deduction_marginal_rate') or 0)
            for e in self._entries if e['deducted']
        )

    def add_contribution(self, year: int, amount: float, role: str = 'primary',
                         claimable_from: int = None, claim_in: int = None):
        """Add a contribution entry.

        Issue #488: ``claimable_from`` is the first projection year in which
        the contributor has ELECTED to claim the deduction (a declared
        ``registered_contributions[]`` entry with ``deduction_timing:
        deferred``). Until then the entry is undeducted and carried forward
        but no claim path may take it. ``None`` -- every modelled savings-flow
        contribution -- adds no key, so those entries are unchanged.

        Issue #495: ``claim_in`` is the one projection year a SCHEDULED slice
        is claimed in, whole, by :meth:`claim_scheduled`; the policy paths
        never take it. ``None`` adds no key.
        """
        entry = {
            'year': year, 'amount': amount, 'role': role,
            'deducted': False, 'deduction_year': None,
            'deduction_marginal_rate': None,
        }
        if claimable_from is not None:
            entry['claimable_from'] = claimable_from
        if claim_in is not None:
            entry['claim_in'] = claim_in
        self._entries.append(entry)

    def clone(self) -> 'RRSPListLedger':
        """Return an independent copy (shallow dict copies of entries).

        Issue #1059: entries are flat dicts of scalars, so a shallow copy
        per entry ({**e}) is sufficient.  The returned ledger shares no
        mutable containers with self (DP#26).
        """
        return RRSPListLedger([{**e} for e in self._entries])

    def _claimed_in_year(self, year: int, roles: tuple) -> float:
        """Amount of ``roles``' contributions already deducted in ``year``.

        Issue #286: several claims can fall in the SAME tax year. The per-year
        cap must see what an earlier one already claimed, or the next would
        claim the same income headroom again and re-create the
        impossible refund this function exists to prevent."""
        return sum(e['amount'] for e in self._entries
                   if e['deducted'] and e['deduction_year'] == year
                   and e['role'] in roles)

    def _claimable_for(self, year: int, roles: tuple) -> float:
        return sum(e['amount'] for e in self._entries
                   if _is_claimable(e, year, roles))

    def _mark_claimed(self, entry: dict, amount: float, year: int, rate: float):
        """Mark ``amount`` of ``entry`` as deducted in ``year``. The rest stays undeducted."""
        if amount < entry['amount']:
            entry['amount'] -= amount
            entry = {**entry, 'amount': amount}
            self._entries.append(entry)
        entry.update(deducted=True, deduction_year=year, deduction_marginal_rate=rate)

    def _scheduled_for(self, year: int, roles: tuple) -> list:
        return [e for e in self._entries if not e['deducted'] and e['role'] in roles
                and e.get('claim_in') == year]

    def waiting(self, year: int, roles: tuple) -> float:
        """What ``roles`` can still deduct in ``year``, with what was scheduled for it."""
        return self.scheduled(year, roles) + self._claimable_for(year, roles)

    def claim(self, year: int, amount: float, savings: float, roles: tuple) -> list:
        """Claim ``amount``, which saved ``savings`` in tax: what was scheduled for ``year``
        first, then the oldest contributions. Returns the claims, as the other paths do."""
        rate = savings / amount if amount else 0.0
        claims = []
        for entry in self._scheduled_for(year, roles) + [
                e for e in self._entries if _is_claimable(e, year, roles)]:
            if amount <= SPLIT_EPSILON:
                break
            part = min(amount, entry['amount'])
            if entry['amount'] - part <= SPLIT_EPSILON:
                part = entry['amount']
            amount -= part
            claims.append({'year': entry['year'], 'amount': part, 'rate': rate})
            self._mark_claimed(entry, part, year, rate)
        return claims

    def undeducted_by_owner(self) -> dict:
        """All that each adult can still deduct, in whatever year they meant to."""
        return {owner: sum(e['amount'] for e in self._entries
                           if not e['deducted'] and e['role'] in roles)
                for owner, roles in DEDUCTED_BY.items()}

    def scheduled(self, year: int, roles: tuple) -> float:
        """What the household fixed for ``year`` and that isn't claimed yet (#495)."""
        return sum(e['amount'] for e in self._scheduled_for(year, roles))

    def _claim_down_to(self, year: int, income: float, floor: float,
                       brackets: list, roles: tuple) -> dict:
        """Claim ``roles``' undeducted contributions, oldest first, until
        ``income`` (less what was already claimed this year) reaches ``floor``.

        Each claimed slice is valued at the bracket-fill rate of the income
        band it removes (``deduction_value``), never at a flat top rate
        (issue #546 / #286). Partial entries are split with the amount
        conserved: the claimed part becomes a new deducted entry, the rest
        stays undeducted. Every undeducted entry of ``roles`` is visited until
        the cap is exhausted -- never only the first match.

        Returns ``savings``, ``amount`` claimed, ``claims`` (per-slice year,
        amount, rate) and ``carried_forward`` (the claimable total left
        undeducted for ``roles`` -- deducted in a later year, never lost; an
        entry the contributor deferred past ``year`` is not counted, #488).
        """
        from tax_calculator import deduction_value

        already = self._claimed_in_year(year, roles)
        running_income = income - already
        cap = max(0.0, running_income - floor)
        # When the cap covers everything ``roles`` still has undeducted, every
        # entry is claimed WHOLE. Walking a float ``remaining`` down entry by
        # entry would drift below the last entry's amount (the float sum does
        # not reproduce exactly) and split off a sub-cent undeducted stub --
        # a phantom carry-forward the disclosure would then report.
        claim_all = cap >= self._claimable_for(year, roles)
        remaining = cap
        amount_claimed = 0.0
        total_savings = 0.0
        claims = []
        for entry in list(self._entries):
            # Issue #488: an entry whose deduction the contributor deferred
            # past this year is skipped -- carried, never claimed early.
            if not _is_claimable(entry, year, roles):
                continue
            if claim_all:
                claim_from = entry['amount']
            else:
                if remaining <= SPLIT_EPSILON:
                    break
                claim_from = min(remaining, entry['amount'])
                # A remainder below SPLIT_EPSILON is float noise, not an
                # undeducted contribution: claim the entry whole.
                if entry['amount'] - claim_from <= SPLIT_EPSILON:
                    claim_from = entry['amount']
            slice_savings = deduction_value(running_income, claim_from, brackets)
            slice_rate = slice_savings / claim_from if claim_from else 0.0
            total_savings += slice_savings
            running_income -= claim_from
            remaining -= claim_from
            amount_claimed += claim_from
            claims.append({'year': entry['year'], 'amount': claim_from,
                           'rate': slice_rate})
            self._mark_claimed(entry, claim_from, year, slice_rate)

        # Issue #488: an entry deferred past this year by the contributor's
        # own election is not "carried forward by the cap" -- it was never
        # claimable here -- so only the claimable remainder is reported.
        return {'savings': total_savings, 'amount': amount_claimed,
                'claims': claims,
                'carried_forward': self._claimable_for(year, roles)}

    def claim_scheduled(self, year: int, income: float, brackets: list,
                        roles: tuple) -> dict:
        """Issue #495: claim every undeducted slice of ``roles`` scheduled for
        ``year``, each WHOLE -- the household fixed the amount, so neither the
        useful-deduction cap nor the bracket target applies. Each slice is
        valued at the bracket-fill rate of the income it removes, after what
        was already claimed this year; a slice larger than the income still
        saves only the tax that income bore.

        Returns ``savings``, ``amount`` and ``claims`` (per-slice year,
        amount, rate), the shape the policy paths return.
        """
        from tax_calculator import deduction_value

        running_income = income - self._claimed_in_year(year, roles)
        total_savings = 0.0
        amount_claimed = 0.0
        claims = []
        for entry in self._entries:
            if (entry['deducted'] or entry['role'] not in roles
                    or entry.get('claim_in') != year):
                continue
            amount = entry['amount']
            slice_savings = deduction_value(running_income, amount, brackets)
            slice_rate = slice_savings / amount if amount else 0.0
            running_income -= amount
            total_savings += slice_savings
            amount_claimed += amount
            claims.append({'year': entry['year'], 'amount': amount,
                           'rate': slice_rate})
            entry['deducted'] = True
            entry['deduction_year'] = year
            entry['deduction_marginal_rate'] = slice_rate
        return {'savings': total_savings, 'amount': amount_claimed,
                'claims': claims}

    def claim_useful_deductions(self, year: int, income: float, brackets: list,
                                roles: tuple) -> dict:
        """Deduct-now (issue #286): claim ``roles``' undeducted contributions
        against ``income`` down to the lowest taxed income -- the point below
        which a deduction saves nothing (ITA s.146(5): the deduction is only
        useful up to the tax it reduces; the rest is carried forward, Schedule
        7). The excess stays undeducted in the ledger and is claimed in later
        years -- never refunded in this year, never lost.
        """
        return self._claim_down_to(year, income, lowest_taxed_floor(brackets),
                                   brackets, roles)

    def claim_deferred_deduction(self, year: int, income: float, brackets: list,
                                 bracket_target: float = 0.0) -> dict:
        """Claim the deduct-later slice for ``year`` at bracket-fill rates (DP#19).

        Deducts undeducted primary/spousal contributions down to
        ``bracket_target`` (the income floor the contributor wants to keep taxed
        at the higher bracket). Each claimed slice is valued at the marginal
        rate of the income band it removes, not a flat top rate (issue #546):
        as income is drawn toward ``bracket_target`` the slices fall through
        progressively lower brackets.

        With no declared target (``bracket_target <= 0``) the target is taken
        from the loaded brackets: the lowest bracket within ten rate points of
        the contributor's marginal rate, else the floor of the bracket the
        income sits in (issue #286: never a hard-coded dollar figure, DP#2/#13).
        Empty brackets raise ``ValueError``.

        Mutates the ledger (marks entries deducted, splitting partial claims).
        Returns a dict with ``savings``, ``amount`` deducted, ``claims`` -- a
        per-entry list of (year, amount, rate) for output surfacing -- and
        ``carried_forward``.
        """
        from tax_calculator import marginal_rate

        if not brackets:
            raise ValueError(
                "claim_deferred_deduction: no tax brackets were supplied, so "
                "the deduct-later target cannot be derived (issue #286, DP#32).")
        if bracket_target <= 0 and income > 0:
            mtr = marginal_rate(income, brackets)
            for i in range(len(brackets) - 1, 0, -1):
                if brackets[i]['min'] < income and brackets[i]['rate'] >= mtr - 0.10:
                    bracket_target = brackets[i]['min']
                    break
            if bracket_target <= 0:
                bracket_target = current_bracket_floor(income, brackets)

        return self._claim_down_to(year, income, bracket_target, brackets,
                                   ('primary', 'spousal'))

    def __len__(self):
        return len(self._entries)

    def __iter__(self):
        return iter(self._entries)


def ledger_undeducted_total(ledger: list) -> float:
    """Compute the total undeducted amount in an RRSP ledger.

    Compute the total undeducted amount in an RRSP ledger.
    The ledger is a list of dicts with 'deducted' and 'amount' keys.
    """
    return sum(e['amount'] for e in ledger if not e['deducted'])


def ledger_total_claimed(ledger: list, year: int = None) -> float:
    """Compute the total claimed deductions in an RRSP ledger.

    Args:
        ledger: List of contribution dicts
        year: If provided, only count deductions claimed in this year
    """
    total = 0.0
    for e in ledger:
        if e['deducted']:
            if year is None or e.get('deduction_year') == year:
                total += e['amount']
    return total


def ledger_total_tax_savings(ledger: list) -> float:
    """Compute the total tax savings from all deducted contributions in an RRSP ledger."""
    return sum(
        e['amount'] * (e.get('deduction_marginal_rate') or 0)
        for e in ledger if e['deducted']
    )
