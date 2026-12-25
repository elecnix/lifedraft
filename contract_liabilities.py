"""The ``liabilities[]`` namespace: every facility the household owes on.

* **The property-secured facilities** -- ``resolve_liability_facilities``
  resolves the ONE mortgage (summing a readvanceable charge's tranches,
  #1075), the ONE HELOC, and the ONE line of credit the downstream engine
  consumes. Anything that cannot be reduced to one facility is refused loudly
  rather than silently keeping the first match (#652/#1075).
* **The closed-end consumer debt** -- ``map_consumer_loans`` maps car /
  student / personal loans onto the list ``simulation_rules
  .apply_consumer_loans`` services. An ``intergenerational_loan``, a
  collateralized consumer loan, and a declared deductible portion are each
  refused loudly, because the engine cannot model them (#763/#703/#656).
* **The signed rate vs. the believed rate** -- ``_reconcile_rate_paths``
  reports every place ``assumptions.rate_paths`` contradicts a SIGNED
  liability rate at year zero. A rate declared on a liability wins at year
  zero, always; the contradiction is surfaced, never silently resolved (#685).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from contract_errors import ContractAdaptationError
from loan_prepayment import PRICED_SOURCES


def _find_liability(doc: Dict, kind: str, collateral_id: Optional[str] = None) -> Optional[Dict]:
    # issue #652: heloc/line_of_credit are each consumed as a SINGLE facility
    # downstream (one margin_available, one credit_facility_*). kind=mortgage
    # is the ONE exception: issue #1075 lifts the refusal there (multiple
    # tranches of one readvanceable charge are summed by
    # _aggregate_mortgage_facility, below). Returning the FIRST match and
    # dropping the rest is the exact "engine silently substitutes zero"
    # defect class this adapter exists to prevent (DP#32): a document
    # declaring two kind=heloc liabilities would validate, load, and
    # silently drop the second one's limit. So collect every match and
    # REFUSE LOUDLY on >1, the way >1 couple / >1 intergenerational loan
    # already do, rather than silently keeping one. (Faithfully modelling N
    # fixed sub-accounts sharing one charge is a modelling decision -- for
    # the mortgage it is issue #1075; for a revolving facility there is no
    # summed-facility design at all, so refusing beats fabricating.)
    matches = [
        liab for liab in doc.get("liabilities", [])
        if liab["kind"] == kind
        and (collateral_id is None or liab.get("collateral") == collateral_id)
    ]
    if len(matches) > 1:
        raise ContractAdaptationError(
            f"This document declares {len(matches)} kind={kind} liabilities"
            + (f" secured against {collateral_id!r}" if collateral_id is not None else "")
            + f" ({[m['id'] for m in matches]}), but the adapter consumes exactly "
            f"one {kind} facility. Keeping only the first would silently drop the "
            f"rest (understating the household's debt -- the #603/DP#32 'engine "
            f"silently substitutes zero' defect). A readvanceable all-in-one's N "
            f"fixed sub-accounts are summed for kind=mortgage (issue #1075); no "
            f"such summed-facility design exists for a revolving {kind}, so "
            f"declaring more than one is refused. Declare a single {kind}, or "
            f"track #1075."
        )
    return matches[0] if matches else None


def _normalized_mortgage_facility(tranche: Dict) -> Dict:
    """One kind=mortgage liability as the SINGLE downstream facility dict.

    Every kind=mortgage liability -- the sole mortgage of a plain contract
    AND each tranche of a multi-tranche readvanceable charge (issue #1075) --
    is reduced to this one shape before the mapper reads it, so the single-
    and multi-tranche paths share ONE spelling of the downstream facts
    (DP#9) and the new per-tranche flags (``deductible``, ``cash_back``)
    surface identically on both:

      - ``balance.amount`` / ``rate`` / ``amortization``: what the engine
        consumes (mortgage_balance / mortgage_rate / amortization_years).
      - ``deductible_balance`` / ``deductible_interest``: THIS tranche's
        balance, and its EXACT annual interest (balance * its OWN rate),
        when its interest is deductible under ITA s.20(1)(c) (the new
        `deductible` flag), else real 0.0s (DP#32: absence of the flag is
        "not deductible", never a fabricated balance or interest).
      - ``cash_back_total``: this tranche's declared origination cash-back
        amount, else a real 0.0 (no incentive declared, no inflow).
      - ``cash_back_min_house_amount``: this tranche's declared cash-back
        CONDITION -- the minimum house tranche amount the origination inflow
        is credited at (issue #1075 optimizer half); ABSENT when the
        cash_back block declares none, meaning the credit is unconditional
        (the pre-#1075 behaviour, DP#13: absence is not an opinion, and the
        key is never fabricated).

    ``id``/``collateral`` are carried for the rate_paths reconciliation
    (#685) and the charge-limit check (#664) respectively, which name the
    facility the way the raw liability used to.
    """
    balance = tranche["balance"]["amount"]
    cash_back = tranche.get("cash_back")
    normalized = {
        "id": tranche["id"],
        "kind": tranche["kind"],
        "balance": {"amount": balance, "as_of": tranche["balance"]["as_of"]},
        "rate": tranche["rate"],
        "rate_type": tranche["rate_type"],
        "amortization": tranche["amortization"],
        "collateral": tranche.get("collateral"),
        "open": tranche.get("open", False),
        "renewal_date": tranche["renewal_date"],
        "prepayment_privileges": tranche.get("prepayment_privileges"),
        "tranche_count": 1,
        "deductible_balance": balance if tranche.get("deductible") else 0.0,
        "deductible_interest": balance * tranche["rate"] if tranche.get("deductible") else 0.0,
        "cash_back_total": cash_back["amount"] if cash_back else 0.0,
    }
    # DP#32: presence-based -- a cash_back block that declares a
    # min_house_amount carries it; one that does not carries NO key, so
    # "unconditional credit" and "conditional on $0" stay distinguishable.
    if cash_back is not None and cash_back.get("min_house_amount") is not None:
        normalized["cash_back_min_house_amount"] = cash_back["min_house_amount"]
    return normalized


def _aggregate_mortgage_facility(
    doc: Dict, collateral_id: Optional[str], *, aggregate_tranches: bool
) -> Optional[Dict]:
    """The document's kind=mortgage facilities as ONE downstream facility.

    Issue #1075 (data-model half): a readvanceable all-in-one mortgage is a
    SINGLE registered charge split into N fixed sub-accounts (a house
    tranche, a deductible investment tranche, ...) -- the faithful encoding
    is N ``kind=mortgage`` liabilities sharing one ``collateral``. The
    downstream engine consumes ONE amortizing mortgage (one
    ``mortgage_balance`` / ``mortgage_rate`` / ``amortization_years``), so
    the adapter sums the tranches:

      - balances sum into the single ``mortgage_balance``;
      - the rate is the balance-weighted average (the summed facility's
        total interest is then EXACTLY what the tranches charge separately:
        rate is linear in balance, so no interest is invented or lost);
      - ``deductible_balance`` accumulates each tranche's balance whose new
        ``deductible`` flag is set, and ``deductible_interest`` accumulates
        those tranches' EXACT annual interest (each balance * its OWN rate --
        the weighted-average rate times the summed balance only coincides
        with that sum when every tranche shares one rate). Both surface on
        the config as ``property.deductible_mortgage_balance`` /
        ``property.deductible_mortgage_interest`` for the s.20(1)(c)
        interest pricing (issue #850) to consume;
      - ``cash_back_total`` accumulates each tranche's declared cash-back,
        surfaced as an ``origination_cash_back`` cash-flow in the first
        projection year.

    DP#32 loud refusals (never a silent substitute):

      - tranches secured against DIFFERENT collaterals are two charges, not
        two tranches of one -- summing them would fabricate a single
        mortgage out of unrelated debts, so it is refused loudly;
      - the multi-tranche lift is PRINCIPAL-ONLY (``aggregate_tranches``):
        the summed facility lands in the PRINCIPAL's ``mortgage_balance``,
        so more than one mortgage the principal does NOT secure is refused
        loudly rather than folded into the family home's debt -- a
        rental/cottage charge is not a tranche of the principal's
        readvanceable, and folding it into the principal's balance would
        misattribute the household's debt (DP#32). The unfiltered fallback
        lookup (``aggregate_tranches=False``) still returns a SINGLE legacy
        mortgage that declares no collateral, but keeps the #652 loud >1
        refusal for anything beyond that;
      - tranches with DIFFERENT amortization terms cannot share the one
        downstream schedule (unlike the rate, a term is NOT linear in
        balance, so no single years figure preserves every tranche's
        payment -- that is a genuine modelling decision, and refusing is
        the honest answer until a decision exists);
      - a zero TOTAL balance makes the weighted-average rate undefined
        (0/0) -- refused loudly rather than guessed.

    ``collateral_id`` follows ``_find_liability``'s convention: None means
    "no filter" (every kind=mortgage liability in the document), a value
    restricts to tranches registered against that property. The caller
    tries the principal's id first (``aggregate_tranches=True`` -- the only
    lookup that may sum >1) and falls back to the unfiltered lookup
    (``aggregate_tranches=False`` -- >1 is refused), exactly as the
    pre-#1075 single-facility lookup did.
    """
    matches = [
        liab for liab in doc.get("liabilities", [])
        if liab["kind"] == "mortgage"
        and (collateral_id is None or liab.get("collateral") == collateral_id)
    ]
    if not matches:
        return None
    if len(matches) == 1:
        return _normalized_mortgage_facility(matches[0])
    collaterals = {m.get("collateral") for m in matches}
    if len(collaterals) > 1:
        raise ContractAdaptationError(
            f"This document declares {len(matches)} kind=mortgage liabilities "
            f"({[m['id'] for m in matches]}) against DIFFERENT collaterals "
            f"({sorted(str(c) for c in collaterals)}). The adapter models ONE "
            f"amortizing mortgage facility (mortgage_balance/mortgage_rate); "
            f"summing mortgages that secure DIFFERENT charges would fabricate a "
            f"single debt out of unrelated ones -- the #603/DP#32 'engine "
            f"silently substitutes zero' defect in reverse. Only tranches of "
            f"ONE readvanceable charge (a shared `collateral`) can be summed "
            f"(issue #1075). Declare the tranches against the same property, "
            f"or model the other mortgage as a separate charge the engine can "
            f"represent (e.g. a property's `financing`)."
        )
    if not aggregate_tranches:
        raise ContractAdaptationError(
            f"This document declares {len(matches)} kind=mortgage liabilities "
            f"({[m['id'] for m in matches]}) sharing one collateral "
            f"({sorted(str(c) for c in collaterals)}) that is NOT the "
            f"principal's charge. The adapter models ONE amortizing mortgage "
            f"facility on the principal's charge (mortgage_balance/"
            f"mortgage_rate), and the multi-tranche lift of issue #1075 -- "
            f"summing the fixed sub-accounts of one readvanceable charge -- "
            f"exists ONLY for the principal's own charge: folding another "
            f"property's debt into the family home's mortgage_balance would "
            f"misattribute the household's debt (DP#32). The #652 loud "
            f"refusal therefore stands for every multi-mortgage document the "
            f"principal does not secure. Declare a single mortgage, or track "
            f"#1075."
        )
    terms = {m["amortization"]["years"] for m in matches}
    if len(terms) > 1:
        raise ContractAdaptationError(
            f"This document declares {len(matches)} kind=mortgage tranches sharing "
            f"one charge ({[m['id'] for m in matches]}) with DIFFERENT amortization "
            f"terms ({sorted(terms)} years). The engine amortizes the summed "
            f"mortgage_balance on ONE schedule; unlike the rate (linear in balance, "
            f"so the balance-weighted average preserves every tranche's interest "
            f"exactly), no single years figure preserves every tranche's payment, "
            f"so picking one -- or averaging -- would silently reprice N signed "
            f"contracts (DP#32). Align the tranches' amortization_years, or track "
            f"#1075 for a multi-schedule engine."
        )
    privileged = [m["id"] for m in matches if m.get("prepayment_privileges")]
    if privileged:
        raise ContractAdaptationError(
            f"This document declares prepayment privileges on tranche(s) "
            f"{privileged} of a mortgage split into {len(matches)} tranches "
            f"({[m['id'] for m in matches]}). Issue #113's privilege is "
            f"per-tranche (each tranche has its own annual allowance), while "
            f"this engine amortizes the summed tranches on ONE schedule and "
            f"already refuses a prepayment against an individual tranche. "
            f"Applying one declared allowance to the summed facility would "
            f"price another tranche's principal against the wrong cap; "
            f"silently discarding the block would hide a real contract term. "
            f"Refusing loudly (DP#32). Declare a single mortgage, or track "
            f"#1075/#112 for per-tranche schedules and privileges."
        )
    total = sum(m["balance"]["amount"] for m in matches)
    if total <= 0:
        raise ContractAdaptationError(
            f"This document declares {len(matches)} kind=mortgage tranches "
            f"({[m['id'] for m in matches]}) whose balances sum to ${total:,.0f}. "
            f"The balance-weighted average rate is undefined for a zero total "
            f"(0/0) -- refused loudly rather than guessed (DP#32). A paid-off "
            f"mortgage declares a single zero-balance liability, not N of them."
        )
    weighted_rate = sum(m["balance"]["amount"] * m["rate"] for m in matches) / total
    first = matches[0]
    facility = _normalized_mortgage_facility(first)
    facility["balance"] = {"amount": total, "as_of": first["balance"]["as_of"]}
    facility["rate"] = weighted_rate
    facility["tranche_count"] = len(matches)
    facility["deductible_balance"] = sum(
        m["balance"]["amount"] for m in matches if m.get("deductible"))
    facility["deductible_interest"] = sum(
        m["balance"]["amount"] * m["rate"] for m in matches if m.get("deductible"))
    facility["cash_back_total"] = sum(
        m["cash_back"]["amount"] for m in matches if m.get("cash_back"))
    # Issue #1075 (optimizer half): the summed origination inflow is ONE
    # credit, so its condition is the STRICTEST declared one -- the whole
    # credit is withheld unless the swept house tranche clears every
    # declared threshold. Presence-based (DP#32): no declaration, no key.
    # (Read the RAW cash_back blocks -- ``matches`` are document
    # liabilities, not the normalized facilities; the base facility built
    # from ``first`` already carries the first tranche's condition, and
    # this max over ALL of them overwrites it with the true strictest.)
    declared_house_conditions = [
        m["cash_back"]["min_house_amount"] for m in matches
        if m.get("cash_back") is not None
        and m["cash_back"].get("min_house_amount") is not None]
    if declared_house_conditions:
        facility["cash_back_min_house_amount"] = max(declared_house_conditions)
    return facility


# ── Signed rate (fact) vs. rate_paths (belief) — issue #685 ───────────────
#
# `liabilities[].rate` is a FACT: it is what this household pays today, off a
# signed contract, and a statement settles it. `assumptions.rate_paths.*` is a
# BELIEF: what the borrowing is expected to cost over the horizon, which no
# document fixes decades out (the schema's own `$defs/rate_path` x-uncertainty
# says exactly this: "only your CURRENT signed rate is a fact (see
# liability.rate)").
#
# Before #685 the belief SILENTLY WON at year zero: `to_internal_config` mapped
# `rate_paths.heloc.rate` onto `assumptions.heloc_rate`, which is
# `simulation_config.resolve_heloc_rate`'s FIRST tier — so every optimizer,
# ranking and reporting consumer priced the household's Smith-Manoeuvre spread
# off the belief, while `simulation.py`'s engine charged the declared
# `property.heloc_rate` (#654). One run, two different HELOC rates, no warning.
# A stale `rate_paths` block — in the case that surfaced this, the household's
# PREVIOUS lender's rate — projected 44 years at a cost of debt that
# contradicted the mortgage the engine had loaded one function earlier.
#
# The precedence is now explicit, and it is not negotiable: **a rate declared on
# a liability wins at year zero, always.** A `rate_paths` entry describes what
# happens AFTER the current term — it never repricess a rate the contract has
# already pinned. And when the two disagree about year zero, that is a
# contradiction in the user's own input, so it is surfaced (a `logger.warning`
# here, plus a `model_fidelity` Approximation naming the liability, both rates
# and the winner, on every output surface) rather than silently resolved.

def _rate_path_year0(path: Dict) -> Optional[float]:
    """The rate a `$defs/rate_path` belief asserts for the CURRENT year.

    `fixed` asserts one rate for every year, so year zero is `rate`.
    `variable`/`forecast` assert a year-indexed `path`, so year zero is
    `path[0]`. An empty `path` asserts nothing about year zero — that is
    absence, and it returns None (DP#32: absence is not zero).
    """
    if path["type"] == "fixed":
        return path["rate"]
    series = path["path"]  # schema-required for variable/forecast
    return series[0] if series else None


def _reconcile_rate_paths(rate_paths: Dict,
                          liabilities_by_kind: Dict[str, Optional[Dict]]) -> List[Dict]:
    """Every place a `rate_paths` BELIEF contradicts a SIGNED rate at year zero.

    Returns one record per contradiction: the liability whose declared rate the
    belief disagrees with, both rates, and which one the run uses (always the
    declared one). An empty list means the document is self-consistent — the
    belief either agrees with the contract at year zero or the contract does not
    pin that rate at all (no such liability declared), which is the only reading
    under which a `rate_paths` entry is free to supply year zero itself.

    Pure (DP#3): no logging, no mutation. The caller decides how loudly to say
    it. `model_fidelity.rate_path_conflicts()` reads the records back off the
    internal config so every report surface can name the same figures.
    """
    conflicts: List[Dict] = []
    for kind, liab in liabilities_by_kind.items():
        path = rate_paths.get(kind)
        if liab is None or path is None:
            continue
        believed = _rate_path_year0(path)
        declared = liab["rate"]  # schema-required on mortgage/heloc
        if believed is None or believed == declared:
            continue
        conflicts.append({
            "liability_id": liab["id"],
            "liability_kind": kind,
            "declared_rate": declared,
            "believed_rate": believed,
            "winner": "declared",
        })
    return conflicts


def resolve_liability_facilities(doc: Dict, principal: Optional[Dict]) -> tuple:
    """The household's three borrowing facilities, as
    ``(mortgage, heloc, credit_facility)``.

    The mortgage is looked up against the principal's charge FIRST (the only
    lookup that may SUM a readvanceable all-in-one's tranches, #1075) and
    falls back to the unfiltered lookup for a legacy document whose mortgage
    declares no collateral. The HELOC follows the same order. A
    ``line_of_credit`` is NOT looked up by collateral -- it need not be tied to
    the principal at all, which is the whole point of the unsecured case
    (#689)."""
    # issue #1075 (data-model half): the mortgage is now aggregated -- N
    # kind=mortgage tranches sharing one collateral (a readvanceable
    # all-in-one's fixed sub-accounts) are summed into the single downstream
    # facility (balance-weighted rate, summed deductible balance/interest,
    # summed cash-back). The multi-tranche lift is PRINCIPAL-ONLY: the
    # summed facility lands in the principal's mortgage_balance, so only
    # the principal-collateral lookup may sum >1 (aggregate_tranches=True).
    # Lookup ORDER is unchanged from pre-#1075: try the principal's
    # collateral first, fall back to the unfiltered lookup (legacy documents
    # whose mortgage declares no collateral). The fallback
    # (aggregate_tranches=False) keeps the #652 loud >1 refusal -- a
    # document with NO principal-secured mortgage and several others must
    # refuse loudly even when they share one collateral, never silently fold
    # a rental/cottage debt into the family home's balance (DP#32; see
    # _aggregate_mortgage_facility).
    # A debt secured by another declared property belongs to that property
    # (``contract_property``), so neither fallback may take it for the home's (#661).
    others = {prop["id"] for prop in doc.get("properties", [])
              if principal is None or prop["id"] != principal["id"]}
    not_elsewhere = {**doc, "liabilities": [
        liab for liab in doc.get("liabilities", [])
        if liab.get("collateral") not in others]}
    mortgage = None
    if principal is not None:
        mortgage = _aggregate_mortgage_facility(
            doc, principal["id"], aggregate_tranches=True)
    if mortgage is None:
        mortgage = _aggregate_mortgage_facility(
            not_elsewhere, None, aggregate_tranches=False)
    heloc = None
    if principal is not None:
        heloc = _find_liability(doc, "heloc", principal["id"])
    if heloc is None:
        heloc = _find_liability(not_elsewhere, "heloc")
    # issue #689: a revolving line of credit, secured or not. NOT looked up
    # by collateral_id the way mortgage/heloc are above -- a line_of_credit
    # is not necessarily tied to `principal` at all (that is the whole point
    # of the unsecured case a real household's signed facility needed to
    # represent). The first declared line_of_credit liability is this
    # household's facility; only one is supported today, matching the
    # single-facility pattern mortgage/heloc already have.
    credit_facility = _find_liability(doc, "line_of_credit")
    return mortgage, heloc, credit_facility


def refuse_debt_above_the_charge(prop: Dict, declared_mortgage: float,
                                 heloc: Optional[Dict],
                                 credit_facility: Optional[Dict]) -> None:
    """Refuse the debts secured by ``prop`` when no lender could have granted them.

    The home and every other property follow the same limits, each against its own
    value (#664, #656).
    """
    # issue #664/#689: a readvanceable mortgage, its HELOC, and any
    # SECURED line of credit against the same property are carved out
    # of ONE registered charge with ONE combined limit -- refuse loudly
    # (DP#32) if the document itself declares secured debt that already
    # exceeds it, rather than silently modeling a >80% LTV facility.
    # Checked here, at the ONE contract-loading boundary, so every
    # caller of to_internal_config gets the refusal regardless of
    # whether an LTV overlay is ever applied downstream
    # (apply_ltv_overlay/apply_overlay re-check after any overlay that
    # grows the mortgage further, per their own docstrings).
    # The OSFI B-20 charge geometry moved out of simulation_config into its
    # own module when the config was split (DP#25: one concept, no imports).
    from charge_limits import (
        charge_limit as _charge_limit, heloc_revolving_limit as _heloc_revolving_limit,
        OSFI_B20_CHARGE_LTV_MAX, OSFI_B20_REVOLVING_LTV_MAX, _CHARGE_TOLERANCE,
    )
    house_value = prop["value"]["amount"]
    declared_heloc_limit = heloc["limit"] if heloc else 0
    declared_cf_limit = credit_facility["limit"] if credit_facility else 0
    combined_limit = _charge_limit(house_value, OSFI_B20_CHARGE_LTV_MAX)
    combined_secured = declared_mortgage + declared_heloc_limit + declared_cf_limit
    if combined_secured > combined_limit + _CHARGE_TOLERANCE:
        raise ContractAdaptationError(
            f"Declared mortgage (${declared_mortgage:,.0f}) + HELOC limit "
            f"(${declared_heloc_limit:,.0f})"
            + (f" + secured line of credit limit (${declared_cf_limit:,.0f})"
               if credit_facility else "")
            + f" = ${combined_secured:,.0f} secured debt exceeds the charge "
            f"registered against {prop['id']!r} (${combined_limit:,.0f} = "
            f"{OSFI_B20_CHARGE_LTV_MAX:.0%} of ${house_value:,.0f} house value "
            f"-- OSFI B-20's legal maximum LTV for an uninsured combined loan "
            f"plan). Every facility secured against the SAME property shares "
            f"ONE registered charge -- this is not a valid combination (#664/#689)."
        )
    # Issue #1039: the OPENING POSITION cross-check (#664). The check
    # above validates the facilities' LIMITS -- potential borrowing.
    # This validates the household's TRUE OPENING POSITION: mortgage +
    # actually-drawn HELOC balance <= the registered charge. When the
    # drawn balance is within its own limit it is arithmetically implied
    # by the limits check above (drawn <= limit), so this fires only when
    # a document declares a drawn balance ABOVE its facility's limit that
    # also breaches the charge -- and it fires BEFORE the over-limit
    # refusal below so the household learns about the charge breach (the
    # fact that governs any refinancing) first, never just the
    # bookkeeping error.
    opening_drawn = heloc["balance"]["amount"] if heloc else 0
    if (opening_drawn > 0
            and declared_mortgage + opening_drawn > combined_limit + _CHARGE_TOLERANCE):
        raise ContractAdaptationError(
            f"liability {heloc['id']!r} (kind=heloc) declares an opening "
            f"drawn balance of ${opening_drawn:,.0f}, which together with "
            f"the mortgage (${declared_mortgage:,.0f}) puts ${declared_mortgage + opening_drawn:,.0f} "
            f"of secured debt against {prop['id']!r} -- beyond the "
            f"charge registered on it (${combined_limit:,.0f} = "
            f"{OSFI_B20_CHARGE_LTV_MAX:.0%} of ${house_value:,.0f} house "
            f"value). An opening drawn position is honoured as a true "
            f"starting balance (#1039), but no true position can exceed "
            f"the registered charge securing it (#664). Refusing loudly "
            f"rather than simulating debt no lender could have advanced."
        )
    if heloc:
        revolving_limit = _heloc_revolving_limit(house_value, OSFI_B20_REVOLVING_LTV_MAX)
        if declared_heloc_limit > revolving_limit + _CHARGE_TOLERANCE:
            raise ContractAdaptationError(
                f"Declared HELOC limit (${declared_heloc_limit:,.0f}) on "
                f"{prop['id']!r} exceeds the revolving-only ceiling "
                f"(${revolving_limit:,.0f} = {OSFI_B20_REVOLVING_LTV_MAX:.0%} of "
                f"${house_value:,.0f} house value) -- OSFI B-20 caps the "
                f"readvanceable/revolving segment of a combined loan plan at "
                f"65% LTV independent of the 80% combined cap; lending between "
                f"65% and 80% must be amortizing and non-readvanceable (#664). "
                f"(A secured line_of_credit is NOT subject to this specific "
                f"sub-ceiling -- it is not the mortgage-paired readvance "
                f"mechanism OSFI's 65% figure targets -- only to the 80% "
                f"combined cap above.)"
            )


def refuse_an_unusable_line(heloc: Dict) -> None:
    """Refuse a drawn line whose tax treatment or limit can't be right (#1039)."""
    heloc_drawn = heloc["balance"]["amount"]
    heloc_deductibility = heloc.get("deductibility")
    if heloc_drawn > 0 and heloc_deductibility is None:
        raise ContractAdaptationError(
            f"liability {heloc['id']!r} (kind=heloc) declares balance.amount="
            f"{heloc_drawn:,.0f} > 0, an OPENING DRAWN balance, but no "
            f"deductibility block. The engine honours an opening drawn "
            f"position as a true starting balance (#1039) -- but its "
            f"s.20(1)(c) trace cannot be derived: the original borrowing's "
            f"purpose is a historical fact only the document carries, and "
            f"defaulting it to fully-deductible or fully-personal would "
            f"both fabricate a tax position (DP#32). Declare "
            f"deductibility.investment_portion = p (the share of the "
            f"opening balance traced to investment use), or set "
            f"balance.amount = 0 if the facility is actually undrawn."
        )
    if heloc_drawn > heloc["limit"]:
        raise ContractAdaptationError(
            f"liability {heloc['id']!r} (kind=heloc) declares "
            f"balance.amount={heloc_drawn:,.0f} above its own limit "
            f"({heloc['limit']:,.0f}). An opening drawn position is "
            f"honoured as a true starting balance (#1039), but a facility "
            f"cannot be drawn past its declared credit limit -- no lender "
            f"balances that. Fix the balance or the limit; refusing "
            f"loudly rather than simulating a negative undrawn room."
        )


def map_consumer_loans(doc: Dict) -> List[Dict[str, Any]]:
    """The closed-end consumer liabilities (car_loan / student_loan /
    personal_loan) as the first-class ``consumer_loans`` list
    ``simulation_rules.apply_consumer_loans`` amortizes year by year."""
    # ── issue #763: closed-end consumer liabilities (car_loan, student_loan,
    # personal_loan) -- amortizing consumer debt with a balance, a rate, a
    # fixed monthly payment and a payoff date. Before this block they were
    # schema-valid, parsed, schema-validated, accepted -- and then SILENTLY
    # DROPPED before the engine saw them: their balance, rate and
    # payment_monthly never reached debt service, the solvency identity
    # (#679) or the runway metric (#758). That is the exact "engine silently
    # substitutes zero" defect class this repo exists to kill (DP#32), and
    # the contract-reachability detector measured every one of their leaves
    # as DROPPED at the adapter.
    #
    # They are NOT aliased onto the mortgage (DP#7: model the mechanism, not
    # the branded product): a consumer loan is a separate, unsecured,
    # closed-end amortizing liability the household services alongside the
    # mortgage -- distinct from the revolving HELOC/line_of_credit and from
    # the property-secured mortgage. Mapped into a first-class
    # `consumer_loans` list the engine amortizes year by year
    # (simulation_rules.apply_consumer_loans) and folds into the solvency
    # identity's debt-service term and the reserve/runway sizing (#758).
    #
    # interest is NOT deductible (a car/student/personal loan finances
    # consumption, not income-earning property): the #656 default-to-
    # deductible defect is guarded here -- an absent `deductibility` defaults
    # to non-deductible (investment_portion=0), and a declared investment_portion
    # > 0 is REFUSED LOUDLY rather than silently coerced either way. Deductible
    # consumer-loan interest tracing (ITA s.20(1)(c) on a borrowed-to-invest
    # personal loan) is the #703 lender-identity sub-problem, not this issue.
    consumer_loans: List[Dict[str, Any]] = []
    for liab in doc.get("liabilities", []):
        kind = liab["kind"]
        if kind in ("mortgage", "heloc", "line_of_credit"):
            continue  # handled above -- property-secured / revolving facilities
        if kind == "intergenerational_loan":
            # #703: the lender-identity field this kind needs (who the loan is
            # owed to -- a family member, with its own estate/attribution
            # semantics) is not yet modelled. Accept-and-ignore is not an
            # acceptable state (DP#32), so the contract is refused LOUDLY,
            # naming the kind and the blocking issue -- never silently dropped.
            raise ContractAdaptationError(
                f"liability {liab['id']!r} is kind=intergenerational_loan, "
                f"which the engine cannot yet consume: its lender-identity "
                f"field (#703) is not modelled, so loading it would silently "
                f"drop a real debt the household declared. Refusing rather "
                f"than substituting zero (DP#32). Track #703 for this kind; "
                f"until then declare it as a personal_loan if its semantics "
                f"fit, or omit it."
            )
        # No defensive `else: raise` for an unknown kind here: to_internal_config
        # calls validate_contract(doc) at the top, which rejects any kind not in
        # the schema's liability_kind enum before this loop runs -- so by here
        # `kind` is guaranteed to be one of the enum values, all of which are
        # handled above (mortgage/heloc/line_of_credit skipped, intergenerational
        # refused, car/student/personal mapped). The "every enum kind is
        # consumed-or-refused" invariant is enforced by tests/architecture/
        # test_contract_reachability.py's GATE 4 against the live schema enum,
        # not by an unreachable branch here (DP#9: no dead code).
        # A consumer loan secured against real estate is a different product
        # (it would count against the property's registered charge, #664/#689)
        # -- the engine models consumer loans as UNSECURED. A non-null
        # collateral is refused loudly rather than silently ignored (DP#32):
        # the household stated a fact the engine would otherwise mis-model.
        if liab.get("collateral") is not None:
            raise ContractAdaptationError(
                f"liability {liab['id']!r} (kind={kind}) declares "
                f"collateral={liab['collateral']!r}: a consumer loan secured "
                f"against real estate is a different product from the unsecured "
                f"amortizing consumer debt this engine models (#763). Its "
                f"balance would belong in the property's registered charge "
                f"(#664/#689), not in consumer_loans. Declare collateral=null, "
                f"or model the facility as a line_of_credit/heloc."
            )
        # #656/#703 guard: deductibility is honored by refusing the case the
        # engine cannot model. An absent deductibility defaults to
        # non-deductible (the safe direction -- consumption debt is not
        # deductible); a declared investment_portion > 0 is refused loudly
        # rather than silently dropped or silently made deductible.
        deductibility = liab.get("deductibility")
        if deductibility is not None and deductibility["investment_portion"] > 0:
            raise ContractAdaptationError(
                f"liability {liab['id']!r} (kind={kind}) declares "
                f"deductibility.investment_portion={deductibility['investment_portion']:.4f} "
                f"> 0, asserting some of its interest is deductible (ITA "
                f"s.20(1)(c)). This engine does not model deductible interest "
                f"on a closed-end consumer loan -- the s.20(1)(c) tracing path "
                f"lives on the readvanceable HELOC (#656/#703), and silently "
                f"honouring OR silently ignoring this declaration would both be "
                f"the DP#32 default-to-deductible / drop-the-declaration defect. "
                f"Refusing loudly. Declare investment_portion=0 (consumption "
                f"debt, not deductible) or track #703."
            )
        amort = liab["amortization"]  # schema-required on closed-end kinds
        consumer_loans.append({
            # `id`/`kind` travel with the loan for reporting/traceability; the
            # engine's amortization reads only the four numeric facts below.
            "id": liab["id"],
            "kind": kind,
            "balance": liab["balance"]["amount"],
            "rate": liab["rate"],
            "payment_monthly": amort["payment_monthly"],
            "amortization_years": amort["years"],
        })
    return consumer_loans


#: The kinds a prepayment cannot repay, and why. A ``line_of_credit``'s opening
#: drawn balance never reaches the fold (``contract_principal`` deliberately does
#: not map it -- only the solvency waterfall ever draws it), so there is no
#: balance to reduce.
_UNREDUCIBLE_KINDS = {
    "line_of_credit": "its opening drawn balance is not carried into the "
                      "simulation (only the solvency waterfall ever draws it), "
                      "so there is no balance to reduce",
}

# Why each schema source outside loan_prepayment.PRICED_SOURCES is refused.
_UNPRICED_SOURCES = {
    "tfsa": "the withdrawal's room is regained only next January, which the "
            "engine does not yet model for a declared withdrawal",
    "rrsp": "a taxable withdrawal's income tax is priced only by the drawdown "
            "rules, not for a declared one",
}


def map_mortgage_prepayment_privileges(mortgage: Optional[Dict]) -> Optional[Dict]:
    """The internal terms that price a closed mortgage's partial prepayments.

    Issue #113. A declared ``prepayment_privileges`` block becomes validated
    terms plus the two facts the schedule supplies: the contract rate and the
    months left in the term. An OPEN term has no penalty and refuses a
    privilege block (the two declarations contradict each other).

    A closed VARIABLE term with no block keeps today's behaviour explicitly:
    no annual allowance, no payment-increase allowance, and three months'
    interest at the contract rate on every prepaid dollar. Those are real
    zeroes representing a contract that declared no privilege -- not an
    inferred discount. A closed FIXED term with no block returns None; the
    prepayment mapper refuses it loudly when a prepayment actually targets it,
    because its IRD needs a comparison rate no contract fact supplies.
    """
    if mortgage is None:
        return None
    block = mortgage.get("prepayment_privileges")
    is_open = bool(mortgage.get("open", False))
    if is_open:
        if block is not None:
            raise ContractAdaptationError(
                f"Mortgage {mortgage['id']!r} declares both open=true and "
                f"prepayment_privileges. An open term has no prepayment "
                f"penalty and no privilege to exhaust; declaring both is "
                f"contradictory, so it is refused rather than choosing one "
                f"silently (issue #113, DP#32)."
            )
        return None
    as_of = mortgage["balance"]["as_of"]
    renewal = mortgage["renewal_date"]
    from datetime import date
    # The schedule's month 0 is January of the snapshot year (the contract's
    # own dated lumps are indexed the same way), so the term measured here is
    # the one that month 0 opens with.
    start = date(int(as_of[:4]), 1, 1)
    end = date.fromisoformat(renewal)
    remaining_months = max(0, (end.year - start.year) * 12
                           + end.month - start.month)
    if block is None:
        if mortgage["rate_type"] != "variable":
            return None
        block = {
            "original_principal": mortgage["balance"]["amount"],
            "annual_lump_sum_pct": 0.0,
            "payment_increase_multiplier": 0.0,
            "penalty_mode": "three_months_interest",
            "penalty_months_interest": 3,
            "penalty_rate_basis": "contract",
        }
    # Validate here, at the contract boundary, so a malformed block is refused
    # even on a document that declares no prepayment yet.
    from countries.canada.prepayment_privileges import PrepaymentPrivileges
    terms = dict(block)
    terms["contract_rate"] = mortgage["rate"]
    terms["remaining_term_months"] = remaining_months
    PrepaymentPrivileges.from_dict(terms)
    return terms


def map_loan_prepayments(doc: Dict, heloc: Optional[Dict], mortgage: Optional[Dict],
                         horizon_end: Optional[int]) -> List[Dict[str, Any]]:
    """``decisions.loan_prepayments[]`` -> the internal ``loan_prepayments`` list.

    Issue #513: a declared repayment of loan principal. Every declaration the
    engine cannot honour is refused here, naming the id / source / kind, rather
    than accepted and ignored (DP#32): an unknown target, a target kind with no
    balance to reduce, a source the engine cannot price, an amount above a
    closed-end loan's opening balance, a date before the snapshot or after the
    horizon (the fold would never reach it), a duplicate id. The checks that
    need the year's own balance (a revolving line's balance moves) run in the
    fold's ``loan_prepayment`` rule instead.

    ``heloc`` and ``mortgage`` are the facilities ``resolve_liability_facilities``
    returned -- the ones the engine carries. A target is checked against them, not
    against a second reading of which liability that should be (DP#9).

    Returns ``[]`` when none is declared; the caller then keeps the key out of
    the internal shape so a household without one round-trips unchanged.
    """
    from datetime import date

    declared = list(doc["decisions"].get("loan_prepayments", []))
    # Issue #549: a registered_contributions[] arm may target a liability so the
    # SAME declared amount can be swept across account destinations and loan
    # principal. It becomes the existing prepayment mechanism here -- one
    # spelling of the repayment, never a second one.
    liabilities = {liab["id"]: liab for liab in doc.get("liabilities", [])}
    for entry in doc.get("registered_contributions", []):
        if entry["account"] in liabilities:
            declared.append({
                "id": entry["id"], "target": entry["account"],
                "amount": entry["amount"], "on": entry["date"],
                "source": entry["source"],
            })
    as_of = date.fromisoformat(doc["as_of"])
    seen: set = set()
    out: List[Dict[str, Any]] = []
    for pre in declared:
        pid, target, source = pre["id"], pre["target"], pre["source"]
        where = f"decisions.loan_prepayments[id={pid!r}]"
        if pid in seen:
            raise ContractAdaptationError(
                f"{where}: the id is declared twice; each prepayment needs its "
                f"own id so a sweep and an error can name it.")
        seen.add(pid)
        if target not in liabilities:
            raise ContractAdaptationError(
                f"{where} targets {target!r}, but no liability with that id is "
                f"declared (declared ids: {sorted(liabilities)}). Refusing "
                f"rather than repaying nothing (DP#32).")
        kind = liabilities[target]["kind"]
        if kind in _UNREDUCIBLE_KINDS:
            raise ContractAdaptationError(
                f"{where} targets {target!r} (kind={kind}), which a prepayment "
                f"cannot reduce: {_UNREDUCIBLE_KINDS[kind]}. Target the heloc or "
                f"a car_loan / student_loan / personal_loan, or omit it (DP#32).")
        if kind == "heloc":
            if heloc is None or heloc["id"] != target:
                raise ContractAdaptationError(
                    f"{where} targets heloc {target!r}, but the engine's one "
                    f"drawn HELOC facility is "
                    f"{heloc['id'] if heloc else None!r}; a repayment against "
                    f"any other heloc would silently reduce a different "
                    f"liability (DP#32).")
            target_kind = "heloc"
        elif kind == "mortgage":
            # At least this target is a declared mortgage, so the engine has
            # resolved a facility (or refused the document).
            tranches = [m["id"] for m in doc["liabilities"]
                        if m["kind"] == "mortgage"
                        and m.get("collateral") == mortgage["collateral"]]
            if target not in tranches:
                raise ContractAdaptationError(
                    f"{where} targets mortgage {target!r}, but the mortgage the "
                    f"engine amortizes is {mortgage['id']!r}; a repayment "
                    f"against another property's mortgage would reduce the "
                    f"wrong balance (DP#32).")
            if len(tranches) > 1:
                raise ContractAdaptationError(
                    f"{where} targets {target!r}, one tranche of a mortgage split "
                    f"into {tranches}. The engine amortizes their sum on one "
                    f"schedule, so a tranche has no balance of its own to reduce "
                    f"(DP#32).")
            target_kind = "mortgage"
        else:
            # Every other kind is a closed-end consumer loan, which
            # map_consumer_loans has already mapped or refused.
            target_kind = "consumer_loan"
        if source not in PRICED_SOURCES:
            reason = _UNPRICED_SOURCES.get(
                source, "only savings and a non-registered sale are priced")
            raise ContractAdaptationError(
                f"{where} funds the repayment from source={source!r}, which the "
                f"engine cannot price: {reason}. The supported sources are "
                f"{', '.join(PRICED_SOURCES)}; refusing rather than accepting "
                f"a source and ignoring its cash-flow effects (DP#32).")
        on = date.fromisoformat(pre["on"])
        if on < as_of:
            raise ContractAdaptationError(
                f"{where} is dated {pre['on']}, before the document's as_of "
                f"{doc['as_of']}: the snapshot already reflects it, so it would "
                f"repay a balance that is no longer there (DP#32).")
        if horizon_end is not None and on.year > horizon_end:
            raise ContractAdaptationError(
                f"{where} is dated {pre['on']}, after the projection horizon "
                f"(last year {horizon_end}): the fold would never reach it, "
                f"so it would silently do nothing (DP#32).")
        opening = liabilities[target]["balance"]["amount"]
        reducible_only_down = target_kind == "consumer_loan"
        # Issue #113: a declared closed fixed-rate contract must supply the
        # terms that make its prepayment cost priceable. Without them the run
        # would either invent an IRD comparison rate or silently charge no
        # penalty -- both are plausible wrong numbers (DP#32).
        if (target_kind == "mortgage"
                and not liabilities[target].get("open", False)
                and liabilities[target]["rate_type"] == "fixed"
                and liabilities[target].get("prepayment_privileges") is None):
            raise ContractAdaptationError(
                f"{where} prepays a CLOSED fixed-rate mortgage {liabilities[target]['id']!r}: "
                f"its excess-prepayment penalty is three months' interest or the "
                f"interest-rate differential, and the contract declares neither "
                f"prepayment_privileges nor an IRD comparison (posted) rate. "
                f"Declare the privilege block on the liability, declare the "
                f"term open, or omit the prepayment (issue #113, DP#32).")
        if pre["amount"] > opening and (reducible_only_down
                                        or on.year == as_of.year):
            raise ContractAdaptationError(
                f"{where} repays {pre['amount']:,.2f} against {target!r}, whose "
                f"balance is {opening:,.2f}. A repayment above the balance is "
                f"refused, never clamped (DP#32).")
        out.append({
            "id": pid, "target": target, "target_kind": target_kind,
            "amount": pre["amount"], "on": pre["on"], "source": source,
            **({"remaining_term_months": max(
                    0, (date.fromisoformat(liabilities[target]["renewal_date"]).year - on.year) * 12
                    + date.fromisoformat(liabilities[target]["renewal_date"]).month - on.month)}
               if target_kind == "mortgage" else {}),
        })
    return out
