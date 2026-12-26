"""Every person a document names must be one it declares (issue #550).

The schema types each field that names a person as ``$defs.person_id``. That
definition carries the keyword ``x-refers-to``, which ``contract_schema`` gives
to the validator, so a new field is checked without being listed anywhere.

``outside_people`` declares people who aren't part of the household, such as a
grandparent who co-owns a cottage. A field accepts one only when it is typed as
``$defs.person_or_outsider_id``. Anywhere else the program would count the
outsider's part as the couple's, so it refuses. ``x-outsider-refused``, beside
the field, says what would go wrong.

The check proves that an id exists, not that it is the right person.
"""

from typing import Any, Dict, Iterator, List, NamedTuple, Optional, Set, Tuple

import jsonschema

from contract_errors import ContractAdaptationError
from contract_people import _owner_shares
from contract_property import _find_property

REFERS_TO = "x-refers-to"
OUTSIDER_REFUSED = "x-outsider-refused"
PEOPLE_OR_OUTSIDERS = "people or outside_people"
_NOT_FOLLOWED = "The program can't follow a person outside the household here yet."


class DeclaredIds(NamedTuple):
    people: List[str]
    outside_people: List[str]
    named_outsiders: Dict[str, str]


def named_outsiders(doc: Dict) -> Dict[str, str]:
    """How a refusal names each person in ``outside_people``, by id."""
    return {person["id"]: f"{person['id']!r} ({person['relationship']}), who is in "
                          "outside_people[]"
            for person in doc.get("outside_people", [])}


def declared_ids(document: Any) -> Optional[DeclaredIds]:
    """The ids in both lists, or None when a list is malformed.

    The schema reports a malformed list itself. Checking references against it
    would only add noise.
    """
    if not isinstance(document, dict):
        return None
    lists = []
    for block, labels in (("people", ["id"]), ("outside_people", ["id", "relationship"])):
        entries = document.get(block, [])
        if not isinstance(entries, list) or not all(
                isinstance(entry, dict) and all(
                    isinstance(entry.get(label), str) for label in labels)
                for entry in entries):
            return None
        lists.append([entry["id"] for entry in entries])
    return DeclaredIds(*lists, named_outsiders(document))


def person_id_keyword(declared: Optional[DeclaredIds]):
    """The validator function of ``x-refers-to`` for one document."""
    def check(validator, target, instance, schema):
        if declared is None or not isinstance(instance, str) or instance in declared.people:
            return
        allows_outsider = target == PEOPLE_OR_OUTSIDERS
        if allows_outsider and instance in declared.outside_people:
            return
        lists = "people[] or outside_people[]" if allows_outsider else "people[]"
        yield jsonschema.ValidationError(
            f"names {instance!r}, but no person with that id is declared in {lists}. "
            f"Declared: {sorted(declared.people + declared.outside_people * allows_outsider)}.")
    return check


def person_errors(error, schema: Dict, declared: DeclaredIds) -> Optional[list]:
    """The errors to print for ``error`` when a person's id caused it, else None.

    An owner is one person or a joint list, so its reason is inside the branch
    that holds the id. Everything else wrong in that branch is printed too.
    """
    if error.validator == REFERS_TO:
        if error.instance in declared.named_outsiders:
            reason = _outsider_reason(schema, error.absolute_schema_path)
            error.message = f"names {declared.named_outsiders[error.instance]}. {reason}"
        return [error]
    causes = [(cause, person_errors(cause, schema, declared))
              for cause in error.context]
    branches = {cause.schema_path[0] for cause, found in causes if found is not None}
    if not branches:
        return None
    return [reason for cause, found in causes if cause.schema_path[0] in branches
            for reason in (found if found is not None else [cause])]


def _outsider_reason(schema: Dict, path) -> str:
    """The ``x-outsider-refused`` text nearest to the end of a schema path.

    The path names no ``$ref``, so each one is followed on the way.
    """
    node: Any = schema
    reason = _NOT_FOLLOWED
    for step in path:
        while isinstance(node, dict) and step not in node:
            node = schema["$defs"][node["$ref"].removeprefix("#/$defs/")]
            reason = node.get(OUTSIDER_REFUSED, reason)
        node = node[step]
        if isinstance(node, dict):
            reason = node.get(OUTSIDER_REFUSED, reason)
    return reason


def duplicate_ids(declared: DeclaredIds) -> Iterator[Tuple[str, str]]:
    """``(path, message)`` for each id that was already declared."""
    seen: Dict[str, str] = {}
    for block, ids in (("people", declared.people),
                       ("outside_people", declared.outside_people)):
        for position, person_id in enumerate(ids):
            path = f"{block}/{position}/id"
            if person_id in seen:
                yield path, (f"{person_id!r} is already declared at {seen[person_id]}. "
                             "Each person needs their own id.")
            else:
                seen[person_id] = path


def _holders(account: Dict) -> Set[str]:
    """The owners of an account, with the subscribers of an RESP."""
    subscribers = account["resp"]["subscribers"] if account["kind"] == "resp" else []
    return set(_owner_shares(account["owner"])) | set(subscribers)


def resps_opened_outside(doc: Dict) -> List[Dict]:
    """The RESPs held only by people outside the household (issue #877)."""
    return [account for account in doc["accounts"]
            if account["kind"] == "resp" and _holders(account) <= set(named_outsiders(doc))]


def _refuse_accounts_held_outside(doc: Dict, outsiders: Dict[str, str]) -> None:
    """Refuse an account that somebody outside the household holds, except an RESP
    that only they hold and that declares each child's history."""
    opened_outside = resps_opened_outside(doc)
    for account in doc["accounts"]:
        holders = _holders(account)
        others = sorted(holders & set(outsiders))
        if not others:
            continue
        where = f"Account {account['id']!r} is partly or wholly held by {outsiders[others[0]]}."
        if account["kind"] != "resp":
            raise ContractAdaptationError(
                f"{where} The program would count the whole account as the couple's. Enter only "
                "the couple's part of the balance and of its cost, with the couple as its "
                "owner, or leave the account out if they own none of it (issue #875).")
        if account not in opened_outside:
            inside = sorted(holders - set(outsiders))
            raise ContractAdaptationError(
                f"{where} It is also held by {inside[0]!r}, who is in people[]. The program "
                "can't divide one RESP between the household and somebody outside it "
                "(issue #877).")
        if account["resp"].get("beneficiary_history") is None:
            raise ContractAdaptationError(
                f"{where} Its money stays out of the couple's figures, but its contributions "
                "and grants count toward each child's limits. Add "
                "`resp.beneficiary_history` to it, with each child's amounts by year "
                "(issue #877).")


#: Kinds whose ``beneficiary`` reaches no calculation. A TFSA isn't one: its value at death is
#: tax-free, whoever receives it.
_HEIR_NOT_READ = frozenset({"fhsa", "resp"})


def refuse_outsiders_not_counted(doc: Dict, adults: Set[str]) -> None:
    """Refuse an outsider where the field allows one but this entry can't.

    Each case depends on more than the field, so the schema can't state it.
    ``adults`` are the people whose own tax the projection follows.
    """
    outsiders = named_outsiders(doc)
    if not outsiders:
        return
    _refuse_accounts_held_outside(doc, outsiders)
    home = _find_property(doc, "principal")
    for prop in doc["properties"]:
        others = sorted(set(outsiders) & set(_owner_shares(prop["owner"])))
        if not others:
            continue
        where = (f"Property {prop['id']!r} is partly or wholly owned by "
                 f"{outsiders[others[0]]}.")
        if home is not None and prop["id"] == home["id"]:
            raise ContractAdaptationError(
                f"{where} It is the household's home, and the estate would count all of its "
                "value as the couple's. The program can't count a part of a home yet "
                "(issue #768).")
        debts = [debt["id"] for debt in doc["liabilities"]
                 if debt.get("collateral") == prop["id"]]
        if debts:
            raise ContractAdaptationError(
                f"{where} The debt {debts[0]!r} is secured by it, and the program would count "
                "only a part of that debt, even if the couple owes all of it (issue #696).")
    for account in doc["accounts"]:
        if account["kind"] in _HEIR_NOT_READ and account.get("beneficiary") in outsiders:
            raise ContractAdaptationError(
                f"Account {account['id']!r} names {outsiders[account['beneficiary']]}, as its "
                "beneficiary. The program doesn't read the beneficiary of this kind of account "
                "yet. Leave `beneficiary` null (issue #876).")
    for person in doc["people"]:
        for period in person.get("study_periods", []):
            if person["id"] in adults and period.get("transfer_to") in outsiders:
                raise ContractAdaptationError(
                    f"people[{person['id']!r}].study_periods transfers the tuition credit to "
                    f"{outsiders[period['transfer_to']]}. The program would "
                    "keep the credit and take it off this person's own tax later. It can't "
                    "count that transfer yet (issue #880).")
