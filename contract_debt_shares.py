"""The couple's share of each debt in ``liabilities[]`` (issue #696).

The couple owes its declared share of a debt: the balance, the payments and the
interest. ``keep_the_couples_share`` is the ONE place that applies it. Everything
that reads a debt afterwards gets the couple's part, already reduced, and never
looks at ``owner`` to work out an amount.

A lender looks at the whole debt on a home, whoever owes it. So what the others owe
on the home is kept apart, year by year, and only counts in the limits on borrowing.
"""
from __future__ import annotations

from typing import Any, Dict, List, NamedTuple, Optional

from contract_errors import ContractAdaptationError
from contract_people import _owner_shares

_LINES = ("heloc", "line_of_credit")
#: Rounding allowed when shares such as 33.3% are added up.
_SHARE_TOLERANCE = 0.0011


class CouplesDebts(NamedTuple):
    doc: Dict                         # the document, with the couple's part of each debt
    home_debt_of_others: List[float]  # owed by others on the home: today, then each year end
    not_counted: List[Dict[str, Any]]  # what the report says about each shared debt


def _checked_shares(debt: Dict, people: set) -> Dict[str, float]:
    """Who owes the debt. A document that doesn't say it completely is refused."""
    owner = debt["owner"]
    named = ([part["person"] for part in owner["joint"]] if isinstance(owner, dict)
             else [owner])
    for person in named:
        if person not in people:
            raise ContractAdaptationError(
                f"The debt {debt['id']!r} is owed by {person!r}, who isn't in `people`. "
                f"Correct its `owner`.")
        if named.count(person) > 1:
            raise ContractAdaptationError(
                f"The `owner` of the debt {debt['id']!r} names {person!r} twice. Give "
                f"each person one share.")
    shares = _owner_shares(owner)
    total = sum(shares.values())
    if abs(total - 1) > _SHARE_TOLERANCE:
        raise ContractAdaptationError(
            f"The shares of the debt {debt['id']!r} add up to {total:.4g} instead of 1. "
            f"Correct the `pct` of each person in its `owner`.")
    return {person: share / total for person, share in shares.items() if share > 0}


def debts_on_the_home(doc: Dict, home: Optional[Dict]) -> List[Dict]:
    """The debts the home secures, whoever owes them.

    A mortgage or a home-equity line that names no property is the home's. Beside one
    of the same kind that names the home, it could be anywhere, so the document is
    refused.
    """
    if home is None:
        return []
    debts = doc.get("liabilities", [])
    others = {prop["id"] for prop in doc["properties"]} - {home["id"]}
    named = [debt for debt in debts if debt.get("collateral") == home["id"]]
    unnamed = [debt for debt in debts if debt["kind"] in ("mortgage", "heloc")
               and debt.get("collateral") not in others | {home["id"]}]
    for debt in unnamed:
        for other in named:
            if other["kind"] == debt["kind"]:
                raise ContractAdaptationError(
                    f"The debt {debt['id']!r} names no property, while {other['id']!r} "
                    f"names the home. Give {debt['id']!r} its `collateral`: the id of the "
                    f"property that secures it.")
    return named + unnamed


def _couples_part(debt: Dict, share: float) -> Dict:
    """The same debt with every amount reduced to ``share``."""
    part = dict(debt)
    whole = debt["balance"]["amount"]
    part["balance"] = {**debt["balance"], "amount": whole * share}
    if debt["kind"] in _LINES:
        # The lender lends up to the limit, less what anybody has drawn.
        part["limit"] = debt["limit"] - whole * (1 - share)
    for block, amount in (("amortization", "payment_monthly"), ("cash_back", "amount"),
                          ("prepayment_privileges", "original_principal")):
        if debt.get(block) is not None:
            part[block] = {**debt[block], amount: debt[block][amount] * share}
    return part


def _balances(principal: float, rate: float, years: float, horizon: int) -> List[float]:
    """What is owed today, then at each year end, repaid like the couple's own part."""
    from countries.canada.rate_model import monthly_payment
    payment = monthly_payment(principal, rate, years)
    balances, balance = [principal], principal
    while balance > 0 and len(balances) <= horizon:
        for _ in range(12):
            balance = max(0.0, balance * (1 + rate / 12) - payment)
        if len(balances) >= years:
            balance = 0.0  # the last payment clears what rounding left
        balances.append(balance)
    return balances


def _others_part(debt: Dict, share: float, horizon: int) -> List[float]:
    """What the others owe on the home: today, then at each year end."""
    whole = debt["balance"]["amount"]
    if debt["kind"] == "mortgage":
        return _balances(whole * (1 - share), debt["rate"],
                         debt["amortization"]["years"], horizon)
    # The document doesn't say how others repay a line, so their part stays as it is.
    # A line that only they can use may be drawn to its limit at any time.
    return [debt["limit"] if share == 0 else whole * (1 - share)]


def _refuse_what_the_shares_make_impossible(doc: Dict, home_debts: List[Dict],
                                            others: Dict[str, List[str]],
                                            dropped: set) -> None:
    decisions = doc["decisions"]
    targets = ([(pre["id"], pre["target"]) for pre in decisions.get("loan_prepayments", [])]
               + [(entry["id"], entry["account"])
                  for entry in doc.get("registered_contributions", [])]
               + [(opt["id"], opt["source"]) for opt in decisions.get("borrow_to_invest", [])])
    for decision, target in targets:
        if target in dropped:
            raise ContractAdaptationError(
                f"{decision!r} uses the debt {target!r}, which is owed only by "
                f"{_names(others[target])}. The couple can't repay it or draw on it. "
                f"Remove {decision!r}, or correct the `owner` of the debt.")
    shared = [debt["id"] for debt in home_debts if debt["id"] in others]
    if shared and decisions.get("mortgage", {}).get("structure_options"):
        raise ContractAdaptationError(
            f"`decisions.mortgage.structure_options` splits the whole loan on the home, "
            f"but {_names(others[shared[0]])} owes part of {shared[0]!r}, and the "
            f"document doesn't say how each part would be shared. Remove "
            f"`structure_options`. To compare larger loans, declare "
            f"`refinance_options` with a percentage of the home's value.")


def _names(people: List[str]) -> str:
    return " and ".join(repr(person) for person in people)


def keep_the_couples_share(doc: Dict, home: Optional[Dict], couple: set,
                           extra_adults: List[str], horizon: int) -> CouplesDebts:
    """The document with each debt reduced to the part the couple owes.

    A debt they don't owe is left out. A debt that no property secures also counts
    the part of an extra adult whose accounts are in the projection. A debt they owe
    entirely is passed on unchanged.
    """
    debts = doc.get("liabilities", [])
    people = {person["id"] for person in doc["people"]}
    home_debts = debts_on_the_home(doc, home)
    kept, not_counted, parts = [], [], []
    others: Dict[str, List[str]] = {}
    dropped = set()
    for debt in debts:
        shares = _checked_shares(debt, people)
        secured = debt["kind"] in ("mortgage", "heloc") or debt.get("collateral") is not None
        counted = couple if secured else couple | set(extra_adults)
        outside = [person for person in shares if person not in counted]
        if not outside:
            kept.append(debt)
            continue
        others[debt["id"]] = outside
        share = sum(part for person, part in shares.items() if person in counted)
        if share > 0:
            kept.append(_couples_part(debt, share))
        else:
            dropped.add(debt["id"])
        on_the_home = any(debt is home_debt for home_debt in home_debts)
        if on_the_home:
            parts.append(_others_part(debt, share, horizon))
        not_counted.append({"debt": debt["id"], "counted": share, "others": outside,
                            "line": debt["kind"] in _LINES, "on_the_home": on_the_home})
    _refuse_what_the_shares_make_impossible(doc, home_debts, others, dropped)
    length = max((len(part) for part in parts), default=0)
    by_year = [sum(part[min(year, len(part) - 1)] for part in parts)
               for year in range(length)]
    return CouplesDebts({**doc, "liabilities": kept} if others else doc,
                        by_year if any(by_year) else [], not_counted)
