"""The NON-principal ``properties[]``: the cottage, the rental, the plex.

``_map_owned_properties`` carries every property the couple owns onto the
annual balance sheet as a ``{id, kind, value_share}`` entry (issue #692), plus
whatever dynamics the document declares on it: appreciation (#956 bite A), a
dated purchase with financing (#696/#967), a dated sale (#956 bites B/C),
recurring carrying costs (#1010), a funding sweep (#1011), and rental income
with CCA and short-term-rental classification (#693/#694/#697).

The PRINCIPAL residence is deliberately excluded here -- its value reaches the
annual side through ``cfg['property']`` (LTV and charge math), so counting it
again in ``cfg['properties']`` would double it. Its mapping lives in
``contract_principal``.

``_annual_amortization_schedule`` is the ONE spelling of a financed purchase's
amortization (DP#9): the servicing rule, the rental interest deduction and the
balance-sheet debt total all read the schedule it builds, never three
computations that could drift.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from contract_errors import ContractAdaptationError, ImpossibleDatesError
from contract_liabilities import (
    _find_liability, refuse_an_unusable_line, refuse_debt_above_the_charge,
)
from contract_people import _owner_shares, share_of

_NAMES = {"mortgage": "mortgage", "heloc": "line of credit"}


def _find_property(doc: Dict, kind: str) -> Optional[Dict]:
    for prop in doc.get("properties", []):
        if prop["kind"] == kind:
            return prop
    return None


def _dated_year(event: Dict) -> int:
    """The calendar year of a property's ``sale`` or ``purchase`` (#956 bite C).

    Exactly one of ``year`` (which a sweep can range) and ``date`` is declared.
    """
    return (event["year"] if event.get("year") is not None
            else int(event["date"][:4]))


def _owned_at_death(prop: Dict, terminal_year: Optional[int]) -> bool:
    """Whether the property is still owned in the terminal (death) year.

    It isn't when it is sold by then (#964): the money from the sale is already in
    the accounts. Nor when it is bought later (#760): the money for it is still
    there. ``terminal_year`` is None when the horizon doesn't date against the
    primary, and the property is then kept, never silently dropped (DP#32).
    """
    if terminal_year is None:
        return True
    sale, purchase = prop.get("sale"), prop.get("purchase")
    sold = sale is not None and _dated_year(sale) <= terminal_year
    bought_later = purchase is not None and _dated_year(purchase) > terminal_year
    return not sold and not bought_later


def _annual_amortization_schedule(principal: float, annual_rate: float,
                                 amortization_years: float,
                                 origination_year: int,
                                 projection_years: int,
                                 monthly: Optional[float] = None) -> List[Dict[str, float]]:
    """Issue #967: a mid-horizon mortgage's ANNUAL amortization schedule,
    one entry per calendar year from ``origination_year`` to the payoff year
    (or the projection horizon, whichever comes first).

    A pure function (DP#3) of the originated principal, the declared rate,
    the amortization term, and the origination year -- it reads no simulation
    state, so the schedule the servicing rule amortizes against and the
    interest the rental deduction claims are ONE spelling (DP#9), never two
    computations that could drift. It reuses the standard annuity formula
    (``countries.canada.rate_model.monthly_payment`` -- the SAME function the
    year-0 principal mortgage's schedule is built from), so this does NOT
    write a new amortization engine; it builds a per-property annual slice
    from the existing one.

    Each entry: ``{year, opening_balance, interest, deductible_interest, principal,
    payment, end_balance}``. ``interest`` is ``opening_balance * annual_rate`` (the
    annual interest charged on the outstanding balance -- the figure the
    rental deduction claims under s.20(1)(c)). ``principal`` is
    ``payment - interest``. In the payoff year the remaining balance is
    closed exactly (``payment = opening_balance + interest``) so no residual
    lingers past the term, mirroring ``apply_consumer_loans``'s final-year
    close. A 0% rate amortizes straight-line (principal / term), the same
    degenerate path ``monthly_payment`` takes. The schedule stops at the
    payoff year (``end_balance <= 0``); entries past it are NOT emitted, so a
    mortgage that pays off before the horizon contributes nothing after.

    ``monthly`` is the payment a loan already owed declares (#661). It replaces the
    annuity, and the loan then ends when it is repaid, not at the end of the term.
    """
    from countries.canada.rate_model import monthly_payment
    schedule: List[Dict[str, float]] = []
    if principal <= 0 or amortization_years <= 0:
        return schedule
    declared_payment = monthly is not None
    if not declared_payment:
        monthly = monthly_payment(principal, annual_rate, amortization_years)
    annual_payment = monthly * 12.0
    balance = principal
    # A mortgage cannot outlive its amortization term: count the payoff year
    # from the term (the same term-starts-at-origination convention
    # apply_consumer_loans uses), capped at the projection horizon so a long
    # term does not build entries past the run.
    term_years = int(amortization_years) if amortization_years == int(amortization_years) else None
    for i in range(projection_years):
        year = origination_year + i
        if balance <= 1e-9:
            break
        interest = balance * annual_rate
        # The final year of the declared term: close the loan exactly.
        if not declared_payment and term_years is not None and i + 1 >= term_years:
            payment = balance + interest
        else:
            payment = min(annual_payment, balance + interest)
        principal_paid = payment - interest
        end_balance = max(0.0, balance - principal_paid)
        schedule.append({
            'year': year,
            'opening_balance': balance,
            'interest': interest,
            'deductible_interest': interest,
            'principal': principal_paid,
            'payment': payment,
            'end_balance': end_balance,
        })
        balance = end_balance
    return schedule


def _line_schedule(line: Dict, share: float, start_year: int,
                   projection_years: int) -> List[Dict[str, float]]:
    """A drawn line of credit, year by year, at the borrowers' ``share`` (#656).

    Its interest is paid. With ``capitalize_interest`` it is added to the balance while
    the limit leaves room, and only the rest is paid. Nothing else is repaid: the sale or
    the estate repays the balance.
    """
    schedule: List[Dict[str, float]] = []
    balance, limit = line["balance"]["amount"] * share, line["limit"] * share
    for year in range(start_year, start_year + projection_years):
        interest = balance * line["rate"]
        added = min(interest, limit - balance) if line["capitalize_interest"] else 0.0
        schedule.append({
            "year": year,
            "opening_balance": balance,
            "interest": interest,
            "deductible_interest": interest * line["deductibility"]["investment_portion"],
            "principal": -added,
            "payment": interest - added,
            "end_balance": balance + added,
        })
        balance += added
    return schedule


def _check_the_line_on(doc: Dict, prop: Dict) -> None:
    """The limits of a line on this property are the ones of a line on the home (#656)."""
    line = _find_liability(doc, "heloc", prop["id"])
    if line is None:
        return
    mortgages = sum(debt["balance"]["amount"] for debt in doc["liabilities"]
                    if debt["kind"] == "mortgage" and debt.get("collateral") == prop["id"])
    refuse_debt_above_the_charge(
        prop, mortgages, line, _find_liability(doc, "line_of_credit", prop["id"]))
    refuse_an_unusable_line(line)
    if (line["balance"]["amount"] > 0 and prop.get("rental") is None
            and line["deductibility"]["investment_portion"] > 0):
        raise ContractAdaptationError(
            f"The line of credit {line['id']!r} is secured by {prop['id']!r}, which earns "
            f"no rent, and its `investment_portion` is "
            f"{line['deductibility']['investment_portion']:g}. The model deducts the "
            f"interest of a property's line from its rent only, so it would leave out a "
            f"deduction (elecnix/lifedraft#851). Set `investment_portion` to 0 and "
            f"`personal_portion` to 1 to go on without that deduction.")


def _opening_loan(doc: Dict, prop: Dict, couple: List[str], start_year: int,
                  projection_years: int) -> Optional[Dict[str, Any]]:
    """What the couple already owes on a rental or a cottage (#661, #656).

    Its share of the loan is the borrowers', not the property's owners'. The mortgages
    and the line of credit on the property are added together, year by year. The
    payments are the declared ones. ``None`` when nothing is owed. ``renewed_from`` is
    the first year in which one of the mortgages is renewed while it is still owed.
    """
    amount, by_year, renewals = 0.0, {}, []
    for debt in doc.get("liabilities", []):
        if (debt["kind"] not in ("mortgage", "heloc") or debt["balance"]["amount"] <= 0
                or debt.get("collateral") != prop["id"]):
            continue
        if prop.get("purchase") is not None:
            raise ContractAdaptationError(
                f"The {_NAMES[debt['kind']]} {debt['id']!r} is already owed on "
                f"{prop['id']!r}, which is bought later. If the property is already owned, remove its `purchase`. "
                f"Otherwise, move the loan to `purchase.financing`.")
        if prop["kind"] == "rental" and _owner_shares(debt["owner"]) != _owner_shares(prop["owner"]):
            raise ContractAdaptationError(
                f"The {_NAMES[debt['kind']]} {debt['id']!r} on the rental "
                f"{prop['id']!r} isn't owed by the property's owners in the same shares. Its interest lowers a "
                f"borrower's tax on the rent, and the model can't tell whose. Give both "
                f"the same `owner`.")
        share = share_of(couple, debt["owner"])
        balance = debt["balance"]["amount"]
        amount += balance * share
        if debt["kind"] == "heloc":
            schedule = _line_schedule(debt, share, start_year, projection_years)
        else:
            monthly = debt["amortization"]["payment_monthly"]
            if 12 * monthly <= balance * debt["rate"]:
                raise ContractAdaptationError(
                    f"The mortgage {debt['id']!r} is never repaid: its payments of "
                    f"{12 * monthly:,.0f} a year don't cover its interest of "
                    f"{balance * debt['rate']:,.0f}. Correct its balance, rate or payment.")
            schedule = _annual_amortization_schedule(
                balance * share, debt["rate"], debt["amortization"]["years"],
                start_year, projection_years, monthly=monthly * share)
            renewal = max(start_year, int(debt["renewal_date"][:4]))
            renewals += [renewal for year in schedule if year["year"] == renewal]
        for year in schedule:
            total = by_year.setdefault(year["year"], dict.fromkeys(year, 0.0))
            total.update({name: total[name] + figure for name, figure in year.items()
                          if name != "year"}, year=year["year"])
    if amount <= 0:
        return None
    loan = {"mortgage_amount": amount, "origination_year": start_year,
            "schedule": [by_year[year] for year in sorted(by_year)]}
    if renewals:
        loan["renewed_from"] = min(renewals)
    return loan


def _refuse_a_loan_on_someone_elses_property(doc: Dict, prop: Dict,
                                             couple: List[str]) -> None:
    """The couple's debt would disappear with a property that isn't theirs (#661)."""
    for debt in doc.get("liabilities", []):
        if (debt["kind"] in ("mortgage", "heloc") and debt["balance"]["amount"] > 0
                and debt.get("collateral") == prop["id"]
                and share_of(couple, debt["owner"]) > 0):
            raise ContractAdaptationError(
                f"{debt['id']!r} is owed by the couple and secured by {prop['id']!r}, "
                f"which belongs to someone else. If the couple really pays it, declare it "
                f"as a `personal_loan` with no `collateral`, with its rate and its "
                f"`amortization`. Otherwise, correct the `owner` of the debt or of the "
                f"property.")


def _map_owned_properties(doc: Dict, primary_id: str,
                          spouse_id: Optional[str],
                          projection_years: int = 0, *, start_year: int,
                          family_pre_window: Optional[int] = None) -> List[Dict[str, Any]]:
    """Every NON-principal real property the couple owns, as a first-class
    ``{id, kind, value_share}`` list for the ANNUAL balance sheet (issue #692,
    epic #690 bite 1).

    Before this seam the annual side (``prop_cfg`` -> ``house_value``) read
    exactly ONE ``kind="principal"`` residence; a declared cottage or rental
    the couple also owned was dropped from ``SimState`` and so from every
    annual metric (net worth / ``total_assets``), surfacing only at the
    terminal estate (``_map_estate`` already values + taxes it there). This
    carries each such property forward so the household's stated real estate
    is on the annual balance sheet, not silently truncated to the first match
    (DP#32 -- absence must be explicit, not a favourable understatement).

    The principal residence is EXCLUDED here on purpose: its value already
    reaches the annual side via ``prop_cfg`` (LTV / charge math) and is not
    what #692 reports dropped. Counting it here too would double it.

    Each entry holds the couple's share of the value. A mortgage already owed on the
    property is a debt of its own, ``opening_loan``, repaid every year (#661).
    """
    couple = [pid for pid in (primary_id, spouse_id) if pid is not None]
    principal = _find_property(doc, "principal")
    owned: List[Dict[str, Any]] = []
    for prop in doc.get("properties", []):
        if principal is not None and prop["id"] == principal["id"]:
            continue
        shares = _owner_shares(prop["owner"])
        couple_share = sum(frac for pid, frac in shares.items() if pid in couple)
        if couple_share <= 0:
            # Someone else's property, such as the grandparents' cottage.
            _refuse_a_loan_on_someone_elses_property(doc, prop, couple)
            continue
        _check_the_line_on(doc, prop)
        opening_loan = _opening_loan(doc, prop, couple, start_year, projection_years)
        purchase = prop.get("purchase")
        financing = (purchase.get("financing")
                     if purchase is not None else None)
        # Issue #1011: `funding_options` is the SWEEP form of `financing` --
        # the optimizer enumerates and ranks candidate funding methods for this
        # purchase rather than funding it one fixed way. The schema makes
        # `financing` and `funding_options` mutually exclusive (a purchase is
        # either funded one fixed way or swept, never both), so when
        # `funding_options` is declared `financing` is None. Read here ONLY to
        # carry it onto the annual-side entry for the discovery/exploration to
        # enumerate; it is NOT a financing input itself (the engine never
        # services a `funding_options` list -- it services the `financing`
        # block the overlay materializes per chosen option). Absent => no
        # funding sweep, byte-identical to #967/#696 (DP#32).
        funding_options = (purchase.get("funding_options")
                           if purchase is not None else None)
        financed_principal = 0.0
        if financing is not None:
            financed_principal = financing["mortgage_amount"]
            if financed_principal > prop["value"]["amount"]:
                raise ContractAdaptationError(
                    f"Property {prop['id']!r} is bought for "
                    f"{prop['value']['amount']:,.0f} with a mortgage of "
                    f"{financed_principal:,.0f}. A purchase can't borrow more than "
                    f"the price. Lower the mortgage_amount.")
        entry: Dict[str, Any] = {
            "id": prop["id"],
            "kind": prop["kind"],
        }
        if any(liab["kind"] == "line_of_credit" and liab.get("collateral") == prop["id"]
               for liab in doc.get("liabilities", [])):
            entry["secures_credit_line"] = True
        line = _find_liability(doc, "heloc", prop["id"])
        if line is not None:
            entry["line_has_room"] = line["limit"] > line["balance"]["amount"]
            entry["line_is_drawn"] = line["balance"]["amount"] > 0
        if opening_loan is not None:
            entry["opening_loan"] = opening_loan
        # The couple's share of the value and of the cost, and how much of it belongs
        # to the first adult. The equity, the sale, the yearly costs and the estate all
        # read them (#760).
        #
        # `acb` is a bare number or null. A null means "no gain yet": a property
        # bought at its value has a cost equal to its value, never 0 (DP#32). The
        # estate refuses it for a property still owned at the end.
        appreciation_rate = prop.get("appreciation_rate")
        sale = prop.get("sale")
        carrying_costs = prop.get("carrying_costs")
        cc_fraction = (carrying_costs.get("fraction_of_value")
                       if carrying_costs is not None else None)
        entry["value_share"] = prop["value"]["amount"] * couple_share
        acb = prop.get("acb")
        entry["acb_share"] = (entry["value_share"] if acb is None
                              else acb * couple_share)
        entry["primary_fraction"] = shares.get(primary_id, 0.0) / couple_share
        if appreciation_rate is not None:
            entry["appreciation_rate"] = appreciation_rate
        # Issue #1010 (epic #956): a property's RECURRING carrying costs
        # (property tax, maintenance, insurance) charged each year over the
        # ownership window through the solvency waterfall. The flat
        # `annual_amount` is taken at the couple's ownership share (mirroring
        # `purchase.closing_costs` and `sale.selling_costs`); `fraction_of_value`
        # is carried RAW and applied to the couple-share gross value in the fold
        # (value_share already embeds the couple share, so the fraction needs no
        # extra scaling). Both components are read with explicit `is not None`
        # tests -- never `cc.get(k) or 0` (DP#32: a real $0 / 0.0 is a legitimate
        # zero, not an unknown). Emitted ONLY when `carrying_costs` is declared
        # and at least one component is non-null, so an absent block (and a
        # declared `{}`) round-trips byte-identical to today -- the property is
        # free to carry, exactly as before (DP#32). Forbidden on the principal
        # residence by the schema (its costs live in annual_living_costs), so a
        # non-null block never reaches here for kind=principal.
        if carrying_costs is not None:
            cc_amount = carrying_costs.get("annual_amount")
            cc_entry: Dict[str, Any] = {}
            if cc_amount is not None:
                cc_entry["annual_amount"] = cc_amount * couple_share
            if cc_fraction is not None:
                cc_entry["fraction_of_value"] = cc_fraction
            if cc_entry:
                entry["carrying_costs"] = cc_entry
        # Issue #696 (epic #690 bite 5): a dated MID-HORIZON PURCHASE. When
        # declared, the property is BOUGHT on `purchase.date` rather than held
        # from year 0: it contributes no equity/rent/CCA before that calendar
        # year, and in the purchase year the household funds the down payment
        # (value less the mortgage originated against it, at the couple's
        # share) plus the couple's share of `closing_costs` out of
        # cash (simulation._prologue / _property_equity_for_year). The calendar
        # year is derived from the date exactly as a cash_flow's is
        # (int(date[:4]), see the cash_flows map). Emitted only when `purchase`
        # is present, so every property held from year 0 round-trips
        # byte-identically to #692 (DP#32).
        purchase = prop.get("purchase")
        if purchase is not None:
            # Issue #956 bite C: the calendar year is read from a declared
            # numeric `year` leaf when present (a sweepable alternative to
            # `date`, ranged via sensitivity.sweeps), and derived from `date`
            # otherwise (int(date[:4]), the same spelling a cash_flow uses). An
            # explicit `is not None` test -- never `purchase.get("year") or
            # int(...)` (DP#32: `0` would be unrepresentable, and a year of 0
            # is a real value the schema permits). Exactly one of `year`/`date`
            # is guaranteed present by the schema's oneOf.
            pyear = (purchase["year"] if purchase.get("year") is not None
                     else int(purchase["date"][:4]))
            if pyear < start_year:
                raise ImpossibleDatesError(
                    f"Property {prop['id']!r} is bought in {pyear}, but the projection "
                    f"starts in {start_year}, so nothing would pay for it. If it is "
                    f"already owned, remove `purchase`, keep its value and what it cost "
                    f"(`acb`), and add the loan still owed to `liabilities`, with "
                    f"{prop['id']!r} as its collateral. Otherwise, correct the date.")
            entry["purchase"] = {
                "year": pyear,
                "closing_costs": purchase["closing_costs"] * couple_share,
            }
            # Issue #967: a MORTGAGE originated against this property at the
            # purchase year. When `purchase.financing` is declared, the
            # property is equity-financed only for the DOWN PAYMENT (value -
            # mortgage_amount, couple share);
            # the mortgage funds the rest, originates as a serviced secured
            # liability in `pyear`, and its interest is deductible when the
            # property is a rental (ITA s.20(1)(c)) and NON-deductible for a
            # recreational/personal property. The deductibility follows the
            # property's `kind` -- a cottage (kind=recreational) has no
            # `rental` block, so its mortgage interest never reaches the
            # rental deduction fold, by construction. Carried on the entry's
            # `purchase` block (mirroring how the year/closing_costs ride
            # there) so the fold's servicing rule can find it. The principal
            # is taken at the couple's share. Emitted only when `financing` is
            # present, so an equity-financed purchase round-trips byte-
            # identical to #696 (DP#32). `owner_roles` is the couple's
            # owner->role split (mirroring the rental/sale mapping) so the
            # servicing + deduction can apportion to each taxed member.
            if financing is not None:
                owner_roles = {
                    role: shares.get(pid, 0.0)
                    for role, pid in (("primary", primary_id),
                                      ("spouse", spouse_id))
                    if pid is not None and shares.get(pid, 0.0) > 0
                }
                financed_principal_share = financing["mortgage_amount"] * couple_share
                # Issue #967: precompute the mortgage's ANNUAL amortization
                # schedule from origination to payoff (or the horizon), so the
                # servicing rule, the rental interest deduction, and the
                # balance-sheet total_debt all read ONE schedule (DP#9 -- one
                # spelling, never three computations that could drift). The
                # schedule covers `projection_years` from `pyear`; a mortgage
                # whose term outlives the horizon is capped at the horizon (the
                # fold never reaches past it, so an unserviced trailing slice
                # would be dead data). Built by the pure `_annual_amortization_
                # schedule` helper, which reuses the standard annuity formula
                # (monthly_payment) -- NOT a new amortization engine.
                schedule = _annual_amortization_schedule(
                    financed_principal_share, financing["rate"],
                    financing["amortization_years"], pyear,
                    projection_years)
                entry["purchase"]["financing"] = {
                    "mortgage_amount": financed_principal_share,
                    "rate": financing["rate"],
                    "rate_type": financing["rate_type"],
                    "amortization_years": financing["amortization_years"],
                    "origination_year": pyear,
                    "deductible": prop["kind"] == "rental",
                    "owner_roles": owner_roles,
                    "schedule": schedule,
                }
            # Issue #1011: carry the declared `funding_options` (the SWEEP form
            # of `financing`) onto the annual-side purchase block, plus the
            # `funding_recompute` inputs the per-option overlay needs to
            # materialize a `financing` block for any chosen candidate WITHOUT
            # re-deriving the owner structure / kind / horizon here a second
            # time. `value_share` gives the loan of each option;
            # `owner_roles`/`deductible`/`projection_years` let it rebuild the
            # financing block identically to how the fixed-`financing` branch
            # above builds it (DP#9: the schedule itself comes from the SAME pure
            # `_annual_amortization_schedule` helper, never a second spelling).
            # Emitted only when
            # `funding_options` is declared, so a property with neither
            # `financing` nor `funding_options` round-trips byte-identical to
            # #967/#696 (DP#32). The engine never reads `funding_options` or
            # `funding_recompute` itself -- they are sweep metadata consumed
            # only by scenario_discovery / explore('property_funding', ...)
            # (DP#18: a write that reaches a real reader).
            if funding_options is not None:
                owner_roles = {
                    role: shares.get(pid, 0.0)
                    for role, pid in (("primary", primary_id),
                                      ("spouse", spouse_id))
                    if pid is not None and shares.get(pid, 0.0) > 0
                }
                entry["purchase"]["funding_options"] = [
                    dict(opt) for opt in funding_options]
                entry["purchase"]["funding_recompute"] = {
                    "owner_roles": owner_roles,
                    "deductible": prop["kind"] == "rental",
                    "projection_years": projection_years,
                }
        # Issue #956 bite B: a dated mid-horizon voluntary SALE -- the
        # symmetric inverse of the #696 purchase above. When declared, the
        # property LEAVES the balance sheet in the calendar year of `sale.date`
        # (its equity gates to zero from that year on, see
        # `_property_equity_for_year`), and the tax + proceeds layer built on
        # top of this bite invests the net proceeds (value_share less
        # the balance owed, selling_costs, and disposition tax) into the
        # portfolio. The calendar year is derived from the date exactly as a
        # cash_flow's is (int(date[:4]), mirroring the purchase mapping).
        # `selling_costs` is read explicitly -- never `sc or 0.0` (DP#32 forbids
        # `x or DEFAULT`): a null `selling_costs` is a real $0 in disposition
        # costs, distinct from a sale that has not been priced. The schema
        # declares it `money | null` (a bare number, the same shape as
        # `closing_costs` above), so it is read directly, not as an {amount}
        # object. Emitted only when `sale` is present, so a property held to the
        # horizon round-trips byte-identical to #692/#696 (DP#32).
        #
        # The tax + proceeds layer (this bite's sale-core) prices the
        # disposition gain per OWNER: Canada has no joint filing, so each
        # spouse reports their share of the gain on their OWN return and it
        # bands against THAT spouse's taxable income (the same per-owner split
        # the rental `owner_roles` field below drives for net rental income).
        # The gain inputs above (value_share / acb_share) are
        # the COUPLE'S aggregate share; the per-owner split is carried here as
        # `owner_roles` (mirroring the rental mapping's spelling exactly) so
        # the disposition rule can apportion the gain to each owner without
        # re-deriving the owner structure from the contract (the mapped entry
        # carries no `owner` field). Each role's fraction is its declared %
        # of the property (a couple owning a cottage 50/50 -> {'primary': 0.5,
        # 'spouse': 0.5}); the fractions sum to couple_share, so weighting the
        # couple-share gain by role_frac/couple_share recovers each owner's
        # share of the gain. Emitted only when `sale` is present, so a property
        # held to the horizon round-trips byte-identically to #692/#696 (DP#32).
        if sale is not None:
            sc = sale.get("selling_costs")
            selling_costs = (sc if sc is not None else 0.0) * couple_share
            # Issue #956 bite C: the sale calendar year is read from a declared
            # numeric `year` leaf when present (a sweepable alternative to
            # `date`), and derived from `date` otherwise (int(date[:4]),
            # mirroring the purchase mapping above). An explicit `is not None`
            # test -- never `sale.get("year") or int(...)` (DP#32). Exactly one
            # of `year`/`date` is guaranteed present by the schema's oneOf.
            syear = (sale["year"] if sale.get("year") is not None
                     else int(sale["date"][:4]))
            owner_roles = {
                role: shares.get(pid, 0.0)
                for role, pid in (("primary", primary_id), ("spouse", spouse_id))
                if pid is not None and shares.get(pid, 0.0) > 0
            }
            # Issue #956 bite B (sale-core): carry the property's PRE designation
            # periods so the disposition rule can apportion the gain (ITA
            # s.40(2)(b)) -- a property designated as a principal residence for
            # some years shelters the gain apportioned to those years. The
            # periods are carried RAW (the same shape `designated_years` reads);
            # the rule resolves them to the designated-year SET capped at the
            # sale year (a property sold mid-horizon cannot designate years
            # after its sale). A property with no designation carries [] -- the
            # rule's `taxable_gain_fraction(0, ...) == 1.0` (fully taxable).
            pyear = entry.get("purchase", {}).get("year")
            if syear < start_year or (pyear is not None and syear < pyear):
                before = (f"the projection starts in {start_year}"
                          if syear < start_year else f"it is bought in {pyear}")
                raise ImpossibleDatesError(
                    f"Property {prop['id']!r} is sold in {syear}, but {before}. "
                    f"If it is already sold, remove it with its debts and add the "
                    f"money received to the accounts. Otherwise, correct the date."
                )
            entry["sale"] = {
                "year": syear,
                "selling_costs": selling_costs,
                "owner_roles": owner_roles,
                "designated_principal_residence_years":
                    prop.get("designated_principal_residence_years", []),
            }
            # Issue #969: carry the family-level PRE window onto the sale so
            # the disposition rule prices the gain against the FAMILY
            # denominator (ITA s.40(2)(b)), not this property's own span in
            # isolation (the single-property approximation that over-shelters
            # a second property's gain). Carried ONLY when a genuine family
            # contest exists (>=2 properties with designations); absent is the
            # byte-identical legacy sentinel -- a single-property household
            # falls back to its own window, unchanged (DP#32).
            if family_pre_window is not None:
                entry["sale"]["family_pre_window"] = family_pre_window
        # Issue #693 (epic #690 bite 2): a rental property produces NET RENTAL
        # INCOME (gross rent - operating expenses, ITA/CRA T776) taxable at the
        # owner's marginal rate, and the mortgage interest on it is DEDUCTIBLE
        # (ITA s.20(1)(c)) because the property earns income. Carry the declared
        # T776 facts, the yearly schedule of its mortgage, and the couple's
        # OWNER->ROLE split so the fold can attribute the income/deduction to each
        # taxed member. `rental` is emitted only
        # for a kind=rental property that actually declares `rental` facts;
        # absent otherwise, so a cottage (kind=recreational) carries equity only
        # and every non-rental household round-trips byte-identically (DP#32).
        rental = prop.get("rental")
        if prop["kind"] == "rental" and rental is not None:
            owner_roles = {
                role: shares.get(pid, 0.0)
                for role, pid in (("primary", primary_id), ("spouse", spouse_id))
                if pid is not None and shares.get(pid, 0.0) > 0
            }
            entry["rental"] = {
                "gross_rent_annual": rental["gross_rent_annual"],
                "expenses_annual": rental["expenses_annual"],
                "owner_roles": owner_roles,
            }
            # The interest of each year is deductible (ITA s.20(1)(c)). It comes from
            # the schedule of the mortgage taken out for the purchase (#967), or of
            # the one already owed (#661). A cottage has no ``rental`` block, so its
            # interest is never deducted.
            loan = (opening_loan if purchase is None else
                    entry["purchase"].get("financing"))
            if loan is not None:
                entry["rental"]["financing_schedule"] = loan["schedule"]
            # Issue #694 (epic #690 bite 3): an optional Capital Cost Allowance
            # election. When declared, the fold depreciates the building against
            # rental income each year (lowering taxable income, tracking the
            # UCC) and RECAPTURES the previously-claimed CCA as ordinary income
            # at the estate's deemed disposition (ITA s.13(1)). Carried through
            # as declared -- a rental the couple owns whole, so the capital
            # cost / UCC are the couple's depreciable figures. The estate caps the
            # recapture at the property's value at death (#761). Emitted
            # only when `cca` is present, so a rental without a CCA election
            # round-trips byte-identically to #693 (DP#32).
            cca = rental.get("cca")
            if cca is not None:
                entry["rental"]["cca"] = {
                    "rate": cca["rate"],
                    "capital_cost": cca["capital_cost"],
                    "opening_ucc": cca["opening_ucc"],
                }
            # Issue #697 (epic #690 bite 6): a SHORT-TERM rental (Airbnb-style)
            # is a legally and fiscally different animal. When `short_term` is
            # declared, the Canada jurisdiction module rules on its LEGALITY
            # (countries/canada/short_term_rental) and REFUSES to map any income
            # for an STR in a banned borough or without a CITQ registration --
            # a loud refusal at load, never a silent "assume legal" (DP#25: the
            # rule lives in the jurisdiction module, this adapter only invokes
            # it; DP#32: absence of confirmed legality fails, it is not guessed).
            # A PERMITTED STR carries its business-income classification (ITA s.9,
            # not passive T776 property income) and the GST/HST small-supplier
            # flag ($30k, ETA s.148) so the fold can surface them; its net income
            # still rides the SAME s.20(1)(c)/T776 net-income fold as a long-term
            # rental (business income is ordinary income too, DP#9). Emitted only
            # when `short_term` is present, so a plain rental round-trips
            # byte-identically to #693 (DP#32).
            short_term = rental.get("short_term")
            if short_term is not None:
                from countries.canada.short_term_rental import (
                    classify_str_income, require_str_permitted)
                require_str_permitted(
                    short_term["jurisdiction"], short_term["citq_registered"])
                effect = classify_str_income(
                    rental["gross_rent_annual"], rental["expenses_annual"], 0.0)
                entry["rental"]["short_term"] = {
                    "jurisdiction": short_term["jurisdiction"],
                    "citq_registered": short_term["citq_registered"],
                    "income_type": effect.income_type,
                    "gst_hst_registration_required":
                        effect.gst_hst_registration_required,
                }
        owned.append(entry)
    return owned
