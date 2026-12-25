"""Issue #834: a retired borrower's interest against Quebec's return, on random households.

Quebec's tax must fall at most once for a dollar of interest. What it lowered stops waiting,
and what lowered nothing still waits.
"""
from collections import Counter

import pytest

from repricing_without_interest import Repricing, only_quebec
from test_issue_834_random_households import (
    KINDS, nothing_missing, quebec_tax, run_all, spy_on)

MORE_KINDS = {
    'interest off the pension, withdrawal',
    'interest off the pension, forced minimum',
    'interest off the pension, sale of the borrowed portfolio',
    "interest above the first pension, spouse's pension, sale of the borrowed portfolio",
    "interest above the first pension, spouse's pension, emergency sale",
    "interest above the first pension, spouse's pension, withdrawal",
    'interest off the pension, emergency sale',
    'interest off the pension, emergency sale after a loan repayment',
    'interest off the pension, emergency sale after interest paid by a sale',
    'interest off the pension, OAS taken back', 'interest off the rent'}


def count_what_the_interest_moved(seen, ws):
    """What a retired borrower's interest can move to lower brackets. These sales prove
    nothing about it in a year without that interest."""
    off = ws.interest_taken_off_pension > 1
    above = (ws.sm_interest_deduction > ws.interest_taken_off_pension + 1
             and ws.drawdown_other_taxable_income_spouse > 1)
    emergency = ws.emergency_taxable_by_owner.get('primary', 0.0) > 1
    for kind, happened in {
            'interest off the pension, withdrawal': off and ws.drawdown_taxable_primary > 1,
            'interest off the pension, forced minimum':
                off and ws.forced_taxable_by_owner.get('primary', 0.0) > 1,
            'interest off the pension, sale of the borrowed portfolio':
                off and ws.sm_unwind_realized_gain > 1,
            "interest above the first pension, spouse's pension, sale of the borrowed portfolio":
                above and ws.sm_unwind_realized_gain > 1,
            "interest above the first pension, spouse's pension, emergency sale":
                above and emergency,
            "interest above the first pension, spouse's pension, withdrawal":
                above and ws.drawdown_taxable_primary > 1,
            'interest off the pension, emergency sale': off and emergency,
            'interest off the pension, emergency sale after a loan repayment':
                off and emergency and ws.loan_prepayment_taxable > 1,
            'interest off the pension, emergency sale after interest paid by a sale':
                off and emergency and ws.heloc_servicing_taxable > 1,
            'interest off the pension, OAS taken back':
                off and 1 < ws.oas_taken_back_by_owner.get('primary', 0.0)
                < ws.drawdown_oas_gross_primary - 1,
            'interest off the rent': ws.interest_taken_off_rent > 1}.items():
        seen[kind] += bool(happened)


def test_what_a_retired_borrowers_interest_lowered_stops_waiting(monkeypatch):
    """Quebec's brackets alone, so everything that the rules charge is Quebec's. The interest
    that stops waiting, at the top of the income of the return, is worth the tax it saved. That
    tax comes from the engine's own prices, asked again without the interest."""
    from rules_amt import _gains, taxable_gains
    only_quebec(monkeypatch)
    seen, year, differences = Counter(), {}, []
    pricing = Repricing(monkeypatch)

    def account(ws, ctx):
        """Dividends are all that the taxable account pays here."""
        paid = ctx.config.portfolio_data['accounts']['non_reg']['yield']['eligible_dividends']
        year['account'] = paid * (ws.new_sm_investment + ws.new_nonreg_bal
                                  * ctx.config.taxable_account_share('primary'))

    def before(ws, ctx):
        year['waited'] = ws.new_qc_carry_forward
        year['saved'] = pricing.saved

    def after(ws, ctx):
        count_what_the_interest_moved(seen, ws)
        stopped = year['waited'] - ws.new_qc_carry_forward
        off, off_rent = ws.interest_taken_off_pension, ws.interest_taken_off_rent
        if not ctx.primary_retired:
            assert stopped == 0
            return
        rent = ctx.primary_taxable_income
        saved = year['saved']
        # A sale of the borrowed portfolio is priced on top of the couple's pensions.
        couple = pricing.incomes.get('drawdown_other_taxable_income',
                                     ws.drawdown_other_taxable_income)
        taken = off + off_rent
        if ws.sm_unwind_realized_gain > 0:
            taken = max(taken, couple - ws.drawdown_other_taxable_income)
        # The return: every income of the adult, less the RRSP deduction, the losses and the
        # private loan interest that Quebec allows.
        half = {role: taxable_gains(ws, ctx, role) for role in ('primary', 'spouse')}
        gains = sum(half.values())
        losses = _gains(ws, ctx, 'primary').loss_deducted + (
            min(gains, ws.capital_loss_offset_applied) * half['primary'] / gains if gains else 0)
        lent = ctx.primary_private_loan_income
        owed = ctx.primary_private_loan_deduction
        allowed = (owed + ws.opening_qc_loan_carry_forward.get('primary', 0.0)
                   - ws.new_qc_loan_carry_forward.get('primary', 0.0))
        rents = rent + owed - lent
        income = (rents + lent + year['account'] - allowed
                  + ws.drawdown_other_taxable_income_primary + off
                  + ws.drawdown_oas_gross_primary
                  - ws.oas_taken_back_by_owner.get('primary', 0.0)
                  + ws.drawdown_taxable_primary + ws.heloc_servicing_taxable
                  + ws.loan_prepayment_taxable
                  + ws.forced_taxable_by_owner.get('primary', 0.0)
                  + ws.sale_taxable_by_owner.get('primary', 0.0)
                  - ws.rrsp_deducted_by_owner.get('primary', 0.0)
                  - losses)
        lowered = stopped + ws.qc_deductible
        worth = quebec_tax(income) - quebec_tax(max(0.0, income - lowered))
        # An RRSP deduction can leave all of the interest worth less than what it saved.
        # Then all of it lowered the tax, and no more than all of it can stop waiting.
        saved = min(saved, quebec_tax(income) - quebec_tax(max(0.0, income - taken)))
        assert -1e-6 <= stopped <= taken + 1e-6
        if stopped > 0.01:
            seen['stopped waiting'] += 1
            seen['stopped waiting, with a private loan'] += owed > 1
            differences.append(worth - saved)
        elif saved > 1 and year['waited'] - ws.new_qc_loan_carry_forward.get('primary', 0) > 1:
            # Then Quebec allowed at least what the saving is worth.
            assert worth >= saved - 0.01
        if saved < 0.01:
            seen['nothing saved'] += 1
            assert stopped < 0.1
    spy_on(monkeypatch, 'sm_interest', after=account)
    spy_on(monkeypatch, 'quebec_retired_interest', before=before, after=after)
    run_all(seen, monkeypatch, start=year.clear)
    nothing_missing(seen, KINDS | MORE_KINDS)
    for reached in ('stopped waiting', 'nothing saved',
                    'stopped waiting, with a private loan'):
        assert seen[reached], reached
    assert max(map(abs, differences)) < 0.01
