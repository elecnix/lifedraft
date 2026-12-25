"""A member's first home: the money that leaves their FHSA and RRSP for it, and the
yearly repayments of the Home Buyers' Plan (issues #704, #931 and #711).

Both steps work on one member's accounts, so children and adults share them. An
adult's withdrawal is a rule, because it has to come before the yearly cash check:
the check looks for the price of the home, and must find this money.
"""
from __future__ import annotations

from typing import Optional, Sequence

from owned_accounts import close_first_home_accounts, first_home_accounts
from rule_registry import RuleContext, YearWorkingState, rule


def withdraw_for_first_home(acc: dict, calendar_year: int) -> dict:
    """Move the member's whole FHSA and up to the plan's limit of their own RRSP to
    cash, tax-free, for a home bought this year. Returns a new dict.

    The FHSA closes. The RRSP money is an interest-free loan from the RRSP, whose
    15-year repayment schedule is kept under ``hbp``. Net worth doesn't change."""
    from countries.canada.fhsa import FHSAAccount
    from countries.canada.hbp_rules import HBPAccount, HBP_MAX_WITHDRAWAL
    fhsa = FHSAAccount(balance=acc['fhsa_balance'], open_year=calendar_year)
    fhsa_result = fhsa.qualifying_withdrawal(calendar_year)
    fhsa_out = fhsa_result['amount'] if fhsa_result['eligible'] else 0.0
    hbp_out = min(acc['rrsp_balance'], HBP_MAX_WITHDRAWAL)
    hbp = HBPAccount(withdrawal=hbp_out, withdrawal_year=calendar_year)
    down_payment = fhsa_out + hbp_out
    return {
        **acc,
        'fhsa_balance': fhsa.balance,  # 0 after a qualifying withdrawal
        'fhsa_lifetime_remaining': 0.0,  # the account closes
        'rrsp_balance': acc['rrsp_balance'] - hbp_out,
        'non_reg_balance': acc['non_reg_balance'] + down_payment,
        'non_reg_acb': acc.get('non_reg_acb', 0.0) + down_payment,
        'hbp': {
            'withdrawal': hbp_out,
            'withdrawal_year': calendar_year,
            'repaid': 0.0,
            'outstanding': hbp.outstanding,
            'repayment_schedule': hbp.generate_repayment_schedule(),
        },
    }


def repay_home_buyers_plan(acc: dict, calendar_year: int) -> dict:
    """Move this year's scheduled repayment from the member's cash to their RRSP, as
    far as the cash goes. Nothing is due before the repayment window opens, the 2nd
    year after the withdrawal, or the 5th for 2022-2025."""
    hbp = acc.get('hbp')
    if hbp is None or hbp['outstanding'] <= 0.0:
        return acc
    due = sum(row['actual_payment'] for row in hbp['repayment_schedule']
              if row['year'] == calendar_year)
    payment = min(due, acc['non_reg_balance'], hbp['outstanding'])
    if payment <= 0.0:
        return acc
    return {
        **acc,
        'non_reg_balance': acc['non_reg_balance'] - payment,
        'non_reg_acb': max(0.0, acc.get('non_reg_acb', 0.0) - payment),
        'rrsp_balance': acc['rrsp_balance'] + payment,
        'hbp': {**hbp, 'repaid': hbp['repaid'] + payment,
                'outstanding': max(0.0, hbp['outstanding'] - payment)},
    }


@rule('first_home_withdrawal')
def apply_first_home_withdrawal(ws: YearWorkingState, ctx: RuleContext) -> bool:
    """Withdraw each adult buyer's money in the year they buy (issue #711).

    It lands in the non-registered cash. ``apply_solvency``, which runs next, pays
    the price of the home from it first. The rest stays there."""
    buyers = {p['buyer'] for p in ctx.config.first_home_purchases
              if int(p['year']) == ctx.calendar_year}
    fired = False
    for slot, member in enumerate(ctx.config.adults()):
        buyer = member.get('id', member.get('role'))
        if buyer not in buyers:
            continue
        before = {**first_home_accounts(ws, ctx.config, buyer),
                  'non_reg_balance': ws.new_nonreg_bal,
                  'non_reg_acb': ws.new_nonreg_acb}
        after = withdraw_for_first_home(before, ctx.calendar_year)
        close_first_home_accounts(ws, ctx.config, buyer, after['fhsa_balance'],
                                  after['rrsp_balance'])
        ws.first_home_withdrawal = {
            account: ws.first_home_withdrawal.get(account, 0.0)
            + before[f'{account}_balance'] - after[f'{account}_balance']
            for account in ('fhsa', 'rrsp')}
        ws.new_nonreg_bal = after['non_reg_balance']
        ws.new_nonreg_acb = after['non_reg_acb']
        ws.adult_hbp = {**ws.adult_hbp, buyer: {'slot': slot, **after['hbp']}}
        fired = True
    return fired


def first_home_note(results: Sequence, start_year: int) -> Optional[str]:
    """The sentence that tells a reader where the money for a first home came from."""
    notes = []
    for r in results:
        fhsa, rrsp = (r.first_home_withdrawal.get(k, 0.0) for k in ('fhsa', 'rrsp'))
        if fhsa + rrsp > 0:
            notes.append(f"In {start_year + r.year - 1}, ${fhsa:,.0f} from the FHSA and "
                         f"${rrsp:,.0f} from the RRSP (Home Buyers' Plan) were withdrawn "
                         "without tax for a first home.")
    return " ".join(notes) or None
