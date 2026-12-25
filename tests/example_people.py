"""Shared helper for tests that keep only some people of the shipped example."""


def _names(owner):
    if isinstance(owner, dict):
        return {holder["person"] for holder in owner["joint"]}
    return {owner}


def drop_entries_of_absent_people(doc):
    """Remove the entries that name a person who is no longer in ``people``.

    A test that trims ``people`` must also trim what those people owned or
    were named in, or the document names people it doesn't declare. The
    accounts are left to the caller, because each test keeps its own set.
    Returns ``doc``, changed in place.
    """
    present = {person["id"] for person in doc["people"]}
    for block in ("liabilities", "properties"):
        doc[block] = [entry for entry in doc[block]
                      if _names(entry["owner"]) <= present]
    doc["assumptions"]["mortality"] = [
        belief for belief in doc["assumptions"]["mortality"]
        if belief["person"] in present]
    doc["estate"]["life_insurance"] = [
        policy for policy in doc["estate"]["life_insurance"]
        if {policy["owner"], policy["insured"], policy["beneficiary"]} <= present]
    return doc
