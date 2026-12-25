"""The household's accounts, each with its owners where they are recorded (issue #602).

The per-adult stores in ``jurisdiction_state['canada']`` already know who owns
what. Code that read "the first entry" lost it: a second FHSA went unread, and a
spouse's withdrawal was taxed as the primary's. Here there is no first account,
no index and no default owner. Code that needs one person's account loops and
reads ``account.owners``.

- ``each``, ``total`` and ``capacity`` always ask for a ``group``, so an extra
  adult's or a child's money can't be counted as the couple's by accident. Only
  ``total_without_children`` doesn't. A person's group comes from their role in
  the config, never from their position in a store.
- Room belongs to a person, not to an account. A spousal RRSP contribution uses
  the contributor's RRSP room and lands in the other spouse's account.
- The methods that change something return a new collection (DP#26).
- A kind that a method can't handle raises (DP#32), and so does an unknown name.
- Nothing here computes tax.

Not here: the reserve, the deposit product and the readvance investments, which
the state holds outside its account stores, and a standalone labour-sponsored
fund, whose balance the engine doesn't hold at all (#643).

The storage format is unchanged: ``from_state`` reads the existing stores.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from member_config import find_member_by_role


class Kind(Enum):
    RRSP = 'rrsp'
    SPOUSAL_RRSP = 'spousal_rrsp'
    TFSA = 'tfsa'
    FHSA = 'fhsa'
    LIRA = 'lira'
    LIF = 'lif'
    RESP = 'resp'
    NON_REG = 'non_reg'


class Group(Enum):
    COUPLE = 'couple'
    EXTRA_ADULTS = 'extra_adults'
    CHILDREN = 'children'


# The kinds where each person has their own contribution limits.
_LIMITED = (Kind.RRSP, Kind.TFSA, Kind.FHSA)


@dataclass(frozen=True)
class Limits:
    """What one person may still put in one kind of account. ``lifetime_limit``
    is None for a kind that has no lifetime limit."""
    room: float
    lifetime_used: float = 0.0
    lifetime_limit: Optional[float] = None

    def left(self) -> float:
        """The smaller of the room and what is left of the lifetime limit."""
        room = max(0.0, self.room)
        if self.lifetime_limit is None:
            return room
        return min(room, max(0.0, self.lifetime_limit - self.lifetime_used))

    def after(self, amount: float) -> 'Limits':
        used = self.lifetime_used if self.lifetime_limit is None else self.lifetime_used + amount
        return replace(self, room=self.room - amount, lifetime_used=used)


@dataclass(frozen=True)
class LockedInTerms:
    """LIRA and LIF. ``conversion_year`` is 0 when no early conversion was chosen."""
    birth_year: int
    jurisdiction: str
    reference_rate: float
    conversion_year: int = 0


@dataclass(frozen=True)
class RespTerms:
    contributions: float
    cesg: float
    qesi: float


@dataclass(frozen=True)
class NonRegTerms:
    cost_base: float


@dataclass(frozen=True)
class Account:
    """One account. ``owners`` is ((person_id, share), ...) with shares that sum
    to 1, or None where the stores don't record who owns it: the RESPs and the
    non-registered pot. A loop over None raises, so no rule can treat such a pot
    as owned by nobody."""
    id: str
    kind: Kind
    group: Optional[Group]  # None when read without a config
    owners: Optional[Tuple[Tuple[str, float], ...]]
    balance: float
    terms: object = None


@dataclass(frozen=True)
class OwnedAccounts:
    _accounts: Tuple[Account, ...] = ()  # read through each() or total(), which ask for a group
    # (person id, kind) -> that person's limits, for the kinds in _LIMITED.
    person_limits: Mapping[Tuple[str, Kind], Limits] = field(default_factory=dict)
    person_groups: Optional[Mapping[str, Group]] = None  # None when read without a config

    @classmethod
    def from_state(cls, state, config=None) -> 'OwnedAccounts':
        """Read the stores of a ``SimState``.

        ``config`` says who is in the couple, who is an extra adult, and which
        child each entry of the children's store belongs to: the state records
        none of it. Without a config only the adults' accounts and the shared
        pots are read, no account has a group, and a method that needs one raises."""
        from canada_state_accessors import _canada_fhsa_limits

        canada = state.jurisdiction_state.get('canada')
        if not isinstance(canada, dict):
            canada = {}
        rrsp, tfsa, fhsa, lira, lif = (canada.get(store, {}) for store in (
            'adult_rrsp', 'adult_tfsa', 'adult_fhsa', 'adult_lira', 'adult_lif'))
        groups = None if config is None else _groups(config)
        household = None if config is None else Group.COUPLE  # the shared pots
        accounts: List[Account] = []
        limits: Dict[Tuple[str, Kind], Limits] = {}

        def add(kind: Kind, pid: str, balance: float, terms: object = None) -> None:
            accounts.append(Account(f'{kind.value}:{pid}', kind, None if groups is None else groups.get(pid),
                                    ((pid, 1.0),), balance, terms))

        for pid, e in rrsp.items():
            add(Kind.RRSP, pid, e.get('own', 0.0))
            add(Kind.SPOUSAL_RRSP, pid, e.get('spousal_as_annuitant', 0.0))
            limits[pid, Kind.RRSP] = Limits(e.get('own_room', 0.0))
        for pid, e in tfsa.items():
            add(Kind.TFSA, pid, e.get('balance', 0.0))
            limits[pid, Kind.TFSA] = Limits(e.get('room', 0.0))
        for pid, e in fhsa.items():
            add(Kind.FHSA, pid, e.get('balance', 0.0))
            limits[pid, Kind.FHSA] = Limits(
                e.get('room', 0.0), e.get('lifetime_used', 0.0),
                e.get('lifetime_limit', _canada_fhsa_limits()[2]))
        for kind, store in ((Kind.LIRA, lira), (Kind.LIF, lif)):
            for pid, e in store.items():
                add(kind, pid, e.get('balance', 0.0), LockedInTerms(
                    e.get('birth_year', 0), e.get('jurisdiction', 'federal'),
                    e.get('reference_rate', 0.06), e.get('conversion_year', 0)))

        def resp_part(store: str, i: int) -> float:
            values = canada.get(store, [])
            return values[i] if i < len(values) else 0.0

        for i, balance in enumerate(canada.get('resp_balances', [])):
            accounts.append(Account(f'resp:{i}', Kind.RESP, household, None, balance, RespTerms(
                *(resp_part(s, i) for s in ('resp_contributions', 'resp_cesg', 'resp_qesi')))))
        accounts.append(Account('non_reg', Kind.NON_REG, household, None,
                                state.non_reg_balance, NonRegTerms(state.non_reg_acb)))

        if config is not None:
            stored = canada.get('child_accounts', [])
            if stored and len(stored) != len(config.children):
                raise ValueError(f'{len(stored)} children have accounts in the state, and the '
                                 f'config has {len(config.children)} children')
            for i, (child, e) in enumerate(zip(config.children, stored)):
                pid = _child_id(child, i)
                for kind in _LIMITED:
                    add(kind, pid, e[f'{kind.value}_balance'])
                    limits[pid, kind] = Limits(e[f'{kind.value}_room'])
                limits[pid, Kind.FHSA] = replace(
                    limits[pid, Kind.FHSA], lifetime_limit=e['fhsa_lifetime_remaining'])
                add(Kind.NON_REG, pid, e['non_reg_balance'], NonRegTerms(e['non_reg_acb']))
            strangers = sorted({pid for a in accounts for pid, _ in a.owners or ()} - set(groups),
                               key=str)
            if strangers:
                raise ValueError(f'{strangers} own accounts and are not in the config')
        return cls(tuple(accounts), limits, groups)

    # ── Reading ──────────────────────────────────────────────────────────────

    def each(self, group: Group, kind: Optional[Kind] = None) -> Tuple[Account, ...]:
        self._check_grouped()
        group = Group(group)
        kind = None if kind is None else Kind(kind)
        return tuple(a for a in self._accounts
                     if a.group is group and (kind is None or a.kind is kind))

    def total(self, group: Group, kind: Optional[Kind] = None) -> float:
        return sum(a.balance for a in self.each(group, kind))

    def total_without_children(self) -> float:
        """Every adult's accounts and the shared pots. This is the one total that
        needs no config, because it doesn't tell the couple from an extra adult.
        For the couple's money, use ``total(Group.COUPLE)``."""
        return sum(a.balance for a in self._accounts if a.group is not Group.CHILDREN)

    def limits(self, person_id: str, kind: Kind) -> Limits:
        """A spousal RRSP has no room of its own: it answers with the person's
        RRSP limits, which a contribution to it uses."""
        kind = Kind(kind)
        kind = _limited(Kind.RRSP if kind is Kind.SPOUSAL_RRSP else kind)
        return self.person_limits[person_id, kind]

    def capacity(self, group: Group, kind: Kind) -> float:
        """What the people in ``group`` can still put in, together.

        Each person's smaller limit is taken first, and those are added (#588).
        The smaller of two household totals is too high when one person has room
        but no lifetime amount left. A spousal RRSP is refused, because it would
        count the RRSP room a second time."""
        self._check_grouped()
        group, kind = Group(group), _limited(kind)
        return sum(limits.left() for (pid, k), limits in self.person_limits.items()
                   if k is kind and self.person_groups[pid] is group)

    # ── Changing: each returns a new collection ──────────────────────────────

    def with_balance(self, account_id: str, new_balance: float) -> 'OwnedAccounts':
        """For growth, fees and withdrawals. New money goes through ``contribute``."""
        return self._with_account(replace(self._account(account_id), balance=new_balance))

    def with_limits(self, person_id: str, kind: Kind, limits: Limits) -> 'OwnedAccounts':
        """For the new room of each year."""
        kind = _limited(kind)
        self.person_limits[person_id, kind]  # an unknown person is an error
        return replace(self, person_limits={**self.person_limits, (person_id, kind): limits})

    def contribute(self, account_id: str, amount: float,
                   contributor: str) -> Tuple['OwnedAccounts', float]:
        """Put new money in, up to what the contributor's limits allow. The
        balance and the limits change together. Returns (accounts, booked): the
        caller places the rest."""
        if amount < 0:
            raise ValueError(f'a contribution cannot be negative: {amount}')
        account = self._account(account_id)
        self._check_grouped()
        group = self.person_groups[contributor]  # an unknown person is an error
        if account.kind is Kind.NON_REG:
            terms = replace(account.terms, cost_base=account.terms.cost_base + amount)
            return self._with_account(
                replace(account, balance=account.balance + amount, terms=terms)), amount
        limits_kind = _limited(Kind.RRSP if account.kind is Kind.SPOUSAL_RRSP else account.kind)
        owns_it = any(pid == contributor for pid, _ in account.owners)
        if account.kind is Kind.SPOUSAL_RRSP and (
                owns_it or not group is account.group is Group.COUPLE):
            raise ValueError(f'only the annuitant\'s spouse contributes to {account_id}, '
                             f'not {contributor}')
        if account.kind is not Kind.SPOUSAL_RRSP and not owns_it:
            raise ValueError(f'{contributor} does not own {account_id}, and it uses its owner\'s room')
        limits = self.limits(contributor, limits_kind)
        booked = min(amount, limits.left())
        after = self._with_account(replace(account, balance=account.balance + booked))
        return after.with_limits(contributor, limits_kind, limits.after(booked)), booked

    def fill(self, kind: Kind, amount: float,
             order: Sequence[str]) -> Tuple['OwnedAccounts', Dict[str, float], float]:
        """Share one amount between people, in ``order``, each in their own
        account. Returns (accounts, booked by person, left over). The caller
        must place or report what is left over."""
        kind = _limited(kind)
        if amount < 0:
            raise ValueError(f'a contribution cannot be negative: {amount}')
        accounts, left = self, amount
        booked: Dict[str, float] = {}
        for pid in order:
            accounts, taken = accounts.contribute(f'{kind.value}:{pid}', left, pid)
            booked[pid] = booked.get(pid, 0.0) + taken
            left -= taken
        return accounts, booked, left

    # ── Helpers ──────────────────────────────────────────────────────────────

    def _account(self, account_id: str) -> Account:
        for account in self._accounts:
            if account.id == account_id:
                return account
        raise KeyError(account_id)

    def _with_account(self, new: Account) -> 'OwnedAccounts':
        return replace(self, _accounts=tuple(new if a.id == new.id else a for a in self._accounts))

    def _check_grouped(self) -> None:
        if self.person_groups is None:
            raise ValueError('these accounts were read without a config, so nobody has a '
                             'group: pass it to from_state')


# ── Inside a year ────────────────────────────────────────────────────────────
#
# While a year is computed, the rules keep one FHSA and one LIF in fields of their
# own. These functions give them back their owners (issue #720).

def single_account_owners(state) -> Dict[Kind, str]:
    """Who owns the FHSA and the LIF that a year keeps in fields of their own. It is
    the first owner in each store: the spouse, when only they have one."""
    canada = state.jurisdiction_state.get('canada')
    if not isinstance(canada, dict):
        return {}
    stores = {Kind.FHSA: canada.get('adult_fhsa'), Kind.LIF: canada.get('adult_lif')}
    return {kind: next(iter(store)) for kind, store in stores.items() if store}


def accounts_in_progress(ws, config) -> OwnedAccounts:
    """The FHSAs and the LIF of the adults, as this year's rules have left them so
    far. No other account is in here, and nobody's limits."""
    groups = _groups(config)
    balances = [(kind, pid, ws.new_fhsa_bal if kind is Kind.FHSA else ws.new_lif_balance)
                for kind, pid in ws.single_account_owners.items()]
    balances += [(Kind.FHSA, pid, entry['balance'])
                 for pid, entry in ws.new_further_fhsa.items()]
    return OwnedAccounts(tuple(
        Account(f'{kind.value}:{pid}', kind, groups[pid], ((pid, 1.0),), balance)
        for kind, pid, balance in balances), {}, groups)


def store_in_progress(ws, accounts: OwnedAccounts) -> None:
    """Put the balances of ``accounts_in_progress`` back, after a withdrawal."""
    for account in accounts._accounts:
        (pid, _), = account.owners
        if account.kind is Kind.LIF:
            ws.new_lif_balance = account.balance
        elif pid in ws.new_further_fhsa:
            ws.new_further_fhsa = {**ws.new_further_fhsa, pid: {
                **ws.new_further_fhsa[pid], 'balance': account.balance}}
        else:
            ws.new_fhsa_bal = account.balance


def first_home_accounts(ws, config, buyer: str) -> Dict[str, float]:
    """What ``buyer`` can withdraw for a first home (issue #711): their own RRSP, and
    the household's first FHSA, whoever owns it (#326)."""
    return {'fhsa_balance': ws.new_fhsa_bal,
            'rrsp_balance': getattr(ws, _own_rrsp_field(config, buyer))}


def close_first_home_accounts(ws, config, buyer: str, fhsa_balance: float,
                              rrsp_balance: float) -> None:
    """Store what the withdrawal left. The FHSA closes: it takes no more money."""
    setattr(ws, _own_rrsp_field(config, buyer), rrsp_balance)
    ws.new_fhsa_bal = fhsa_balance
    ws.new_fhsa_room = 0.0
    ws.new_fhsa_lifetime_used = ws.opening_fhsa_lifetime_limit


def _own_rrsp_field(config, person_id: str) -> str:
    for role, name in (('primary', 'new_rrsp_bal'), ('spouse', 'new_spouse_rrsp_bal')):
        member = find_member_by_role(config.family_members, role)
        if member is not None and member.get('id', member.get('role')) == person_id:
            return name
    raise ValueError(f"{person_id!r} is not in the couple, so this year's rules hold "
                     'no RRSP of theirs')


def lif_room_left(ws) -> float:
    """What the LIF's legal maximum still allows this year, after the forced
    minimum and what the retirement drawdown took."""
    return max(0.0, ws.lif_maximum_withdrawal - ws.lif_withdrawal
               - sum(ws.lif_drawn_by_owner.values()))


def _limited(kind: Kind) -> Kind:
    kind = Kind(kind)
    if kind not in _LIMITED:
        raise ValueError(f'{kind.value} has no contribution limits of its own per person')
    return kind


def _child_id(child: dict, index: int) -> str:
    """A hand-written config may leave a child without an id."""
    pid = child.get('id')
    return f'child {index}' if pid is None else pid


def _groups(config) -> Dict[str, Group]:
    couple = [find_member_by_role(config.family_members, role) for role in ('primary', 'spouse')]
    people = [(m.get('id', m.get('role')), Group.COUPLE if any(m is c for c in couple)
               else Group.EXTRA_ADULTS) for m in config.adults()]
    people += [(_child_id(child, i), Group.CHILDREN) for i, child in enumerate(config.children)]
    groups = dict(people)
    if len(groups) != len(people):
        raise ValueError(f'two people share an id: {sorted((pid for pid, _ in people), key=str)}')
    return groups
