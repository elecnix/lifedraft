"""Issue #525 (DP#10/#26): the credits a real return carries, priced by the
engine's OWN credit rules.

A real return carries credits the model could not see. The engine computes the
credits it has rules for -- the basic personal amount, the abatement, the
refundable ones, tuition -- but a contract had no field for the credits a
taxpayer actually claims: medical expenses over the threshold, the solidarity
credit in Quebec, union and professional dues, the donation credit. So every
projection priced a taxpayer with no life beyond employment and overstated the
bill. The larger consequence is not the size of the bill: medical expenses and
the solidarity credit are exactly what changes a year's MARGINAL rate, so the
shape of a deduct-now-or-later decision could invert in the year a disability
happens.

This rule is the missing wiring. It reads each declared amount and hands it to
the rule the engine already has -- it writes NO tax formula of its own
(DP#9/#10):

    medical_expenses (gross) -> tax_calc.medical_expense_credit            (federal)
                             -> quebec_credits.quebec_medical_expense_credit (QC)
    donations        (gross) -> tax_calc.charitable_donation_credit            (federal)
                             -> quebec_credits.quebec_charitable_donation_credit (QC)
    solidarity       (credit) -> subtracted as the declared refundable amount

The first two produce NON-REFUNDABLE credits, so they are floored at the tax
otherwise owing: they can never make tax negative, and they are applied AFTER
the tuition credit that precedes this rule in ``RULE_ORDER`` (both rules reduce
the same ``tax_before``, so the floor is taken against what tuition left).
``solidarity`` is REFUNDABLE: Revenu Quebec pays it even when no tax is owing,
so it is subtracted WITHOUT a floor and the excess is cash the household
receives -- ``apply_solvency`` (next in the order) adds the whole reduction to
``available``, which is how a refund reaches the cash-flow identity.

## What the engine refuses, and why the refusal is the point

The issue is explicit that this point matters more than the list: **a contract
that declares a credit and sees no tax movement would be worse than one that
cannot declare it at all**, because the person would believe it was modelled.
So two declarations are refused at LOAD (``contract_people._credits_by_year``
and the child/additional-adult gates), never silently ignored:

    union_dues / professional_dues -- an employment DEDUCTION (ITA s.8(1)(i)),
        not a credit; the per-adult tax path has no employee-deduction input,
        so applying the amount would move no tax.
    a credits block on a CHILD (not taxed as an individual) or on an
        ADDITIONAL accumulating adult (taxed outside this rule's reach).

An unknown ``credits`` key is refused by the schema (``additionalProperties:
false``) and, defensively, by the mapper for a caller that skips validation.

## Disclosed approximations (stated, never hidden)

- The federal and Quebec medical-expense thresholds are a percentage of NET
  income; the fold carries only the member's TAXABLE income, so that is what
  this rule passes -- the SAME convention ``compute_non_refundable_credits``
  uses when its ``net_income`` argument is omitted (DP#9: one spelling, not
  two). Taxable income is at or below net income, so the modelled threshold is
  at or below the real one and the modelled credit is at most the real one:
  the projection's tax is a LOWER bound here, never overstated in the
  household's favour.
- The ``amt`` rule (dead last) prices its regular-tax comparison from
  ``compute_non_refundable_credits`` without these declared amounts, so a
  household that both declares credits and pays minimum tax is assessed on a
  regular tax that does not see them. Only a household near the AMT/IMR
  threshold is affected at all.
"""

from __future__ import annotations

from rule_registry import RuleContext, YearWorkingState, rule


def _quebec(province: str) -> bool:
    """Same province-code test the rest of the engine's Quebec gates use."""
    return province.lower() in ("quebec", "qc")


def _credits_for(member: dict, year: int) -> dict:
    """The credits this member declared for ``year``, or ``{}``.

    DP#32: absence is a real "nothing declared" (this rule is then a strict
    no-op for that member), never a silent zero standing in for a missing
    figure -- the mapper refuses a malformed block before it ever gets here.
    """
    by_year = member.get("credits_by_year")
    if by_year is None:
        return {}
    entry = by_year.get(year)
    return {} if entry is None else entry


def quebec_declared_credits(member: dict, taxable_income: float, family_income: float,
                            year: int, provider) -> tuple:
    """Quebec's credits on the amounts a member declared for ``year``: medical
    expenses, then gifts. Quebec's minimum tax counts them at different shares
    (issue #812), so they stay apart.

    The medical threshold is 3% of ``family_income``, the income of both adults: each
    one who claims fills in a Schedule B with the couple's income (issue #821). The rate
    on gifts goes by the member's own income."""
    from countries.canada.provinces.quebec.quebec_credits import (
        quebec_charitable_donation_credit,
        quebec_medical_expense_credit,
    )
    entry = _credits_for(member, year)
    medical = entry.get("medical_expenses")
    donations = entry.get("donations")
    # The QC credit converts the eligible amount at the year's lowest
    # (non-refundable) rate -- a year-versioned data field, not a
    # constant written here (DP#12/#20).
    return (
        quebec_medical_expense_credit(
            medical, family_income,
            provider.get_year_data(year, "canada", "quebec").qc_non_refundable_credit_rate,
            year, provider=provider) if medical else 0.0,
        quebec_charitable_donation_credit(
            donations, taxable_income, year, provider=provider) if donations else 0.0)


def _non_refundable_dollars(member: dict, taxable_income: float, family_income: float,
                            year: int, province: str, provider) -> float:
    """The federal + (Quebec) non-refundable credit on the declared GROSS
    amounts -- the engine's own pure credit functions, called, not re-derived.

    ``medical_expense_credit`` / ``charitable_donation_credit`` each apply
    their statutory threshold/rate structure from year-versioned data, so the
    gross amount the contract carries is all this function adds.
    """
    from countries.canada.tax_calc import (
        charitable_donation_credit,
        medical_expense_credit,
    )

    entry = _credits_for(member, year)
    medical = entry.get("medical_expenses")
    donations = entry.get("donations")
    total = 0.0
    if medical:
        total += medical_expense_credit(
            medical, taxable_income, year, provider=provider)
    if donations:
        total += charitable_donation_credit(
            donations, taxable_income, year, provider=provider)

    if _quebec(province):
        for credit in quebec_declared_credits(
                member, taxable_income, family_income, year, provider):
            total += credit
    return total


def _refundable_dollars(entry: dict) -> float:
    """The declared REFUNDABLE credit (Quebec solidarity).

    A declared credit amount is a fact the return carries, so it is used as-is
    (no formula is re-implemented here). The engine's income-derived
    ``quebec_solidarity_credit`` models the same program but is NOT also
    applied -- that would double-count the family's one amount.
    """
    amount = entry.get("solidarity")
    return 0.0 if amount is None else float(amount)


def _reduction_for(tax_before: float, tuition_applied: float, member: dict, entry: dict,
                   taxable_income: float, family_income: float, year: int,
                   province: str, provider) -> float:
    """The tax reduction one member's declared credits produce this year.

    Non-refundable portions are floored at the tax the tuition rule left
    (``tax_before - tuition_applied``); the refundable portion is not floored
    because a refundable credit is payable even with no tax owing.
    """
    if not entry:
        return 0.0
    remaining_tax = max(0.0, tax_before - tuition_applied)
    non_refundable_applied = min(
        _non_refundable_dollars(
            member, taxable_income, family_income, year, province, provider),
        remaining_tax,
    )
    return non_refundable_applied + _refundable_dollars(entry)


@rule('credits')
def apply_credits(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Issue #525: apply the credits each taxed member declared, using the
    engine's own credit rules.

    Runs immediately after ``tuition_credit`` and immediately before
    ``solvency`` (its sole consumer): it depends only on the prologue-passed
    per-adult taxable income and pre-credit tax, the member data and the tax
    provider -- nothing any account rule writes -- and ``apply_solvency`` reads
    the reduction it writes to ``ws`` so the cash-flow identity counts the
    POST-credit after-tax income.

    A household that declares no ``credits`` block (the golden fixture and
    every pre-#525 document) is a strict no-op: every member's entry is ``{}``,
    the reduction is 0.0, the two ``ws`` outputs stay at their seeded 0.0, and
    the golden invariant is unchanged by construction (DP#32).

    Returns True when any declared credit actually reduced a member's tax.
    """
    config = ctx.config
    # DP#9: the role->member lookup is ``SimulationConfig``'s own seam, not a
    # fourth hand-rolled scan across the rule modules.
    primary = config.member_by_role("primary", {})
    spouse = config.member_by_role("spouse", {})

    year = ctx.calendar_year
    province = config.province
    provider = config.tax_schedule.provider

    primary_entry = _credits_for(primary, year)
    spouse_entry = _credits_for(spouse, year)
    if not primary_entry and not spouse_entry:
        return False

    family_income = ctx.primary_taxable_income + ctx.spouse_taxable_income
    primary_reduction = _reduction_for(
        ctx.primary_tax_before + ws.qc_expense_limit_tax_primary,
        ws.tuition_credit_applied_primary,
        primary, primary_entry, ctx.primary_taxable_income, family_income,
        year, province, provider)
    spouse_reduction = _reduction_for(
        ctx.spouse_tax_before + ws.qc_expense_limit_tax_spouse,
        ws.tuition_credit_applied_spouse,
        spouse, spouse_entry, ctx.spouse_taxable_income, family_income,
        year, province, provider)

    ws.credits_applied_primary = primary_reduction
    ws.credits_applied_spouse = spouse_reduction
    return primary_reduction > 0.0 or spouse_reduction > 0.0
