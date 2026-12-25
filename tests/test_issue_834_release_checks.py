"""DO NOT MERGE. Issue #834: checks for the refund of a sale year, kept for #329.

Quebec lets a person deduct investment expenses up to their investment income, and a sale's
taxable gain is part of it (Schedule N of the Quebec return, line 34). This branch works out
the refund beside the prices that each rule charged. That failed twice, because each rule
prices its own sale alone. One return for the whole year has to give these figures.
"""
import random

import pytest

import simulation_rules  # noqa: F401 -- fills RULES
import tax_schedule
import test_issue_1083_interest_routing as routing
from countries.canada.adapter import CanadaAdapter
from rule_registry import RULES
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy
from tax_calculator import tax_on_income
from test_issue_796_one_quebec_limit_per_person import STEPS, _config, _loan, _member
from test_issue_834_retired_borrower import quebec_tax
from test_issue_834_sale_gains_limit import rental


def refund_and_right_refund(time_step, *gains):
    """Paid 60,000, with 20,000 of interest on a private loan. Each gain is a rental sold
    in the same year. The refund, then the one that ends the year at the return's tax."""
    pay, interest = 60_000.0, 20_000.0
    sales = [{**rental(gain, year=2026), 'id': f'rental_{n}'} for n, gain in enumerate(gains)]
    cfg = _config([_loan(principal=interest / 0.05)], living_costs=20_000.0,
                  time_step=time_step, investment_return=0.0, properties=sales,
                  family_members=[_member('primary', gross_income=pay, birth_year=1990)])
    year = FamilySimulation(cfg).run()[0]
    federal, _ = cfg.tax_schedule.split(2026)
    halves, base = [gain / 2 for gain in gains], pay - interest
    charged = quebec_tax(pay) + year.sale_disposition_tax - sum(
        tax_on_income(base + half, federal) - tax_on_income(base, federal) for half in halves)
    income = pay + sum(halves)
    owed = quebec_tax(income - interest)
    right = max(0.0, min(quebec_tax(income) - owed, charged - owed))
    return year.qc_gains_limit_tax_saved, right


@STEPS
def test_one_sale_ends_at_the_tax_of_the_return(time_step):
    refund, right = refund_and_right_refund(time_step, 400_000.0)
    assert right == pytest.approx(3_082.75)
    assert refund == pytest.approx(right)


@pytest.mark.xfail(strict=True, reason=(
    '#329: each sale is taxed alone on the same income, so the refund gives back tax that was '
    'never charged'))
@STEPS
@pytest.mark.parametrize('gains', [
    (200_000.0, 200_000.0), (100_000.0, 100_000.0), (160_000.0, 40_000.0)])
def test_two_sales_end_at_the_tax_of_the_return(time_step, gains):
    refund, right = refund_and_right_refund(time_step, *gains)
    assert refund == pytest.approx(right)


def household(pick):
    """One random household of two years, without a second sale, a loan repaid by a sale or a
    sale of the borrowed portfolio: the limit is known to be wrong there."""
    old = pick.random() < 0.6
    document = routing._retiree_with_rental_cfg(
        projection_years=2, birth_year=2026 - (pick.choice([66, 68, 72, 78]) if old else 45))
    member = document['family']['members'][0]
    member.update(
        gross_income=0 if old else pick.choice([40e3, 90e3, 150e3]),
        cpp_monthly_estimated=pick.choice([0, 200, 1400, 4000]) if old else 0,
        rrsp_balance=pick.choice([0, 60e3, 900e3]), rrsp_room_accumulated=pick.choice([0, 30e3]))
    document['properties'][0]['rental'].update(
        gross_rent_annual=pick.choice([10e3, 25e3, 60e3, 110e3]), expenses_annual=10e3)
    document['retirement'].update(
        spending_target=pick.choice([0, 17e3, 40e3, 90e3, 150e3]),
        drawdown_order=pick.choice([['rrsp'], ['tfsa']]))
    document['household_budget']['living_costs'] = pick.choice([10e3, 60e3, 120e3])
    document['assumptions']['investment_return'] = 0.0
    document['accounts']['rrsp_annual_max'] = pick.choice([0, 30e3])
    owner = 'primary'
    if pick.random() < 0.5:
        document['family']['members'].append({
            **member, 'role': 'spouse', 'id': 'p2', 'birth_year': 2026 - (68 if old else 45)})
        owner = pick.choice(['primary', 'spouse'])
    for person in document['family']['members']:
        person['id'] = person['role']  # a loan names its borrower by id
    cfg = SimulationConfig.from_dict(document)
    cfg.savings_rate, cfg.time_step = 0.2, pick.choice(['yearly', 'monthly'])
    cfg.retirement_data = {**(cfg.retirement_data or {}), 'oas_annual_max': 0.0}
    cfg.properties = [*cfg.properties, rental(pick.choice([30e3, 300e3]), year=2026, owner=owner)]
    cfg.private_loans = [_loan(owner, principal=pick.choice([100e3, 400e3]))]
    simulation = FamilySimulation(
        cfg, adapter=CanadaAdapter(cfg), use_readvanceable=False, deduct_later=False,
        lump_sum=pick.choice([0, 100e3, 400e3]),
        strategy=AllocationStrategy(name='x', rrsp_pct=0.5, spousal_rrsp_pct=0.0,
                                    tfsa_pct=0.0, resp_pct=0.0, non_reg_pct=0.5))
    simulation._state.jurisdiction_state['canada']['qc_carry_forward'] = pick.choice([0, 40e3])
    return simulation


def test_with_quebecs_brackets_alone_the_limit_is_what_each_rule_booked(monkeypatch):
    """The federal rates are 0, so everything that the rules charge is Quebec's."""
    import rules_quebec_limit
    split = tax_schedule.TaxSchedule.split
    monkeypatch.setattr(tax_schedule.TaxSchedule, 'split', lambda self, year: (
        [{**bracket, 'rate': 0.0} for bracket in split(self, year)[0]], split(self, year)[1]))
    monkeypatch.setattr(tax_schedule.TaxSchedule, 'brackets',
                        lambda self, year: split(self, year)[1])
    planned, differences = [0.0], []
    drawdown, limit = RULES['retirement_drawdown'], RULES['quebec_gains_limit']

    def after_the_drawdown(ws, ctx):
        fired = drawdown(ws, ctx)
        planned[0] = ws.drawdown_total - ws.drawdown_net_delivered if fired else 0.0
        return fired

    def before_the_limit(ws, ctx):
        booked = (
            quebec_tax(ctx.primary_taxable_income) + quebec_tax(ctx.spouse_taxable_income)
            + ws.qc_expense_limit_tax_primary + ws.qc_expense_limit_tax_spouse + planned[0]
            + ws.forced_withdrawal_tax + ws.solvency_tax_paid + ws.heloc_servicing_tax
            + ws.sale_disposition_tax - ws.sm_interest_nondrawdown_tax_saving
            - ws.traced_borrowing_tax_savings - ws.readvance_tax_savings
            - ws.rrsp_deduction_savings - ws.spouse_deduction_savings)
        charged = sum(rules_quebec_limit._quebec_tax_charged(ws, ctx, role)
                      for role in ('primary', 'spouse'))
        differences.append(booked - charged)
        return limit(ws, ctx)
    monkeypatch.setitem(RULES, 'retirement_drawdown', after_the_drawdown)
    monkeypatch.setitem(RULES, 'quebec_gains_limit', before_the_limit)
    pick = random.Random(1)
    for _ in range(30):
        household(pick).run()
    assert len(differences) == 60
    assert differences == pytest.approx([0.0] * 60, abs=0.5)
