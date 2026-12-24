"""The ``people[]`` namespace: who the household is, and what each person
becomes in the internal config.

Three jobs, in the order ``to_internal_config`` needs them:

1. **Selection** -- ``_find_primary_and_spouse`` picks the ONE couple the
   engine's two-slot compute drives, and ``admit_people`` partitions everybody
   else into dependent children, additional accumulating adults, and a loud
   refusal for anyone the engine could only hold by dropping a fact about them
   (issues #698/#899).
2. **Dated income** -- an employment income that has not started at ``as_of``
   pays nothing today but IS reached by the projection, so it becomes a dated
   ``income_segments`` entry rather than a flattened $0 (issue #653).
3. **Mapping** -- ``_map_member`` / ``_map_child`` turn one person into the
   member dict ``SimState.initial`` seeds, and ``_map_registered_balances``
   attributes every rrsp/tfsa/spousal_rrsp/fhsa opening balance to its owner
   or refuses loudly (issue #647: money conservation across the boundary).

``_owner_shares`` lives here too: an owner_ref is a reference to PEOPLE (a
bare person id, or a ``{'joint': [...]}`` percentage split -- #601), and
accounts, properties and liabilities all resolve one.
"""
from __future__ import annotations

import logging
from datetime import date as _date
from typing import Any, Dict, List, Optional

from contract_claim_schedule import validate_claim_slices
from contract_disability import (
    disability_segments, merge_segments, refuse_past_retirement,
)
from contract_errors import ContractAdaptationError, ContractValidationError

logger = logging.getLogger(__name__)


def _people_by_id(doc: Dict) -> Dict[str, Dict]:
    return {p["id"]: p for p in doc["people"]}


def stale_contribution_rooms(doc: Dict) -> List[Dict]:
    """Rooms older than the document, accepted only when provenance names them.

    A contribution-room declaration is a point-in-time fact (``as_of``), but
    the engine has no way to age it: a contribution made after its statement
    can spend the room while the declaration still says it is available. The
    contract therefore requires an older room to be explicitly acknowledged by
    a provenance entry at ``/people/<i>/room/<kind>``. An unacknowledged older
    room is a loud load error; an acknowledged one is returned so the fidelity
    output can name both dates (issue #565).

    Rooms dated on or after the document are declarations from a current or
    later statement, not stale observations, and need no entry.
    """
    document_as_of = doc["as_of"]
    document_date = _date.fromisoformat(document_as_of)
    provenance = doc.get("provenance")
    provenance = {} if provenance is None else provenance
    stale: List[Dict] = []
    unacknowledged: List[Dict] = []

    for index, person in enumerate(doc["people"]):
        for kind, grant in person["room"].items():
            if grant is None:
                continue
            room_as_of = grant["as_of"]
            if _date.fromisoformat(room_as_of) >= document_date:
                continue
            pointer = f"/people/{index}/room/{kind}"
            record = {
                "pointer": pointer,
                "person": person["id"],
                "kind": kind,
                "contribution_room": grant["contribution_room"],
                "room_as_of": room_as_of,
                "document_as_of": document_as_of,
            }
            if pointer in provenance:
                stale.append(record)
            else:
                unacknowledged.append(record)

    if unacknowledged:
        details = "\n".join(
            f"  - {record['pointer']}: room as_of {record['room_as_of']} "
            f"is older than document as_of {record['document_as_of']}"
            for record in unacknowledged
        )
        raise ContractValidationError(
            "Stale contribution room is not acknowledged by provenance "
            "(issue #565):\n" + details
            + "\nAdd a provenance entry at the room's pointer explaining its "
              "date, or refresh the declaration."
        )
    return stale


def _find_primary_and_spouse(doc: Dict) -> (str, Optional[str]):
    """Pick ONE couple to drive the legacy engine (documented Phase 1
    limitation -- see module docstring). Preference order: the person named
    by ``decisions.horizon.person`` (and their spouse, if any); else the
    first ``spouse_of`` pair found; else the first person alone."""
    people = _people_by_id(doc)
    horizon_person = doc["decisions"]["horizon"]["person"]  # schema-required; caller has already validated
    if horizon_person and horizon_person in people:
        primary_id = horizon_person
    else:
        primary_id = None
        for pid, p in people.items():
            if any(r["type"] == "spouse_of" for r in p.get("relationships", [])):
                primary_id = pid
                break
        if primary_id is None:
            primary_id = next(iter(people))

    spouse_id = None
    for r in people[primary_id].get("relationships", []):
        if r["type"] == "spouse_of":
            spouse_id = r["person"]
            break
    if spouse_id is None:
        for pid, p in people.items():
            for r in p.get("relationships", []):
                if r["type"] == "spouse_of" and r["person"] == primary_id:
                    spouse_id = pid
                    break
    return primary_id, spouse_id


def _parent_of_targets(doc: Dict) -> set:
    """Every person named as the target of ANY ``parent_of`` relationship in the
    document -- i.e. every dependent descendant, of any generation, not only the
    selected couple's direct children (issue #698). A grandchild (the child of a
    child) is in this set exactly like a direct child, which is what lets the
    N-child machinery (epic #841 + Step 6 of #643) hold an extra generation of
    dependents once the couple-only boundary is relaxed."""
    targets = set()
    for p in doc["people"]:
        for r in p.get("relationships", []):
            if r["type"] == "parent_of":
                targets.add(r["person"])
    return targets


def _needs_adult_compute(doc: Dict, person_id: str, person: Dict) -> bool:
    """True when a person carries a fact only the ADULT compute path can hold, so
    representing them through the dependent-CHILD seam (``_map_child``) would
    silently drop it (issue #698 / #643 Step 8).

    After Steps 2-7 the account stores (#700), the per-adult tax loop (#701) and
    the N-return estate (#705) all iterate members, and the N-child machinery
    (epic #841 + Step 6) gives every dependent child its own seeded/grown
    accounts and an individually-computed return. What is STILL two-slot is the
    ADULT compute itself: ``SimState.initial`` seeds exactly primary+spouse, the
    ``YearWorkingState`` carries two RRSP/TFSA scalars, and
    ``simulate_year_pure``'s signature is primary/spouse marginal rate -- the
    N-slot rule interface Step 5 explicitly deferred. ``config.adults()``
    therefore resolves exactly the selected couple, so a THIRD adult would be
    frozen (no growth/contribution) and untaxed -- the silent-drop DP#32 defect
    the boundary guard exists to prevent.

    The facts below are exactly the ``_map_member`` fields ``_map_child`` does
    NOT carry: a spouse pairing (=> a second couple, spousal RRSP / income
    splitting / survivor estate), decumulated retirement benefits
    (cpp/oas/employer_pension), a future-dated employment segment (the child seam
    keeps only today's scalar), and an independent retirement-age candidacy.
    Any one of them means the person needs the not-yet-built N-adult compute
    (#706 / Step 9), so the boundary refuses them LOUDLY rather than admit-and-
    drop."""
    if any(r["type"] == "spouse_of" for r in person.get("relationships", [])):
        return True
    benefits = person.get("benefits", {})
    if any(benefits.get(k) for k in ("cpp", "oas", "employer_pension")):
        return True
    # Issue #650: a pre-claim CPP/OAS entitlement is a decumulated retirement
    # benefit-to-be -- the same adult-only fact _map_child would silently drop,
    # so it must trip the adult-compute boundary exactly as an in-pay benefit.
    entitlements = person.get("entitlements", {})
    if any(entitlements.get(k) for k in ("cpp", "oas")):
        return True
    # Issue #389: contributory earnings history drives a CPP estimate that
    # `_map_child` would silently drop -- trip the adult-compute boundary.
    if person.get("earnings_history"):
        return True
    if _future_employment_segments(person, doc["as_of"]):
        return True
    for cand in doc["decisions"]["retirement_age"]:  # both keys schema-required
        if cand["person"] == person_id and cand["candidate_ages"]:
            return True
    return False


#: Issue #899 (part a): the retirement age assumed for an extra adult who
#: declares no retirement_age candidacy. Mirrors the engine's own default
#: (countries.canada.retirement_transition.DEFAULT_RETIREMENT_AGE); duplicated
#: here as a plain constant so the contract boundary needs no engine import
#: (DP#25). An extra adult with no candidacy therefore reaches this age -- and
#: is refused unless it lands beyond the horizon (the pure-accumulator gate).
_DEFAULT_RETIREMENT_AGE = 65


def _is_pure_accumulator(doc: Dict, person_id: str, person: Dict,
                         horizon_end_year: int) -> bool:
    """Issue #899 (part a): True when an extra ADULT (a person carrying an
    adult-only fact, ``_needs_adult_compute``) is a pure ACCUMULATOR across the
    ENTIRE horizon, so the newly-uncapped accumulation-only compute can hold
    them without inventing any decumulation model.

    This is the safety boundary of #899's split. The mechanical uncap of the
    two-slot compute to N adults is defined ONLY for adults who never
    decumulate; a retired / benefit-drawing / soon-to-retire non-primary adult
    needs a spending-target + mortality model that is deliberately OUT OF SCOPE
    here and tracked in **#72**. So an extra adult is admitted only when ALL of:

    - they draw NO CPP / OAS / employer pension (any declared benefit means they
      are decumulating, or about to -- refuse to #72);
    - they own NO decumulation account (rrif / lif / lira / dcpp / dbpp), which
      the accumulation-only store has no slot for;
    - they do NOT reach retirement age within the horizon -- their retirement
      age (the min declared candidate age, else ``_DEFAULT_RETIREMENT_AGE``)
      lands in a calendar year AFTER the last simulated year, so they are still
      contributing on the final year (never crossing into decumulation).

    A person whose birth year is unknown cannot have this proven, so they are
    refused rather than assumed (DP#32: absence fails loudly, it is not coerced
    into a convenient default)."""
    benefits = person.get("benefits", {})
    if any(benefits.get(k) for k in ("cpp", "oas", "employer_pension")):
        return False
    # Issue #650: a pre-claim entitlement means this adult WILL decumulate
    # (draw CPP/OAS) once they claim -- out of scope for the accumulation-only
    # compute (#72), same as an in-pay benefit above.
    entitlements = person.get("entitlements", {})
    if any(entitlements.get(k) for k in ("cpp", "oas")):
        return False
    for acc in doc.get("accounts", []):
        if acc.get("owner") == person_id and acc["kind"] in (
                "rrif", "lif", "lira", "dcpp", "dbpp"):
            return False
    if not person.get("birth_date"):
        return False
    birth_year = int(person["birth_date"][:4])
    retirement_age = _DEFAULT_RETIREMENT_AGE
    for cand in doc["decisions"]["retirement_age"]:  # both schema-required
        if cand["person"] == person_id and cand["candidate_ages"]:
            retirement_age = min(cand["candidate_ages"])
    # Reaches retirement in the year birth_year + retirement_age; admitted only
    # when that is strictly after the last simulated (horizon-end) year.
    return birth_year + retirement_age > horizon_end_year


def _horizon_end_year(doc: Dict, primary_id: str) -> Optional[int]:
    """Issue #899 (part a): the last simulated calendar year -- the year the
    primary reaches ``decisions.horizon.until_age``. Returns None when the
    horizon does not date against the primary (no birth year, or the horizon is
    declared against a different person), in which case an extra adult cannot be
    proven a pure accumulator and is refused."""
    horizon = doc["decisions"]["horizon"]  # schema-required
    if horizon["person"] != primary_id:
        return None
    primary = _people_by_id(doc).get(primary_id, {})
    if not primary.get("birth_date"):
        return None
    return int(primary["birth_date"][:4]) + horizon["until_age"]


def _rrsp_undeducted_position(person_id: str, declared: Any,
                              as_of: str) -> Dict[str, Any]:
    """The member keys for one person's unused RRSP contributions (#286/#522).

    ``declared`` is the contract's two shapes: a bare amount (the NOA figure,
    with NO date -- the schedule must then assume the earliest year it can and
    say so), or ``{"amount", "contributed_on"}``, which pins the date and
    therefore the earliest year a claim may land in.

    Keys emitted:
      * ``rrsp_undeducted_contributions`` -- the amount, always.
      * ``rrsp_undeducted_contributed_on`` -- the date, only when declared.
      * ``rrsp_undeducted_first_deduction_year`` -- the calendar year of the
        earliest legal claim (``rrsp_deduction.first_deduction_year``), only
        when the date is declared. Derived here, once: the engine needs it for
        the ledger gate and the schedule for the pool, and two derivations of
        one statutory rule would drift.
      * ``rrsp_undeducted_claims`` -- issue #531, only when the household
        declared ``deduction_schedule``: ``[{'year', 'amount'}...]`` in year
        order. The engine seeds one scheduled ledger slice per item, so each
        is claimed exactly in its year; the schedule report treats them as a
        fixed election rather than as money the solver may move.

    Refuses, loudly (DP#32):
      * a date after the document's ``as_of`` -- an undeducted contribution is
        money ALREADY in the account's balance, so a contribution not yet made
        is a different fact and belongs in ``registered_contributions[]``;
      * an unparseable date -- the schema's ``format: date`` is not enforced by
        the validator the boundary runs, so a value like ``"26/08/2026"``
        would otherwise be read as a year or as nothing at all;
      * a ``deduction_schedule`` whose slices do not sum to ``amount``, list a
        year twice, name a non-positive amount, or claim before the earliest
        legal year -- never topped up, trimmed or reordered into something the
        household did not declare (#531).
    """
    if isinstance(declared, dict):
        amount = declared["amount"]
        contributed_on = declared["contributed_on"]
        schedule = declared.get("deduction_schedule")
    else:
        amount = declared
        contributed_on = None
        schedule = None

    mapped: Dict[str, Any] = {"rrsp_undeducted_contributions": amount}
    if contributed_on is None:
        if schedule is not None:
            raise ContractAdaptationError(
                f"Person {person_id!r} declares room.rrsp.undeducted_contributions "
                f"with a deduction_schedule but no contributed_on. The date is "
                f"what decides the earliest year a claim may land in, so a "
                f"schedule without it would have to assume one (issue #531, "
                f"DP#32).")
        return mapped

    from countries.canada.rrsp_deduction import first_deduction_year
    try:
        made = _date.fromisoformat(contributed_on)
    except (TypeError, ValueError) as exc:
        raise ContractAdaptationError(
            f"Person {person_id!r} declares room.rrsp.undeducted_contributions "
            f"with contributed_on={contributed_on!r}, which is not a "
            f"YYYY-MM-DD date. The date decides the earliest tax year the "
            f"deduction can be claimed in, so it must be a real day rather "
            f"than a value the engine would have to interpret (issue #522)."
        ) from exc
    if made > _date.fromisoformat(as_of):
        raise ContractAdaptationError(
            f"Person {person_id!r} declares room.rrsp.undeducted_contributions "
            f"contributed on {contributed_on}, after the document's as_of "
            f"({as_of}). An undeducted contribution is money ALREADY in the "
            f"account's balance, so it cannot arrive after the balance sheet's "
            f"date; declare it in registered_contributions[] instead, which "
            f"books a contribution in its own (future) year (issue #522).")

    mapped["rrsp_undeducted_contributed_on"] = contributed_on
    mapped["rrsp_undeducted_first_deduction_year"] = (
        first_deduction_year(contributed_on))
    if schedule is not None:
        # Issue #531: the same validator the future contribution's schedule uses
        # (#495) -- one contract shape, one spelling (DP#9). The earliest year
        # is the one the contribution's DATE allows, not its own calendar year.
        mapped["rrsp_undeducted_claims"] = validate_claim_slices(
            f"Person {person_id!r}: room.rrsp.undeducted_contributions"
            f".deduction_schedule",
            schedule, amount,
            earliest_year=mapped["rrsp_undeducted_first_deduction_year"],
            earliest_label='the earliest legal claim year',
            require_positive=True, total_label='the position')
    return mapped


def _age_at(birth_date: Optional[str], as_of: str) -> Optional[int]:
    if not birth_date:
        return None
    b = _date.fromisoformat(birth_date)
    a = _date.fromisoformat(as_of)
    return a.year - b.year - ((a.month, a.day) < (b.month, b.day))


def _is_active_employment(inc: Dict, as_of: str) -> bool:
    """An employment income in effect on ``as_of``: the one activity test
    shared by the base scalar and its start dates, so the two cannot drift."""
    if inc["kind"] != "employment":
        return False
    if inc["from"] and inc["from"] > as_of:
        return False
    if inc["to"] and inc["to"] < as_of:
        return False
    return True


#: Issue #600: the income kinds no reader of ``people[].incomes[]`` maps, with
#: where the income can be declared instead. ``self_employment`` is not here:
#: it is ignored too, and #599 is its fix.
_UNMODELLED_INCOME_KINDS = {
    "rental": " Declare rent on the rented property's own rental block "
              "(properties[].rental).",
    "investment": "",
    "ei": " In a scenario, an income override in decisions.income[] can "
          "replace an employment income of the primary or spouse with EI for "
          "a period.",
    "other": "",
}


def refuse_unmodelled_incomes(doc: Dict) -> None:
    """Issue #600: refuse an income on a person that the projection would
    ignore. An income that ended before the ``as_of`` year pays nothing in any
    projected year, so it passes. ``decisions.income[]`` overrides reach the
    engine as dated segments and are not read here."""
    year_start = f"{doc['as_of'][:4]}-01-01"
    for person in doc["people"]:
        for inc in person.get("incomes", []):
            kind = inc["kind"]
            if kind not in _UNMODELLED_INCOME_KINDS:
                continue
            if inc["to"] and inc["to"] <= year_start:
                continue
            raise ContractAdaptationError(
                f"people[{person['id']!r}].incomes[{inc['id']!r}] declares "
                f"kind={kind!r}. The engine does not yet model this kind of "
                f"income on a person, so the household would be projected "
                f"without it.{_UNMODELLED_INCOME_KINDS[kind]} See "
                f"https://github.com/elecnix/lifedraft/issues/620."
            )


def _active_employment_income(person: Dict, as_of: str) -> float:
    return sum((inc["amount"] for inc in person.get("incomes", [])
                if _is_active_employment(inc, as_of)), 0.0)


def _active_employment_dates(person: Dict, as_of: str, field: str,
                             after: str) -> List[Dict]:
    """``[{"amount", field}]`` for each employment income in
    ``_active_employment_income`` whose ``field`` date is set and later than
    ``after`` (ISO dates compare as strings; ``""`` admits any set date). The
    one reader behind ``income_starts`` (#492) and ``income_stops`` (#517)."""
    return [{"amount": inc["amount"], field: inc[field]}
            for inc in person.get("incomes", [])
            if _is_active_employment(inc, as_of)
            and inc[field] and inc[field] > after]


def _employment_income_starts(person: Dict, as_of: str) -> List[Dict]:
    """Issue #492: the start dates of the employment incomes in
    ``_active_employment_income`` that began during the ``as_of`` calendar
    year, after January 1 -- ``[{"amount", "from"}]``.

    The base scalar is the annual rate in effect on ``as_of`` and carries no
    date, and the fold pays it on every day of the year no dated segment
    covers. Without these dates an income that started in March was paid from
    January 1 in year 0, while one starting the day after ``as_of`` was
    prorated by day count (#653). The fold reads each entry as "this part of
    the base salary is paid only on and after ``from``" (DP#1: keep the date,
    not a derived figure). The ``amount`` stays the declared annual rate: the
    fold prorates it once, by day count, so it is never prorated twice.

    An income that started on or before January 1 of the ``as_of`` year is
    paid for the whole year and yields no entry, so a document without such a
    start maps exactly as before.
    """
    return _active_employment_dates(person, as_of, "from", f"{as_of[:4]}-01-01")


def _employment_income_stops(person: Dict, as_of: str) -> List[Dict]:
    """Issue #517: the end dates of the employment incomes in
    ``_active_employment_income`` that declare one -- ``[{"amount", "to"}]``.

    The mirror of ``_employment_income_starts`` (#492). The base scalar is the
    annual rate in effect on ``as_of`` and carries no date, so without these
    entries an income's ``to`` reached no reader after the ``as_of`` year and
    the salary was paid until the retirement age, whatever end the contract
    declared. The fold reads each entry as "this part of the base salary is
    not paid on and after ``to``", in every year (DP#1: keep the date). An
    active income with no ``to`` yields no entry, so a document without an end
    date maps exactly as before.
    """
    return _active_employment_dates(person, as_of, "to", "")


def _ended_employment_incomes(person: Dict, as_of: str) -> List[Dict]:
    """Issue #514: the employment incomes that ended during the ``as_of``
    calendar year, before ``as_of`` -- ``[{"amount", "from", "to"}]``.

    ``_is_active_employment`` reads such an income as inactive, so it is not in
    the base scalar, and it did not start after ``as_of``, so it is not a
    future segment either. Yet year 0 is the whole ``as_of`` calendar year, and
    the job paid a salary on its days in it. Without this list the income
    vanished from year 0, silently (the "date window that skips" trap).

    Each entry keeps the declared annual rate and its ``[from, to)`` window
    (DP#1); the fold pays it by day count on the days the window shares with
    the year, in addition to the base. An income whose ``to`` is on or before
    January 1 of the ``as_of`` year has no day in it and yields no entry.
    """
    year_start = f"{as_of[:4]}-01-01"
    return [{"amount": inc["amount"], "from": inc["from"], "to": inc["to"]}
            for inc in person.get("incomes", [])
            if inc["kind"] == "employment"
            and inc["to"] and year_start < inc["to"] < as_of]


def _future_employment_segments(person: Dict, as_of: str) -> List[Dict]:
    """Issue #653: the employment incomes whose ``from`` starts strictly AFTER
    ``as_of`` -- returned as dated ``income_segments`` for the engine.

    ``_active_employment_income`` (rightly) skips these: a job that has not
    started pays nothing on the snapshot date, so it contributes nothing to the
    flat base scalar. But the projection begins at ``as_of`` and reaches that
    start date within its first year(s); flattening the schedule to one scalar
    read the earner's salary as $0 for the WHOLE horizon (top marginal rate
    halved, RRSP deductions worthless, the ranked strategy silently flipped).

    Modelling each as an ``income_segments`` entry -- the same mechanism #674
    added for job-loss shocks -- lets ``simulation.py``'s
    ``_income_components_for_year`` turn the income ON in the calendar year it
    actually begins (DP#1: derive the year's income from the stored ``[from,
    to)`` window every time, never a flat whole-horizon number). An income
    active at ``as_of`` stays in the base scalar and produces NO segment, so
    this is a strict no-op unless a future start date is declared.
    """
    segments = []
    for inc in person.get("incomes", []):
        if inc["kind"] != "employment":
            continue
        if not (inc["from"] and inc["from"] > as_of):
            continue
        segments.append({
            "kind": inc["kind"],
            "amount": inc["amount"],
            "from": inc["from"],
            "to": inc["to"],
        })
    return segments


def _owner_shares(owner) -> Dict[str, float]:
    """{person_id: fraction} for an account/property/liability owner_ref --
    a bare person id, or a {'joint': [{person, pct}, ...]} split (#601)."""
    if isinstance(owner, dict):
        return {j["person"]: j["pct"] for j in owner["joint"]}
    return {owner: 1.0}


# ── Account-kind coverage (issue #647): every one of the schema's twelve
# ``account_kind`` values must either reach the engine or refuse loudly --
# no silent drop may remain expressible (DP#32).
#
# Three buckets:
#  - _HOUSEHOLD_AGGREGATED_KINDS: kinds with their own dedicated,
#    multi-account-aware aggregation in contract_accounts.map_account_pots
#    (non_reg/resp/lira/lif/lsif) -- skipped here, not double-mapped.
#  - _ENGINE_UNREPRESENTABLE_KINDS: kinds the engine (SimState/
#    simulate_year_pure) has NO field for at all -- not a per-owner limit,
#    a genuine structural gap (#643). Always refused.
#  - rrsp/tfsa/spousal_rrsp/fhsa: mapped per-owner below, onto the
#    primary/spouse "member" dicts SimState.initial() already reads.
_HOUSEHOLD_AGGREGATED_KINDS = frozenset({"non_reg", "resp", "lira", "lif", "lsif"})
_ENGINE_UNREPRESENTABLE_KINDS = frozenset({"rrif", "dcpp", "dbpp"})


def _map_registered_balances(doc: Dict, primary_id: str, spouse_id: Optional[str],
                             child_ids: List[str],
                             extra_adult_ids: List[str] = ()) -> Dict[str, Dict[str, float]]:
    """The per-owner opening balance for every ``rrsp``/``tfsa``/``fhsa``/
    ``spousal_rrsp`` account in the document (issue #647): ``{person_id:
    {internal_field: amount}}``.

    Money conservation across the ingestion boundary (#574's invariant,
    reintroduced by #647 through this very mapper): every dollar declared
    under one of these four kinds either lands in the returned dict, or this
    function raises ``ContractAdaptationError``. There is no third outcome
    -- the previous version of this loop silently fell through for
    ``spousal_rrsp``/``fhsa`` (and every kind beyond rrsp/tfsa), which is
    exactly how a shipped example lost $72,000 with no error.

    Household-pooled kinds (non_reg/resp/lira/lif/lsif) are handled by their
    own dedicated aggregation in ``contract_accounts.map_account_pots``, not
    silently re-mapped by a second path here.
    """
    valid_owners = {primary_id, spouse_id, *child_ids, *extra_adult_ids} - {None}
    balances: Dict[str, Dict[str, float]] = {pid: {} for pid in valid_owners}

    for acc in doc.get("accounts", []):
        kind = acc["kind"]
        if kind in _HOUSEHOLD_AGGREGATED_KINDS:
            continue
        amount = acc["balance"]["amount"]
        owner = acc.get("owner")

        if kind in _ENGINE_UNREPRESENTABLE_KINDS:
            raise ContractAdaptationError(
                f"Account {acc['id']!r} has kind={kind!r}. The engine "
                f"(SimState / simulate_year_pure) has no field to represent "
                f"a {kind!r} account at all -- a structural gap (#643), not "
                f"a per-owner limit. Mapping it anywhere would silently "
                f"drop ${amount:,.2f}. Remove the account from the "
                f"document, or wait for #643's engine rewrite to land."
            )

        elif kind in ("rrsp", "tfsa"):
            # Issue #841 bite 1: a child is now a first-class savings subject.
            # A child-owned rrsp/tfsa opening balance lands on that child's
            # own per-member dict (via _map_child, which already carried the
            # `balances.get(person_id)` wiring for this day) exactly as an
            # adult's does -- no longer refused. An owner that resolves to NO
            # declared person is still refused loudly below (DP#32): the
            # child-saver promotion is not a licence to silently absorb a
            # balance owned by nobody the document declares.
            if (owner not in (primary_id, spouse_id) and owner not in child_ids
                    and owner not in extra_adult_ids):
                raise ContractAdaptationError(
                    f"Account {acc['id']!r} (kind={kind}) is owned by "
                    f"{owner!r}, which is not a declared person in this "
                    f"document (not the primary, the spouse, any child, or an "
                    f"admitted additional accumulating adult). "
                    f"Mapping it anywhere would silently drop ${amount:,.2f} "
                    f"(DP#32)."
                )
            field = f"{kind}_balance"
            balances[owner][field] = balances[owner].get(field, 0) + amount

        elif kind == "spousal_rrsp":
            if spouse_id is None or owner != spouse_id:
                raise ContractAdaptationError(
                    f"Account {acc['id']!r} (kind=spousal_rrsp) is owned by "
                    f"{owner!r}. The engine models exactly one spousal-RRSP "
                    f"pot, structurally tied to the SPOUSE's RRIF minimum "
                    f"(simulation_rules.py) -- a spousal RRSP owned by "
                    f"anyone else (the primary, a child) has no pot to map "
                    f"into (#643). Mapping it anyway would silently drop "
                    f"${amount:,.2f}."
                )
            balances[spouse_id]["spousal_rrsp_balance"] = (
                balances[spouse_id].get("spousal_rrsp_balance", 0) + amount)

        elif kind == "fhsa":
            if owner in child_ids:
                # Issue #841 bite 1: a child-owned FHSA is that child's OWN
                # first-home savings goal. It is routed to the child's own
                # per-member dict -- a distinct savings subject from the
                # single ADULT household FHSA pot below -- so the one-adult-
                # pot constraint (which exists to stop two ADULT owners being
                # merged) does not, and must not, apply across generations.
                balances[owner]["fhsa_balance"] = balances[owner].get("fhsa_balance", 0) + amount
            elif owner in (primary_id, spouse_id):
                # Issue #700/#643/#704 (Step 4): the engine now holds a per-adult
                # FHSA store (simulation_state.adult_fhsa), so a second adult's
                # FHSA is representable -- each adult's balance is attributed to
                # their OWN member dict and seeded into its own slot, which then
                # compounds independently. (Per-adult FHSA CONTRIBUTION/room
                # allocation and HBP-per-owner are the tracked Step 4 follow-up;
                # opening balances and growth are handled.)
                balances[owner]["fhsa_balance"] = balances[owner].get("fhsa_balance", 0) + amount
            else:
                raise ContractAdaptationError(
                    f"Account {acc['id']!r} (kind=fhsa) is owned by "
                    f"{owner!r}, which is not a declared person in this "
                    f"document (not the primary, the spouse, or any child). "
                    f"Mapping it anywhere would silently drop ${amount:,.2f} "
                    f"(DP#32)."
                )

        else:
            # Defensive, not reachable while the schema's account_kind enum
            # stays at exactly the twelve values every branch above (plus
            # _HOUSEHOLD_AGGREGATED_KINDS) accounts for -- see
            # tests/test_input_contract.py::test_overlay_tightens_account_
            # kind_to_a_closed_enum. If the enum ever grows, the new kind
            # must refuse here rather than silently fall through (DP#32).
            raise ContractAdaptationError(
                f"Account {acc['id']!r} has kind={kind!r}, which this "
                f"mapper does not yet classify as mapped, household-"
                f"aggregated, or engine-unrepresentable. Update "
                f"_map_registered_balances rather than let it fall through."
            )

    return balances


def _tuition_by_year(doc: Dict, p: Dict, role: str, person_id: str) -> Dict[int, float]:
    """Issue #764: expand each study_period's `tuition` into a per-calendar-year
    map of eligible tuition paid, for the SIMPLE case (a student claiming
    their OWN federal credit). Returns {} when no tuition is declared.

    `tuition` is the eligible tuition paid PER calendar year the study period
    is in session. A study period with `end_date` pays that tuition in every
    year in [start_year, end_year]; a period with `end_date: null` (ongoing/
    unknown end) pays it in the start_year only -- annualising it to infinity
    would be a fabrication, so a null end is treated as a single known year.

    DP#32 (the load-time loud-warning half of #764): the SIMPLE case models
    only a taxed member (primary/spouse) claiming their OWN federal credit.
    A thing a declared tuition can mean that this PR does NOT yet model is
    warned about loudly here, never silently dropped:
      - a CHILD declaring tuition: children are not taxed as individuals
        (#701), so a child's own credit has no tax to reduce -- the transfer
        to a supporting spouse/parent (federal $5,000 limit) is the real
        mechanism and is NOT yet modelled (follow-up filed). The child's
        tuition is recorded but NOT applied.
    The QUEBEC provincial tuition credit (TP-1 Schedule T, 8%) is NOW modelled
    (#783) -- `tuition_tax_credit` adds it for a Quebec resident, sourced
    from the year-versioned `qc_tuition_credit_rate` -- so the pre-#783 QC
    warning is removed. Carry-forward of unused amounts is not modelled
    (follow-up).
    """
    sp = p.get("study_periods")
    if not sp:
        return {}
    out: Dict[int, float] = {}
    declared_any = False
    child_tuition = role == "child"
    for s in sp:
        tuition = s.get("tuition")
        if tuition is None:
            continue
        declared_any = True
        start_year = int(s["start_date"][:4])
        end = s.get("end_date")
        # null end = single known year (see docstring); do not annualise to infinity.
        years = range(start_year, (int(end[:4]) + 1) if end else (start_year + 1))
        for yr in years:
            out[yr] = out.get(yr, 0.0) + float(tuition)
    # Issue #785: the child-tuition warning is REMOVED -- transfer to a
    # supporting spouse/parent (federal $5,000 limit) is now modelled. A
    # child's tuition is no longer just recorded; it is TRANSFERRED to the
    # designated supporter (reducing their tax), and the excess carries
    # forward (#784). Issue #783: the Quebec PROVINCIAL tuition credit (TP-1
    # Schedule T, 8%) is also now modelled.
    return out


def _map_member(doc: Dict, person_id: str, role: str,
                registered_balances: Dict[str, Dict[str, float]]) -> Dict:
    people = _people_by_id(doc)
    p = people[person_id]
    as_of = doc["as_of"]
    member: Dict[str, Any] = {
        "role": role,
        # Issue #785: the person_id, so the prologue can resolve a child's
        # `transfer_to` (a person_id) to the right member.
        "id": person_id,
        "gross_income": _active_employment_income(p, as_of),
    }
    # Issue #653: an employment income that starts AFTER as_of is not in the
    # base scalar above (it pays $0 on the snapshot date), but the projection
    # reaches its start date -- carry it as a dated income_segment so the
    # engine turns it on in the right calendar year instead of reading the
    # salary as $0 forever. Absent (no future income) => key omitted => no-op.
    future_segments = _future_employment_segments(p, as_of)
    # Issue #516: a declared disability of this person joins the same dated
    # schedule (waiting period, benefit, partial return); an overlap with a
    # future job is refused. No event => [] => the key stays as it was.
    disability = disability_segments(doc, person_id)
    segments = merge_segments(person_id, future_segments, disability)
    if segments:
        member["income_segments"] = segments
    # Issue #492: an employment income in the base scalar that started during
    # the as_of year, after January 1, is paid in year 0 only from its start
    # date. Absent (every active income started before the year) => key
    # omitted => no-op.
    income_starts = _employment_income_starts(p, as_of)
    if income_starts:
        member["income_starts"] = income_starts
    # Issue #514: an employment income that ended earlier in the as_of year is
    # paid for its days in year 0, outside the base scalar. Absent (no such
    # income) => key omitted => no-op.
    income_ended = _ended_employment_incomes(p, as_of)
    if income_ended:
        member["income_ended"] = income_ended
    # Issue #517: an employment income in the base scalar that declares an
    # end date stops being paid on it, in whatever year it falls. Absent (no
    # active income declares a `to`) => key omitted => no-op.
    income_stops = _employment_income_stops(p, as_of)
    if income_stops:
        member["income_stops"] = income_stops
    moving_expenses = _moving_expenses(p, person_id, as_of)
    if moving_expenses:
        member["moving_expenses"] = moving_expenses
    if p.get("birth_date"):
        member["birth_year"] = int(p["birth_date"][:4])
    # Note (issue #100): a person admitted as a SIMULATED ADULT member must have
    # a dateable birth date, or the retirement gate silently maps them as
    # 'never retires' (zero CPP/OAS/pension). That loud refusal lives at the
    # CONTRACT BOUNDARY in ``map_members`` below (where a person is actually
    # admitted as an engine member), NOT here -- _map_member is a pure mapper
    # also exercised directly by unit tests that legitimately omit birth_date
    # (e.g. a tuition-by-year mapping test). The schema sanctions birth_date:
    # null only for a deceased ancestor, who is never admitted as a member.

    room = p["room"]  # schema-required on every person -- never absent post-validation
    for kind in ("rrsp", "tfsa", "fhsa"):
        grant = room.get(kind)
        if grant is not None:
            member[f"{kind}_room_accumulated"] = grant["contribution_room"]
    # Issue #286: RRSP contributions already made but not yet deducted (the
    # NOA's "unused RRSP contributions"). Mapped only when DECLARED -- absence
    # stays absence (no key; the model_fidelity caveat names it), and a
    # declared 0 is kept as the checked fact it is (DP#32). SimState.initial
    # seeds the deduction ledger from it.
    #
    # Issue #522: the declaration may also carry WHEN the money arrived. The
    # date -- not the account and not the grant's own as_of -- decides the
    # earliest tax year the deduction can be claimed in, so the adapter derives
    # that year here (one jurisdiction rule, one place) and the engine and the
    # schedule both read the derived value rather than re-deriving it.
    rrsp_grant = room.get("rrsp")
    if rrsp_grant is not None and "undeducted_contributions" in rrsp_grant:
        member.update(_rrsp_undeducted_position(
            person_id, rrsp_grant["undeducted_contributions"], as_of))

    # #647: every rrsp/tfsa/spousal_rrsp/fhsa account this person owns --
    # computed once, for everyone, by _map_registered_balances (which
    # refuses loudly for anything it cannot represent rather than silently
    # dropping it).
    member.update(registered_balances.get(person_id, {}))

    # 'benefits' itself is genuinely OPTIONAL on a person (schema: not in
    # person's required list) -- a person who hasn't started drawing any
    # benefit omits the whole object. .get(key, default) is the correct
    # DP#32 idiom here (default for an ABSENT key), not `or` (which would
    # also fire on a present-but-empty {} -- here that's the same thing, but
    # written the honest way on principle).
    benefits = p.get("benefits", {})
    cpp = benefits.get("cpp")
    if cpp:
        # What is received already depends on the start age. An estimate at 65 doesn't yet,
        # so the two never share a key.
        member["cpp_paid_since"] = cpp["start_date"]
        member["cpp_monthly_paid"] = cpp["monthly_amount"]
    oas = benefits.get("oas")
    if oas:
        member["oas_start_age"] = _age_at(p.get("birth_date"), oas["start_date"])
        member["oas_defer_months"] = oas["defer_months"]
    pension = benefits.get("employer_pension")
    if pension:
        member["pension_income_annual"] = pension["annual_amount"]

    # Issue #650: a FUTURE, pre-claim CPP/OAS entitlement -- the number off a
    # Service Canada statement for a person who has NOT started drawing yet.
    # Distinct from the in-pay `benefits` block above (a committed start_date):
    # an entitlement carries the estimate + a MODELED claim age, and lands on
    # the read keys (cpp_monthly_estimated / cpp_start_age /
    # oas_start_age / oas_defer_months) member_retirement_income
    # consumes, so the engine begins the benefit at the modeled claim age.
    # `entitlements` is optional; an absent object sets no keys => pure no-op.
    entitlements = p.get("entitlements", {})
    ent_cpp = entitlements.get("cpp")
    if ent_cpp:
        if cpp:
            raise ContractValidationError(
                f"person {person_id!r} declares BOTH an in-pay benefits.cpp "
                f"(already claimed) AND a pre-claim entitlements.cpp (not yet "
                f"claimed) -- a person is one or the other, never both. Keep "
                f"the in-pay benefit if CPP is flowing, else the entitlement."
            )
        member["cpp_monthly_estimated"] = ent_cpp["estimated_monthly_at_65"]
        member["cpp_start_age"] = ent_cpp["claim_age"]
    ent_oas = entitlements.get("oas")
    if ent_oas:
        if oas:
            raise ContractValidationError(
                f"person {person_id!r} declares BOTH an in-pay benefits.oas "
                f"(already claimed) AND a pre-claim entitlements.oas (not yet "
                f"claimed) -- a person is one or the other, never both. Keep "
                f"the in-pay benefit if OAS is flowing, else the entitlement."
            )
        claim_age = ent_oas["claim_age"]
        member["oas_start_age"] = claim_age
        # DP#32: state the claim age ONCE. The deferral bonus is DERIVED from
        # it (65 = no deferral), never carried as a second, driftable field.
        member["oas_defer_months"] = (claim_age - 65) * 12

    # Issue #389 / #390: CPP/QPP estimate on the contract → optimize path.
    # Statement (benefits.cpp / entitlements.cpp) always wins — never blend.
    # When no Statement: build a contributory series from earnings_history
    # and/or employment incomes, extend future years with salary_growth
    # through age 65 (do not zero-pad after last history), then estimate.
    # DP#1/DP#32: birth_year comes from birth_date above (or is absent);
    # never invent a hardcoded birth year.
    # Always carry declared earnings_history for provenance / later tools,
    # even when a Statement wins (issue #389 StatementPrecedence).
    earnings_history = p.get("earnings_history")
    if earnings_history:
        member["earnings_history"] = earnings_history

    if "cpp_monthly_paid" in member or "cpp_monthly_estimated" in member:
        # In-pay benefits.cpp or entitlements.cpp already set the amount.
        member["cpp_benefit_source"] = "statement"
    else:
        has_pensionable_income = any(
            inc.get("kind") in ("employment", "self_employment")
            for inc in p.get("incomes", [])
        )
        if earnings_history or has_pensionable_income:
            birth_year = member.get("birth_year")
            if not birth_year:
                raise ContractAdaptationError(
                    f"person {person_id!r} needs a CPP/QPP estimate from "
                    f"{'earnings_history' if earnings_history else 'incomes'} "
                    f"but has no birth_date/birth_year (DP#1/DP#32). The "
                    f"estimator needs a real birth year to date the member; "
                    f"refusing rather than inventing a fabricated birth year."
                )
            from countries.canada.cpp_estimator import (
                build_earnings_for_estimate,
                compute_benefit_estimate,
            )
            # assumptions.salary_growth is schema-required (DP#32: no .get-or).
            salary_growth = float(doc["assumptions"]["salary_growth"])
            as_of_year = int(as_of[:4])
            # Contributory period ends at age 65, or earlier if the modeled
            # retirement candidacy is before 65 (issue #390).
            end_age = 65
            for cand in doc["decisions"]["retirement_age"]:
                if cand["person"] == person_id and cand.get("candidate_ages"):
                    end_age = min(65, min(cand["candidate_ages"]))
                    break
            entries = build_earnings_for_estimate(
                earnings_history=earnings_history,
                incomes=p.get("incomes"),
                salary_growth=salary_growth,
                as_of_year=as_of_year,
                birth_year=birth_year,
                end_age=end_age,
                as_of_date=as_of,
            )
            if entries:
                # residency.province is schema-required (DP#32). Refuse with
                # ContractAdaptationError rather than KeyError when a direct
                # unit-test call omits it (same pattern as birth_year).
                residency = p.get("residency")
                if not isinstance(residency, dict) or "province" not in residency:
                    raise ContractAdaptationError(
                        f"person {person_id!r} needs a CPP/QPP estimate but "
                        f"has no residency.province (DP#32). Quebec residency "
                        f"selects QPP max-benefit tables; refusing rather than "
                        f"guessing a plan."
                    )
                plan = "qpp" if residency["province"] == "quebec" else "cpp"
                # Always request the age-65 estimate (issue #388). Claim-age
                # adjustment happens once in cpp_from_estimate from
                # cpp_start_age; do not bake it into the stored monthly.
                estimate = compute_benefit_estimate(
                    entries, start_age=65, plan=plan,
                )
                cpp_monthly = (
                    estimate.age_65_monthly + estimate.cpp2_age_65_monthly
                )
                source = (
                    "estimated_from_earnings_history"
                    if earnings_history
                    else "estimated_from_incomes"
                )
                # Provenance even when the estimate is 0 — distinguishes
                # 'estimated zero' from 'never estimated' (Cite #390).
                member["cpp_benefit_source"] = source
                if cpp_monthly > 0:
                    member["cpp_monthly_estimated"] = cpp_monthly
                    member.setdefault("cpp_start_age", 65)
                # When the estimate was derived purely from incomes
                # (no declared history leaf), surface the projected
                # series under a DISTINCT key so it cannot be mistaken
                # for a user-supplied earnings_history (Cite #390).
                if not earnings_history:
                    member["cpp_estimated_earnings"] = [
                        {"year": e.year,
                         "employment_income": e.employment_income}
                        for e in entries
                    ]

    # Issue #389/#390: loud warning when a NEAR-RETIREMENT adult would still
    # project cpp_income=0 — no Statement, no usable history, and no
    # pensionable incomes to estimate from. Younger earners without any
    # CPP source stay silent (intentional omit, DP#32).
    if "cpp_monthly_paid" not in member and "cpp_monthly_estimated" not in member:
        age = _age_at(p.get("birth_date"), as_of)
        if age is not None and age >= 50:
            logger.warning(
                "person %r (age %s) is near retirement but has no "
                "benefits.cpp / entitlements.cpp, no usable "
                "earnings_history, and no employment/self_employment "
                "incomes to estimate from, so cpp_monthly_estimated is "
                "unset (cpp_income=0 for the horizon). Provide a Service "
                "Canada / Retraite Québec Statement as entitlements.cpp, "
                "people[].earnings_history, or active employment incomes "
                "(issues #389/#390).",
                person_id, age,
            )

    for cand in doc["decisions"]["retirement_age"]:  # both schema-required
        if cand["person"] == person_id and cand["candidate_ages"]:
            member["retirement_age"] = cand["candidate_ages"][0]
    # Issue #516: the fold stops a retired member's income, benefits included,
    # so a disability that reaches retirement would lose them silently. Check
    # against the EARLIEST age declared for the person, as the horizon gate and
    # the CPP estimate do: any declared candidate may be the one a run uses.
    declared_ages = [age for cand in doc["decisions"]["retirement_age"]
                     if cand["person"] == person_id
                     for age in cand["candidate_ages"]]
    refuse_past_retirement(
        person_id, disability, int(p["birth_date"][:4]) if disability else None,
        min(declared_ages) if declared_ages else _DEFAULT_RETIREMENT_AGE)

    # Issue #764 (simple case): carry this taxed member's eligible tuition
    # per year so simulation can apply their OWN federal tuition credit.
    # See _tuition_by_year for the DP#32 load-time warnings on what is NOT yet
    # modelled (QC provincial, carry-forward, transfer). Children are handled
    # in _map_child (recorded + warned, not applied -- they have no own tax).
    tuition_by_year = _tuition_by_year(doc, p, role, person_id)
    if tuition_by_year:
        member["tuition_by_year"] = tuition_by_year
        # Issue #785: extract the declared transfer target (the supporting
        # spouse/parent the student transfers unused credit to, ITA s.118.8
        # $5,000 limit). A taxed member transfers only AFTER applying to own
        # tax; a child transfers the full credit (no own tax, #701).
        transfer_to = _tuition_transfer_to(p)
        member.update({"tuition_transfer_to": transfer_to} if transfer_to else {})

    # Issue #525: carry this taxed member's declared credits per year so the
    # registered `credits` rule can price them against the engine's own rules.
    # Only a member the projection actually taxes (primary/spouse) is wired:
    # a credits block on a child or an additional adult is refused in
    # map_members/_map_child rather than silently changing nothing.
    credits_by_year = _credits_by_year(p, person_id)
    if credits_by_year:
        member["credits_by_year"] = credits_by_year

    return member


def _moving_expenses(p: Dict, person_id: str, as_of: str) -> List[Dict]:
    """Issue #376: a person's declared moves, or ``[]`` when none.

    A move dated before the ``as_of`` year is refused (DP#32): the projection
    starts in that year, so it would never be deducted, and what is left of it
    after the returns already filed is not something this field can say.
    """
    moves = p.get("moving_expenses")
    if not moves:
        return []
    first_year = int(as_of[:4])
    for move in moves:
        if move["year"] < first_year:
            raise ContractAdaptationError(
                f"person {person_id!r} declares moving_expenses for "
                f"{move['year']}, before the projection's first year "
                f"({first_year}). It would never be deducted, so it is refused "
                f"rather than dropped (issue #376, DP#32)."
            )
    return [{"year": m["year"], "amount": m["amount"]} for m in moves]


# Issue #525: the credits a real return carries. `medical_expenses` and
# `donations` are declared GROSS (the engine applies its own threshold and rate
# structure through `tax_calc.medical_expense_credit` /
# `charitable_donation_credit` and Quebec's two counterparts -- no barème is
# written here). `solidarity` is declared as the CREDIT amount itself: it is a
# refundable credit Revenu Québec computes, so a return carries no gross behind
# it. `union_dues` / `professional_dues` are refused when non-null: they are an
# employment DEDUCTION (ITA s.8(1)(i)) and the per-adult tax path has no
# employee-deduction input, so a declared amount would move no tax at all --
# the silent-no-op shape issue #525 exists to end.
_CREDIT_AMOUNT_KEYS = ("medical_expenses", "donations", "solidarity")
_CREDIT_REFUSED_KEYS = ("union_dues", "professional_dues")
_CREDIT_KNOWN_KEYS = frozenset({"year"}) | frozenset(_CREDIT_AMOUNT_KEYS) \
    | frozenset(_CREDIT_REFUSED_KEYS)


def _credits_by_year(p: Dict, person_id: str) -> Dict[int, Dict[str, float]]:
    """Issue #525: collapse a person's `credits[]` entries into
    ``{calendar_year: {credit_key: amount}}`` -- the shape the registered
    `credits` rule reads (one spelling, exactly like `_tuition_by_year`).

    Returns ``{}`` when the person declares no credits at all (the golden
    path and every pre-#525 document), so the rule is a strict no-op there.

    Refuses loudly (DP#32) rather than silently dropping anything:
      - a duplicate entry for the same calendar year -- the year's credit is
        ONE number, and summing two entries would invent a fact;
      - a non-null `union_dues` / `professional_dues` -- an employment
        deduction with no rule the engine can apply here;
      - any key the schema did not declare (defensive: a direct unit-test
        caller that bypasses ``validate_contract`` must still refuse, not
        fall through).
    """
    entries = p.get("credits")
    if not entries:
        return {}
    out: Dict[int, Dict[str, float]] = {}
    for entry in entries:
        unknown = set(entry) - _CREDIT_KNOWN_KEYS
        if unknown:
            raise ContractAdaptationError(
                f"person {person_id!r} declares credits key(s) {sorted(unknown)}, "
                f"which this mapper does not know. The engine can only price "
                f"medical_expenses, donations and solidarity; anything else "
                f"would be silently dropped (issue #525, DP#32)."
            )
        year = int(entry["year"])
        if year in out:
            raise ContractAdaptationError(
                f"person {person_id!r} declares two credits entries for {year}. "
                f"A year's credits are ONE number of each kind; summing two "
                f"entries would invent a fact, and picking one would silently "
                f"drop the other (issue #525, DP#32). Declare one entry per year."
            )
        for key in _CREDIT_REFUSED_KEYS:
            amount = entry.get(key)
            if amount is None:
                continue
            raise ContractAdaptationError(
                f"person {person_id!r} declares credits.{key} = {amount:,.2f} for "
                f"{year}, and the engine has no rule for it (issue #525, DP#32). "
                f"Union and professional dues are an EMPLOYMENT DEDUCTION (ITA "
                f"s.8(1)(i), line 22900), not a credit, and the per-adult tax "
                f"path has no employee-deduction input -- applying the amount "
                f"would move no tax, which is exactly the 'declared but "
                f"invisible' defect this field exists to end. Declare null "
                f"instead; a self-employed professional's dues are already "
                f"deductible through incomes[kind=self_employment].expenses_annual "
                f"(issue #980)."
            )
        bucket: Dict[str, float] = {}
        for key in _CREDIT_AMOUNT_KEYS:
            amount = entry.get(key)
            if amount is None:
                continue
            bucket[key] = float(amount)
        if bucket:  # an entry whose amounts are all null declares nothing
            out[year] = bucket
    return out


def _tuition_transfer_to(p: Dict) -> Optional[str]:
    """Issue #785: extract the ``transfer_to`` person_id from the first
    study_period that declares tuition (the student transfers unused credit
    to this person, ITA s.118.8, $5,000 federal limit). None when no transfer
    is declared."""
    return next(
        (s["transfer_to"] for s in p.get("study_periods", [])
         if s.get("tuition") is not None and s.get("transfer_to")),
        None,
    )


def _map_child(doc: Dict, person_id: str,
              registered_balances: Dict[str, Dict[str, float]]) -> Dict:
    p = _people_by_id(doc)[person_id]
    child: Dict[str, Any] = {
        "role": "child",
        "name": p.get("label", person_id),
        # Issue #813: the person_id, so the simulation prologue can resolve a
        # private loan's lender/borrower (person_ids) to the right child.
        "id": person_id,
        "gross_income": _active_employment_income(p, doc["as_of"]),
    }
    if p.get("birth_date"):
        child["birth_year"] = int(p["birth_date"][:4])
    room = p["room"]
    for kind in ("rrsp", "tfsa", "fhsa"):
        grant = room.get(kind)
        if grant is not None:
            child[f"{kind}_room_accumulated"] = grant["contribution_room"]
    # Issue #286: the engine keeps an RRSP deduction ledger only for the
    # primary and the spouse -- a child's undeducted contributions would be
    # silently dropped, so they are refused instead (DP#32).
    child_rrsp = room.get("rrsp")
    if child_rrsp is not None and "undeducted_contributions" in child_rrsp:
        raise ContractAdaptationError(
            f"Person {person_id!r} is modelled as a dependent child, but their "
            f"room.rrsp declares undeducted_contributions. The engine keeps an "
            f"RRSP deduction ledger only for the primary and the spouse, so "
            f"this fact would be silently dropped (issue #286, DP#32). Remove "
            f"it, or model the person as an adult."
        )
    # #647 / #841 bite 1: the child's own rrsp/tfsa/fhsa opening balances.
    # _map_registered_balances now attributes a child-owned rrsp/tfsa/fhsa
    # account to that child here (children are first-class savings subjects,
    # #841) -- {} only when the child owns no such account (the golden
    # household). A spousal_rrsp owned by a child is still refused loudly
    # there, and an account owned by no declared person is refused too (DP#32).
    child.update(registered_balances.get(person_id, {}))
    sp = p.get("study_periods")
    if sp:
        child["study_periods"] = [
            {"institution": s["institution"], "program": s["program"],
             "start_year": int(s["start_date"][:4]),
             "end_year": int(s["end_date"][:4]) if s["end_date"] else None}
            for s in sp
        ]
    # Issue #785: a child declaring tuition is now TRANSFERRED to a
    # supporting parent/spouse (up to the federal $5,000 limit), not just
    # recorded-and-warned. The child's own credit is computed and transferred
    # in the simulation prologue; the excess carries forward (#784).
    child_tuition = _tuition_by_year(doc, p, "child", person_id)
    if child_tuition:
        child["tuition_by_year"] = child_tuition
        transfer_to = _tuition_transfer_to(p)
        child.update({"tuition_transfer_to": transfer_to} if transfer_to else {})
    # Issue #525: a child is not taxed as an individual (#701), so a credits
    # block on one has no tax to reduce -- it would be a declaration that
    # changes nothing. The real mechanism is the SUPPORTING parent claiming
    # the expense on their own return, so the block belongs there. Refuse
    # loudly rather than drop it (DP#32).
    if p.get("credits"):
        raise ContractAdaptationError(
            f"Person {person_id!r} is modelled as a dependent child and declares "
            f"a credits block. A child is not taxed as an individual, so these "
            f"credits would reduce no tax (issue #525, DP#32). Declare the "
            f"family's eligible medical expenses / donations on the SUPPORTING "
            f"parent's own credits block -- that is where a real return claims "
            f"them."
        )
    if p.get("moving_expenses"):
        raise ContractAdaptationError(
            f"Person {person_id!r} is modelled as a dependent child and declares "
            f"moving_expenses. A child is not taxed as an individual, so the "
            f"deduction would reduce no tax (issue #376, DP#32)."
        )
    return child


def admit_people(doc: Dict, people: Dict[str, Dict], couple: set,
                horizon_end: Optional[int]) -> tuple:
    """Partition the document's people into the ones the engine can hold.

    Returns ``(child_ids, extra_adult_ids)`` -- the dependent descendants
    admitted through the N-child seam, and the additional ACCUMULATING adults
    admitted through the N-adult compute. Anybody left over is REFUSED LOUDLY
    (``ContractAdaptationError``), never silently truncated.

    ``couple`` is the selected primary+spouse pair; ``horizon_end`` is
    ``_horizon_end_year``'s answer (None when the horizon does not date
    against the primary, in which case an extra adult cannot be proven a pure
    accumulator and every one of them is refused)."""
    # Issue #698 (Step 8 of #643): admit additional GENERATIONS beyond the one
    # couple + their direct children -- but ONLY the people the post-Steps-1-7
    # engine can hold without silently dropping them. Every extra person the
    # dependent-CHILD seam represents faithfully (own accounts seeded+grown,
    # income taxed individually -- epic #841 + Step 6) is admitted as a child,
    # of any generation (a grandchild reaches _map_child exactly like a direct
    # child). An extra person carrying an ADULT-only fact the child seam drops
    # -- a spouse pairing (a SECOND couple), retirement benefits, a future
    # salary, an independent retirement age -- is still REFUSED LOUDLY, because
    # holding them needs the N-adult compute Step 5 deferred (the two-slot
    # WorkingState / simulate_year_pure signature; SimState.initial seeds only
    # primary+spouse) -- tracked by #706 / Step 9. This keeps the couple-only
    # golden mapping byte-identical while ending the blanket refusal of every
    # extra generation. See _needs_adult_compute for the precise field list.
    descendants = _parent_of_targets(doc)
    admissible_children = sorted(
        pid for pid in people
        if pid not in couple
        and pid in descendants
        and not _needs_adult_compute(doc, pid, people[pid])
    )
    # Issue #899 (part a): admit an ADDITIONAL adult (a person carrying an
    # adult-only fact the child seam would drop) into the newly-uncapped
    # N-adult compute -- but ONLY when they are a pure ACCUMULATOR across the
    # whole horizon (_is_pure_accumulator). The compute uncap is defined only
    # for adults who never decumulate; a retired / benefit-drawing / soon-to-
    # retire extra adult needs the spending-target + mortality model tracked in
    # #72, so they stay refused (below) rather than admitted-and-mishandled
    # (DP#32). Requires a horizon that dates against the primary; without one an
    # accumulator cannot be proven and every extra adult is refused.
    admissible_adults = sorted(
        pid for pid in set(people) - couple - set(admissible_children)
        if horizon_end is not None
        and _is_pure_accumulator(doc, pid, people[pid], horizon_end)
    )
    refused = sorted(
        set(people) - couple - set(admissible_children) - set(admissible_adults))
    if refused:
        needs_adult = [pid for pid in refused
                       if _needs_adult_compute(doc, pid, people[pid])]
        not_dependents = [pid for pid in refused if pid not in needs_adult]
        raise ContractAdaptationError(
            f"This document describes people the engine cannot yet place "
            f"without silently dropping them (issue #698 / #643 Step 8; "
            f"#899 admits additional ACCUMULATING adults). "
            + (f"Additional ADULTS {needs_adult} are retired, drawing a "
               f"CPP/OAS/pension benefit, hold a decumulation account, or reach "
               f"retirement age within the horizon -- so they DECUMULATE, which "
               f"the N-adult compute uncap (#899, accumulators only) deliberately "
               f"does NOT model. A non-primary adult's spending target and a "
               f"mid-horizon mortality/estate lifecycle are the genuine modeling "
               f"gaps tracked by **#72**; until it lands, admitting them would "
               f"either freeze their accounts or invent a drawdown target (DP#32). "
               if needs_adult else "")
            + (f"People {not_dependents} are neither the selected couple nor a "
               f"dependent descendant (no parent_of relationship names them), so "
               f"the child seam has no place for them either. " if not_dependents else "")
            + f"Refusing rather than silently truncating a generation."
        )
    child_ids = admissible_children
    extra_adult_ids = admissible_adults
    return child_ids, extra_adult_ids


def map_members(doc: Dict, primary_id: str, spouse_id: Optional[str],
                extra_adult_ids: List[str],
                registered_balances: Dict[str, Dict[str, float]]) -> List[Dict]:
    """The household's ADULT members, in the order the engine's N-adult seams
    iterate them: the primary, the spouse (when there is one), then each
    admitted additional accumulating adult in declared order.

    Every one of them must have a dateable birth date (issue #100, DP#28/#32):
    without a DOB the retirement gate would silently map the member as 'never
    retires' -- zero CPP/OAS/pension, indistinguishable from a correctly
    ineligible member. Refused loudly here rather than fabricated."""
    # Issue #100 (DP#28/DP#32): a person ADMITTED as a simulated ADULT member
    # (primary / spouse / accumulating extra adult) must have a dateable birth
    # date. Without a DOB the engine cannot date retirement eligibility, CPP/
    # OAS claim ages, or the RRIF/age-71 lifecycle -- and the retirement gate
    # would silently map such a member as 'never retires' (zero CPP/OAS/
    # pension), indistinguishable from a correctly-ineligible member (the
    # silent-zero false green this codebase exists to eliminate). The schema
    # sanctions birth_date: null ONLY for a deceased ancestor, who is never
    # admitted as a member (the accumulator/extra-adult boundary refuses
    # anyone it cannot date). Refuse loudly HERE, at the contract boundary,
    # rather than let the gate fabricate a never-retiring member.
    for _admitted_id in [primary_id] + ([spouse_id] if spouse_id else []) + extra_adult_ids:
        _admitted = _people_by_id(doc).get(_admitted_id, {})
        if not _admitted.get("birth_date"):
            raise ContractAdaptationError(
                f"Person {_admitted_id!r} is admitted as a simulated ADULT "
                f"member but has no birth_date (DP#28/#100). The engine must "
                f"date retirement eligibility, CPP/OAS claim ages, and the "
                f"RRIF/age-71 lifecycle from a birth date; a null birth_date is "
                f"sanctioned by the schema only for a DECEASED ANCESTOR, who is "
                f"never admitted as a member. Without a DOB, mapping this member "
                f"as 'never retires' (zero CPP/OAS/pension) would be a "
                f"silent-zero gate -- refusing rather than inventing one."
            )

    members = [_map_member(doc, primary_id, "primary", registered_balances)]
    if spouse_id:
        members.append(_map_member(doc, spouse_id, "spouse", registered_balances))
    # Issue #899 (part a): each admitted accumulating adult becomes a full ADULT
    # member, keyed by its stable person_id as its role so the N-adult seams
    # (config.adults(), the per-adult tax loop, the per-adult account stores)
    # iterate it in declared order after the primary couple.
    for xid in extra_adult_ids:
        extra = _map_member(doc, xid, xid, registered_balances)
        # Issue #286: the RRSP deduction ledger has a primary slot and a
        # spouse slot only; an additional adult's undeducted contributions
        # would be silently dropped, so they are refused (DP#32).
        if "rrsp_undeducted_contributions" in extra:
            raise ContractAdaptationError(
                f"Person {xid!r} is modelled as an additional accumulating "
                f"adult, but their room.rrsp declares undeducted_contributions. "
                f"The engine keeps an RRSP deduction ledger only for the "
                f"primary and the spouse, so this fact would be silently "
                f"dropped (issue #286, DP#32)."
            )
        # Issue #525: the `credits` rule reaches the primary and the spouse
        # only (the two per-adult tax slots the prologue passes to it). An
        # additional adult IS taxed, but outside that rule's reach -- a
        # declared credit there would change no tax, the exact silent no-op
        # the issue forbids. Refuse rather than drop (DP#32).
        if extra.get("credits_by_year"):
            raise ContractAdaptationError(
                f"Person {xid!r} is modelled as an additional accumulating "
                f"adult and declares a credits block. The registered `credits` "
                f"rule applies declared credits to the primary's and the "
                f"spouse's tax only; an additional adult's tax is computed "
                f"outside its reach, so these credits would change no tax "
                f"(issue #525, DP#32). Refusing rather than dropping them."
            )
        if extra.get("moving_expenses"):
            raise ContractAdaptationError(
                f"Person {xid!r} is modelled as an additional accumulating "
                f"adult and declares moving_expenses. The deduction and its "
                f"carry-forward are kept for the primary and the spouse only, "
                f"so it would be silently dropped (issue #376, DP#32)."
            )
        members.append(extra)
    return members
