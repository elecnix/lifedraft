"""``registered_contributions[]`` -> dated, funding-explicit destination arms.

One dated lump sum may target a registered plan, a TFSA, an RESP beneficiary,
a non-registered account, or an eligible liability's principal (#488/#549).
The adapter resolves each entry to the engine's slot and refuses (DP#32)
anything it cannot book faithfully rather than dropping it:

* ``fhsa`` is refused because the engine models no FHSA deduction at all, so
  the contribution would land and its deduction would silently vanish;
* an RESP arm must name a beneficiary in that account's declared beneficiary
  list, and that child must not be in the 16/17 eligibility window whose
  pre-15 history this contract does not carry;
* a non-registered or RESP arm must not carry an RRSP deduction election; an
  RRSP arm must carry one;
* a liability arm must be funded from ``savings`` and must not carry any
  account-only election or beneficiary field. It is mapped by
  ``contract_liabilities.map_loan_prepayments`` as the existing loan-prepayment
  mechanism, never duplicated here;
* a contributor must be able to fund that destination, a date must be on or
  after ``as_of`` and inside the horizon, and a duplicate id is refused.

Internal account-entry shape::

    {'id', 'year', 'plan' ('rrsp'|'tfsa'|'resp'|'non_reg'),
     'role' ('primary'|'spousal'|'spouse'|'household'), 'amount', 'source',
     'deduct_from_year' (None except a deductible RRSP),
     'beneficiary' (RESP only),
     'claims' (scheduled RRSP deduction only, issue #495)}
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from contract_claim_schedule import validate_claim_slices
from contract_errors import ContractAdaptationError

#: The account kinds a one-off contribution may target, and its plan.
BOOKABLE_KINDS = {
    'rrsp': 'rrsp', 'spousal_rrsp': 'rrsp', 'tfsa': 'tfsa',
    'resp': 'resp', 'non_reg': 'non_reg',
}

SOURCES = ('savings', 'external')

_REFUSED_KINDS = {
    'fhsa': ("the engine models no FHSA deduction (the savings-flow FHSA "
             "contribution is not deducted either), so the contribution would "
             "be booked and its deduction silently dropped"),
}

_LOAN_FORBIDDEN_FIELDS = (
    'deduction_timing', 'deduct_from', 'deduction_schedule', 'beneficiary',
)


def map_registered_contributions(doc: Dict, primary_id: str,
                                 spouse_id: Optional[str],
                                 horizon_end: Optional[int]) -> List[Dict[str, Any]]:
    """Map account-targeted entries; liability-targeted entries are left to
    ``map_loan_prepayments`` so the loan mechanism has one spelling (DP#9)."""
    accounts = {a['id']: a for a in doc['accounts']}
    liabilities = {x['id']: x for x in doc.get('liabilities', [])}
    people = {p['id']: p for p in doc.get('people', [])}
    as_of = doc['as_of']
    out: List[Dict[str, Any]] = []
    seen: set = set()
    for entry in doc.get('registered_contributions', []):
        cid = entry['id']
        where = f"registered_contributions[{cid!r}]"
        if cid in seen:
            raise ContractAdaptationError(
                f"registered_contributions declares id={cid!r} more than once; "
                f"a duplicate would double-book a contribution, so it is "
                f"refused rather than deduplicated (DP#32).")
        seen.add(cid)
        source = entry.get('source')
        if source not in SOURCES:
            raise ContractAdaptationError(
                f"{where} declares source={source!r}; every amount must state "
                f"how it is funded, one of {SOURCES} (#549, DP#32).")

        if entry['account'] in liabilities:
            _check_loan_arm(where, entry, primary_id, spouse_id)
            continue

        acc = accounts.get(entry['account'])
        if acc is None:
            raise ContractAdaptationError(
                f"{where} targets {entry['account']!r}, which is neither a "
                f"declared account nor a declared liability (DP#32).")
        kind = acc['kind']
        if kind in _REFUSED_KINDS:
            raise ContractAdaptationError(
                f"{where} targets a {kind} account: refused because "
                f"{_REFUSED_KINDS[kind]} (#488, DP#32).")
        if kind not in BOOKABLE_KINDS:
            raise ContractAdaptationError(
                f"{where} targets account {acc['id']!r} of kind {kind!r}; a "
                f"declared one-off amount can target rrsp, spousal_rrsp, tfsa, "
                f"resp, non_reg, or an eligible liability (#549, DP#32).")
        plan = BOOKABLE_KINDS[kind]

        date = entry['date']
        if date < as_of:
            raise ContractAdaptationError(
                f"{where} is dated {date}, before as_of {as_of}. An amount "
                f"already paid is in the opening balance; declare an RRSP's "
                f"undeducted part as people[].room.rrsp.undeducted_contributions "
                f"instead (#488, DP#32).")
        year = int(date[:4])
        if horizon_end is not None and year > horizon_end:
            raise ContractAdaptationError(
                f"{where} is dated {date}, after the horizon's last year "
                f"{horizon_end}; it would never happen in the run (DP#32).")

        if kind != 'resp' and 'beneficiary' in entry:
            raise ContractAdaptationError(
                f"{where} names beneficiary {entry['beneficiary']!r}, but "
                f"only a resp contribution has a beneficiary (#549, DP#32).")
        if kind == 'non_reg':
            role = _non_reg_role(where, acc, entry['contributor'])
            beneficiary = None
        elif kind == 'resp':
            role = 'household'
            beneficiary = _resp_beneficiary(where, acc, entry, year, people)
        else:
            role = _contributor_role(where, kind, acc['owner'],
                                     entry['contributor'], primary_id, spouse_id)
            beneficiary = None

        mapped = {
            'id': cid, 'year': year, 'plan': plan, 'role': role,
            'amount': float(entry['amount']), 'source': source,
            'deduct_from_year': _deduct_from_year(where, plan, entry, year),
        }
        if beneficiary is not None:
            mapped['beneficiary'] = beneficiary
        if entry.get('deduction_timing') == 'scheduled':
            mapped['claims'] = _scheduled_claims(where, entry, year, horizon_end)
            mapped['deduct_from_year'] = mapped['claims'][0]['year']
        out.append(mapped)
    return out


def _check_loan_arm(where: str, entry: Dict, primary_id: str,
                    spouse_id: Optional[str]) -> None:
    """Refuse every account-only field on a loan arm before the loan adapter
    books it, so nothing the household declared can be silently inert."""
    if entry['source'] != 'savings':
        raise ContractAdaptationError(
            f"{where} repays loan principal from source={entry['source']!r}; "
            f"the engine prices a loan repayment from savings only. Fund the "
            f"investment arms externally if that is the comparison, but a loan "
            f"repayment must use savings (#549, DP#32).")
    for field in _LOAN_FORBIDDEN_FIELDS:
        if field in entry:
            raise ContractAdaptationError(
                f"{where} targets loan {entry['account']!r} and declares "
                f"{field}, which only an account contribution uses; refusing "
                f"rather than accepting an inert field (#549, DP#32).")
    if entry['contributor'] not in {primary_id, spouse_id}:
        raise ContractAdaptationError(
            f"{where} names contributor {entry['contributor']!r}, who is "
            f"neither the primary nor the spouse; household savings can only "
            f"be committed by the couple (#549, DP#32).")


def _non_reg_role(where: str, acc: Dict, contributor: str) -> str:
    owner = acc['owner']
    owners = ({j['person'] for j in owner['joint']}
              if isinstance(owner, dict) else {owner})
    if contributor not in owners:
        raise ContractAdaptationError(
            f"{where}: non_registered account {acc['id']!r} is owned by "
            f"{sorted(owners)}, but contributor {contributor!r} is not one of "
            f"them (DP#32).")
    return 'household'


def _resp_beneficiary(where: str, acc: Dict, entry: Dict, year: int,
                      people: Dict) -> str:
    if 'beneficiary' not in entry:
        raise ContractAdaptationError(
            f"{where} targets RESP {acc['id']!r} without a beneficiary. The "
            f"engine's household allocation is split across the plan's "
            f"beneficiaries; a declared amount must name the child it funds, "
            f"or it would be credited to the siblings instead (#549, DP#32).")
    beneficiary = entry['beneficiary']
    if beneficiary not in acc['resp']['beneficiaries']:
        raise ContractAdaptationError(
            f"{where} names beneficiary {beneficiary!r}, who is not a declared "
            f"beneficiary of RESP {acc['id']!r} (declared: "
            f"{acc['resp']['beneficiaries']}) (DP#32).")
    if entry['contributor'] not in acc['resp']['subscribers']:
        raise ContractAdaptationError(
            f"{where}: contributor {entry['contributor']!r} is not a declared "
            f"subscriber of RESP {acc['id']!r} (DP#32).")
    person = people.get(beneficiary)
    if person is None:
        raise ContractAdaptationError(
            f"{where} names RESP beneficiary {beneficiary!r}, who is not a "
            f"declared person in this contract (DP#32).")
    birth_date = person.get('birth_date')
    if birth_date is None:
        raise ContractAdaptationError(
            f"{where} names RESP beneficiary {beneficiary!r}, who has no "
            f"birth_date; CESG eligibility is date-computed and cannot be "
            f"guessed (DP#1/DP#32).")
    age = year - int(birth_date[:4])
    if age in (16, 17):
        declared_history = acc['resp'].get('beneficiary_history')
        if declared_history is None:
            declared_history = []
        history = next(
            (row for row in declared_history
             if row['beneficiary'] == beneficiary),
            None,
        )
        if history is None:
            raise ContractAdaptationError(
                f"{where} would contribute for {beneficiary!r} at age {age}. "
                f"CESG at 16/17 depends on the pre-15 contribution history, "
                f"and accounts[kind=resp].resp.beneficiary_history does not "
                f"declare it for {beneficiary!r}; a refusal that names the "
                f"missing field is not a finding that the condition failed "
                f"(#295, DP#28/DP#32).")
    return beneficiary


def _scheduled_claims(where: str, entry: Dict, year: int,
                      horizon_end: Optional[int]) -> List[Dict[str, Any]]:
    """Issue #495: the household's fixed claim per tax year, in year order.

    The slices are validated by ``contract_claim_schedule.validate_claim_slices``
    -- the same validator the opening undeducted position uses (#531), because
    both declarations carry the same ``deduction_schedule`` shape (DP#9)."""
    if 'deduction_schedule' not in entry:
        raise ContractAdaptationError(
            f"{where}: deduction_timing=scheduled requires deduction_schedule, "
            f"the amount claimed in each tax year (#495, DP#32).")
    return validate_claim_slices(
        where, entry['deduction_schedule'], float(entry['amount']),
        earliest_year=year, earliest_label='the contribution year',
        horizon_end=horizon_end, total_label='the contribution')


def _contributor_role(where: str, kind: str, owner: Any, contributor: str,
                      primary_id: str, spouse_id: Optional[str]) -> str:
    """The engine slot a contribution is booked under (and, for an RRSP, the
    ledger role that claims its deduction)."""
    if kind == 'spousal_rrsp':
        if spouse_id is None or owner != spouse_id or contributor != primary_id:
            raise ContractAdaptationError(
                f"{where}: a spousal_rrsp contribution must be paid by the "
                f"primary into the spouse's plan -- the engine's one spousal "
                f"pot is that direction only (got contributor {contributor!r}, "
                f"owner {owner!r}) (DP#32).")
        return 'spousal'
    if contributor != owner:
        raise ContractAdaptationError(
            f"{where}: a {kind} contribution is paid by its owner {owner!r}, "
            f"but the contributor is {contributor!r} (DP#32).")
    if contributor == primary_id:
        return 'primary'
    if spouse_id is not None and contributor == spouse_id:
        return 'spouse'
    raise ContractAdaptationError(
        f"{where}: contributor {contributor!r} is neither the primary nor the "
        f"spouse; the engine books a declared contribution only for the couple "
        f"(DP#32).")


def _deduct_from_year(where: str, plan: str, entry: Dict, year: int) -> Optional[int]:
    timing = entry.get('deduction_timing')
    if plan != 'rrsp':
        if timing is not None:
            raise ContractAdaptationError(
                f"{where}: a {plan} contribution is not deductible, so it "
                f"takes no deduction_timing (DP#32).")
        return None
    if timing is None:
        raise ContractAdaptationError(
            f"{where}: an RRSP contribution must declare deduction_timing "
            f"(contribution_year or deferred); when to claim the deduction is "
            f"the household's election and is not defaulted (DP#32).")
    if timing != 'scheduled' and 'deduction_schedule' in entry:
        raise ContractAdaptationError(
            f"{where}: deduction_schedule is only meaningful with "
            f"deduction_timing=scheduled (#495, DP#32).")
    if timing == 'scheduled':
        if 'deduct_from' in entry:
            raise ContractAdaptationError(
                f"{where}: deduct_from is only meaningful with "
                f"deduction_timing=deferred; a schedule names its own years "
                f"(#495, DP#32).")
        return year
    if timing == 'contribution_year':
        if 'deduct_from' in entry:
            raise ContractAdaptationError(
                f"{where}: deduct_from is only meaningful with "
                f"deduction_timing=deferred (DP#32).")
        return year
    if timing != 'deferred':
        raise ContractAdaptationError(
            f"{where}: deduction_timing {timing!r} is neither "
            f"contribution_year nor deferred; an unknown election is refused, "
            f"never read as a deferral (DP#32).")
    if 'deduct_from' not in entry:
        raise ContractAdaptationError(
            f"{where}: deduction_timing=deferred requires deduct_from, the "
            f"first tax year the deduction may be claimed (DP#32).")
    deduct_year = int(entry['deduct_from'][:4])
    if deduct_year <= year:
        raise ContractAdaptationError(
            f"{where}: deduct_from {entry['deduct_from']} is not in a later tax "
            f"year than the contribution ({year}); a deferral must defer "
            f"(DP#32).")
    return deduct_year
