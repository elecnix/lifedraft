"""Closed-term mortgage prepayment privileges and excess-prepayment penalties.

Issue #113. A Canadian closed mortgage grants a penalty-free annual lump-sum
privilege -- typically a percentage of the ORIGINAL principal -- and often a
per-payment increase privilege. Principal above those allowances is charged
the contract's declared penalty: three months' interest or the interest-rate
differential (IRD).

This module is the ONE spelling of the free/penalized split and the penalty
(DP#9/DP#10). ``rate_model.amortization_schedule`` calls it for monthly extra
principal and dated lump sums, so a later prepayment can use that year's
remaining allowance instead of each declaration being priced in isolation.

The declared terms are data, never inferred (DP#2/DP#32):
  - ``original_principal`` is explicit because the annual allowance is a
    percentage of it, not of the declining balance;
  - a three-months penalty says whether it is priced at the contract rate or
    the lender's standard variable rate, and the latter rate is supplied;
  - an IRD penalty supplies the comparison rate;
  - a rate the chosen mode does not use is refused rather than silently ignored.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

from countries.canada.ird_penalty import (
    compute_ird_penalty,
    compute_months_interest,
)

PENALTY_MODES = ("three_months_interest", "ird")
PENALTY_RATE_BASES = ("contract", "standard_variable")


@dataclass(frozen=True)
class PrepaymentPrivileges:
    """One mortgage's declared prepayment privileges and penalty terms."""

    original_principal: float
    annual_lump_sum_pct: float
    payment_increase_multiplier: float
    penalty_mode: str
    contract_rate: float
    remaining_term_months: int
    penalty_months_interest: Optional[float] = None
    penalty_rate_basis: Optional[str] = None
    standard_variable_rate: Optional[float] = None
    ird_comparison_rate: Optional[float] = None

    def __post_init__(self) -> None:
        if self.original_principal <= 0:
            raise ValueError(
                "prepayment_privileges.original_principal must be > 0: the "
                "annual allowance is a percentage OF it")
        if not 0.0 <= self.annual_lump_sum_pct <= 1.0:
            raise ValueError(
                "prepayment_privileges.annual_lump_sum_pct must be a fraction "
                "in [0, 1] (0.10 = 10% of original principal per year)")
        if self.payment_increase_multiplier < 0:
            raise ValueError(
                "prepayment_privileges.payment_increase_multiplier cannot be "
                "negative (a lender grants room, it never charges for paying less)")
        if self.remaining_term_months < 0:
            raise ValueError(
                "prepayment_privileges.remaining_term_months cannot be negative")
        if not 0.0 <= self.contract_rate <= 1.0:
            raise ValueError(
                "prepayment_privileges contract_rate must be a fraction in "
                "[0, 1] (0.06, not 6.0); it prices the declared penalty")
        if self.penalty_mode not in PENALTY_MODES:
            raise ValueError(
                f"prepayment_privileges.penalty_mode must be one of "
                f"{PENALTY_MODES}, got {self.penalty_mode!r}")
        if self.penalty_mode == "three_months_interest":
            if self.penalty_months_interest is None or self.penalty_months_interest <= 0:
                raise ValueError(
                    "prepayment_privileges.penalty_months_interest must be > 0 "
                    "for penalty_mode='three_months_interest'")
            if self.penalty_rate_basis not in PENALTY_RATE_BASES:
                raise ValueError(
                    f"prepayment_privileges.penalty_rate_basis must be one of "
                    f"{PENALTY_RATE_BASES} for penalty_mode="
                    f"'three_months_interest', got {self.penalty_rate_basis!r}")
            if self.penalty_rate_basis == "standard_variable":
                if self.standard_variable_rate is None:
                    raise ValueError(
                        "prepayment_privileges.standard_variable_rate is "
                        "required when penalty_rate_basis='standard_variable': "
                        "the lender prices the penalty at its standard rate, "
                        "never at the borrower's discounted contract rate")
                if not 0.0 <= self.standard_variable_rate <= 1.0:
                    raise ValueError(
                        "prepayment_privileges.standard_variable_rate must be "
                        "a fraction in [0, 1]")
            elif self.standard_variable_rate is not None:
                raise ValueError(
                    "prepayment_privileges.standard_variable_rate is only "
                    "valid when penalty_rate_basis='standard_variable'")
            if self.ird_comparison_rate is not None:
                raise ValueError(
                    "prepayment_privileges.ird_comparison_rate is only valid "
                    "when penalty_mode='ird'")
        else:
            if self.ird_comparison_rate is None:
                raise ValueError(
                    "prepayment_privileges.ird_comparison_rate is required "
                    "when penalty_mode='ird'")
            if not 0.0 <= self.ird_comparison_rate <= 1.0:
                raise ValueError(
                    "prepayment_privileges.ird_comparison_rate must be a "
                    "fraction in [0, 1]")
            if (self.penalty_months_interest is not None
                    or self.penalty_rate_basis is not None
                    or self.standard_variable_rate is not None):
                raise ValueError(
                    "prepayment_privileges three-months fields are not valid "
                    "when penalty_mode='ird'; declare only ird_comparison_rate")

    @classmethod
    def from_dict(cls, terms: Dict) -> "PrepaymentPrivileges":
        """Build validated terms from the contract's declared block."""
        return cls(
            original_principal=terms["original_principal"],
            annual_lump_sum_pct=terms["annual_lump_sum_pct"],
            payment_increase_multiplier=terms["payment_increase_multiplier"],
            penalty_mode=terms["penalty_mode"],
            contract_rate=terms["contract_rate"],
            remaining_term_months=terms["remaining_term_months"],
            penalty_months_interest=terms.get("penalty_months_interest"),
            penalty_rate_basis=terms.get("penalty_rate_basis"),
            standard_variable_rate=terms.get("standard_variable_rate"),
            ird_comparison_rate=terms.get("ird_comparison_rate"),
        )

    @property
    def annual_lump_sum_allowance(self) -> float:
        """Penalty-free lump-sum room granted each calendar year."""
        return self.original_principal * self.annual_lump_sum_pct


def split_prepayment(privileges: PrepaymentPrivileges,
                     requested: float,
                     *,
                     regular_payment: float,
                     lump_sum_used_ytd: float,
                     use_lump_sum_allowance: bool = True) -> Dict[str, float]:
    """Split one payment's extra principal into free slices and penalized excess.

    A dated lump sum consumes the annual lump-sum allowance. A monthly extra is
    the payment-increase mechanism, so it uses only
    ``multiplier * regular_payment`` at THAT payment and does not spend the
    annual allowance: the two privileges are separate, and riding one must not
    exhaust the other. Anything beyond the applicable room is penalized.
    """
    if requested < 0:
        raise ValueError("a prepayment cannot be negative")
    remaining = (max(0.0, privileges.annual_lump_sum_allowance - lump_sum_used_ytd)
                 if use_lump_sum_allowance else 0.0)
    lump_sum = min(requested, remaining)
    after_lump = requested - lump_sum
    increase_room = max(
        0.0, privileges.payment_increase_multiplier * regular_payment)
    payment_increase = min(after_lump, increase_room)
    return {
        "lump_sum": lump_sum,
        "payment_increase": payment_increase,
        "excess": after_lump - payment_increase,
    }


def excess_penalty(privileges: PrepaymentPrivileges, excess: float,
                   remaining_months: int) -> float:
    """Price ``excess`` under the contract's declared penalty mode."""
    if excess <= 0:
        return 0.0
    if privileges.penalty_mode == "three_months_interest":
        rate = (privileges.standard_variable_rate
                if privileges.penalty_rate_basis == "standard_variable"
                else privileges.contract_rate)
        return compute_months_interest(
            excess, rate, privileges.penalty_months_interest)
    # IRD is a direct contract-vs-comparison calculation. A one-entry table
    # keeps compute_ird_penalty's closest-term helper from selecting a default
    # posted rate: the contract declared the comparison rate itself.
    return compute_ird_penalty(
        excess,
        privileges.contract_rate,
        remaining_months,
        posted_rates={1: privileges.ird_comparison_rate},
    )


def price_prepayment(privileges: PrepaymentPrivileges,
                     amount: float,
                     *,
                     regular_payment: float,
                     lump_sum_used_ytd: float,
                     remaining_months: int,
                     closes_loan: bool = False,
                     use_lump_sum_allowance: bool = True) -> Dict[str, float]:
    """Free/penalized split and penalty for principal actually applied.

    A prepayment that repays the mortgage in full gets no annual privilege
    (the contract's explicit full-repayment clause): the entire amount is the
    penalized excess.
    """
    if amount < 0:
        raise ValueError("a prepayment cannot be negative")
    if amount <= 0:
        return {"lump_sum": 0.0, "payment_increase": 0.0, "free": 0.0,
                "excess": 0.0, "penalty": 0.0}
    if closes_loan:
        excess = amount
        split = {"lump_sum": 0.0, "payment_increase": 0.0}
    else:
        split = split_prepayment(
            privileges, amount,
            regular_payment=regular_payment,
            lump_sum_used_ytd=lump_sum_used_ytd,
            use_lump_sum_allowance=use_lump_sum_allowance)
        excess = split["excess"]
    return {
        "lump_sum": split["lump_sum"],
        "payment_increase": split["payment_increase"],
        "free": split["lump_sum"] + split["payment_increase"],
        "excess": excess,
        "penalty": excess_penalty(privileges, excess, remaining_months),
    }
