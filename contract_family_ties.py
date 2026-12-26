"""What the document's relationships allow (issue #880).

``people[].relationships`` and ``outside_people[].relationships`` say who is whose spouse and
whose parent. A student's tuition credit only goes to somebody whom these make a spouse, a parent
or a grandparent: Income Tax Act, sections 118.8 and 118.9, and subsection 252(2), under which
the spouse's parents and grandparents count too. A parent's spouse is a parent as well, under
252(1)(c), and a grandparent's spouse is a grandparent, under 252(2)(d)(ii).
"""

import graphlib
from typing import Dict, List, Set

from contract_errors import ContractAdaptationError
from contract_person_ids import named_outsiders


def _parents(doc: Dict) -> Dict[str, List[str]]:
    """Who declares themselves the parent of each person, in either list."""
    parents: Dict[str, List[str]] = {}
    for person in doc["people"] + doc.get("outside_people", []):
        for tie in person.get("relationships", []):
            if tie["type"] == "parent_of":
                parents.setdefault(tie["person"], []).append(person["id"])
    return parents


def refuse_circular_parents(doc: Dict) -> None:
    """Refuse a document in which somebody is their own ancestor."""
    try:
        graphlib.TopologicalSorter(_parents(doc)).prepare()
    except graphlib.CycleError as error:
        circle = " -> ".join(repr(person) for person in error.args[1])
        raise ContractAdaptationError(
            f"The parent_of relationships go in a circle: {circle}. Nobody can be their own "
            "ancestor. Correct one of them.") from None


def _spouses(doc: Dict, person_id: str) -> Set[str]:
    """One spouse declares the other, so both directions are read.

    The program ignores the date on which a marriage ended (#360), so a former spouse counts too.
    """
    pairs = [(person["id"], tie["person"]) for person in doc["people"]
             for tie in person["relationships"] if tie["type"] == "spouse_of"]
    return ({other for one, other in pairs if one == person_id}
            | {one for one, other in pairs if other == person_id})


def refuse_transfers_not_allowed(doc: Dict) -> None:
    """Refuse a tuition transfer to somebody who can't receive the credit."""
    parents = _parents(doc)
    outsiders = named_outsiders(doc)

    def parents_of(group: Set[str]) -> Set[str]:
        declared = {parent for person in group for parent in parents.get(person, [])}
        return declared.union(*(_spouses(doc, parent) for parent in declared))

    for student in doc["people"]:
        spouses = _spouses(doc, student["id"])
        their_parents = parents_of({student["id"]} | spouses)
        allowed = spouses | their_parents | parents_of(their_parents)
        for period in student.get("study_periods", []):
            recipient = period.get("transfer_to")
            if recipient is None or recipient in allowed:
                continue
            transfer = f"people[{student['id']!r}].study_periods transfers the tuition credit to "
            law = "The law only allows a transfer to the student's spouse, parent or grandparent"
            if recipient in outsiders:
                raise ContractAdaptationError(
                    f"{transfer}{outsiders[recipient]}. {law}, and the document doesn't say that "
                    f"{recipient!r} is one of them. If they are, add "
                    '{"type": "parent_of", "person": ...} to their relationships. If not, set '
                    "transfer_to to null (issue #880).")
            raise ContractAdaptationError(
                f"{transfer}{recipient!r}. {law}, and the document's relationships don't make "
                f"{recipient!r} one of them. Set transfer_to to null, or add the missing "
                "relationship (issue #880).")
