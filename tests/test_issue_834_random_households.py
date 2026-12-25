"""Issue #834: random households against the forms, worked out again here.

Every kind of case is counted from what reached the engine, not from what the household
declared. A kind that never happened fails the test, because "no difference" would prove
nothing about it.
"""
import random
from collections import Counter

import pytest

import simulation_rules  # noqa: F401 -- fills RULES
import tax_schedule
import test_issue_1083_interest_routing as routing
from countries.canada.adapter import CanadaAdapter
from rule_registry import RULES
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy
from test_issue_796_one_quebec_limit_per_person import _loan

HOUSEHOLDS = 1_200
KINDS = {
    'home loan', 'private loan', 'home loan and private loan', 'money lent', 'two adults',
    'retired', 'working', 'one property sale', 'two property sales', 'recaptured depreciation',
    'loan repaid by a sale', 'interest paid by a sale', 'sale of the borrowed portfolio',
    'emergency sale', 'losses of other years', 'losses of the year', 'OAS', 'RRSP deduction',
    'forced minimum'}
ALL_RRSP = AllocationStrategy(name='x', rrsp_pct=1.0, spousal_rrsp_pct=0.0, tfsa_pct=0.0,
                              resp_pct=0.0, non_reg_pct=0.0)


def quebec_tax(income):
    """The 2026 brackets, before credits."""
    tax, bottom = 0.0, 0.0
    for top, rate in ((54_345, 0.14), (108_680, 0.19), (132_245, 0.24), (float('inf'), 0.2575)):
        tax += rate * max(0.0, min(income, top) - bottom)
        bottom = top
    return tax


def _sold(number, owner, gain, recapture):
    shares = {role: float(role == owner) for role in ('primary', 'spouse')}
    sold = {'id': f'sold_{number}', 'kind': 'rental', 'net_equity': gain + 100_000.0,
            'value_share': gain + 100_000.0, 'acb_share': 100_000.0, 'secured_share': 0.0,
            'sale': {'year': 2027, 'selling_costs': 0.0, 'owner_roles': shares,
                     'designated_principal_residence_years': []}}
    if recapture:
        sold['rental'] = {
            'gross_rent_annual': 0, 'expenses_annual': 0, 'mortgage_interest_annual': 0.0,
            'owner_roles': shares, 'cca': {'capital_cost': 80_000.0, 'opening_ucc': 20_000.0,
                                           'elected': True, 'rate': 0.04}}
    return sold


def random_household(pick, name_of=lambda role: role):
    """Three years. A loan names its borrower by id, so ``name_of`` must give the role."""
    chance = lambda odds: pick.random() < odds  # noqa: E731
    retired = chance(0.7)
    age = pick.choice([64, 66, 68, 72, 78]) if retired else 45
    document = routing._retiree_with_rental_cfg(projection_years=3, birth_year=2026 - age)
    member = document['family']['members'][0]
    member.update(
        id=name_of('primary'), gross_income=0 if retired else pick.choice([40e3, 90e3, 150e3]),
        cpp_monthly_estimated=pick.choice([0, 500, 500, 1_400, 2_500, 4_000]) if retired else 0,
        rrsp_balance=pick.choice([0, 300e3, 900e3]), rrsp_room_accumulated=pick.choice([0, 30e3]))
    borrower = 'primary'
    if chance(0.5):
        document['family']['members'].append({
            **member, 'role': 'spouse', 'id': name_of('spouse'),
            'birth_year': 2026 - pick.choice([45, 70, 70]),
            'cpp_monthly_estimated': pick.choice([0, 1_400, 4_000, 4_500]) if retired else 0})
        borrower = pick.choice(['primary', 'primary', 'spouse'])
    invested = pick.choice([0, 300e3, 800e3])
    document['portfolio']['accounts']['non_reg'].update(
        balance=invested, cost_basis=invested * pick.choice([0.2, 1.0, 1.6]),
        **{'yield': {'eligible_dividends': pick.choice([0, 0.02])}})
    document['properties'][0]['rental'].update(
        gross_rent_annual=pick.choice([0, 0, 25e3, 70e3]), expenses_annual=0)
    document['accounts']['rrsp_annual_max'] = 30e3
    document['assumptions']['investment_return'] = 0.0
    document['household_budget']['living_costs'] = pick.choice([10e3, 60e3, 200e3])
    document['retirement'].update(spending_target=pick.choice([0, 40e3, 90e3, 150e3]),
                                  drawdown_order=pick.choice([['rrsp'], ['tfsa']]))
    # Money borrowed on the home: none, some with its interest paid by sales, or an older
    # borrowed portfolio that the withdrawals sell.
    way = pick.choice(['none', 'borrowed', 'borrowed', 'serviced', 'older'])
    if way == 'serviced':
        document['property']['capitalize_interest'] = False
    if way == 'older':
        document['property']['house_value'] = 2_000_000.0
        document['retirement']['spending_target'] = 150e3
        for adult in document['family']['members']:
            adult['rrsp_balance'] = pick.choice([0, 100e3])
    cfg = SimulationConfig.from_dict(document)
    cfg.savings_rate, cfg.time_step = pick.choice([0, 0.2]), pick.choice(['yearly', 'monthly'])
    cfg.retirement_data = {**cfg.retirement_data, 'oas_annual_max': pick.choice([0.0, 9_000.0, 9_000.0]),
                           **({'liquidate_to_target': True} if way == 'older' else {})}
    cfg.properties = [*cfg.properties, *(
        _sold(number, borrower, pick.choice([30e3, 200e3, 600e3]), chance(0.4))
        for number in range(pick.choice([0, 1, 2])))]
    cfg.private_loans = []
    if chance(0.6):
        cfg.private_loans.append(_loan(borrower, principal=pick.choice([100e3, 400e3, 1_600e3])))
    if chance(0.4):
        cfg.private_loans.append(
            {**_loan('friend_b', borrower, pick.choice([60e3, 600e3])), 'id': 'lent'})
    if invested and chance(0.5):
        amount = pick.choice([50e3, 150e3])
        cfg.loan_prepayments = [{'id': 'p', 'target': 'car', 'target_kind': 'consumer_loan',
                                 'amount': amount, 'on': '2026-06-01', 'source': 'non_reg'}]
        cfg.consumer_loans = [{
            'id': 'car', 'balance': amount + 1, 'rate': 0.0, 'payment_monthly': 0.0,
            'annual_payment': 0.0, 'amortization_years': 10, 'interest_rate': 0.0}]
    simulation = FamilySimulation(
        cfg, adapter=CanadaAdapter(cfg), use_readvanceable=way == 'older', deduct_later=False,
        lump_sum=0 if way == 'none' else pick.choice([0, 100e3] if way == 'older' else [100e3, 400e3]),
        strategy=ALL_RRSP if chance(0.4) else None)
    state = simulation._state.jurisdiction_state['canada']
    state['capital_loss_carryforward'] = pick.choice([0, 0, 40e3])
    if way == 'older':
        state.update(sm_investment_balance=600e3, sm_investment_cost_basis=200e3,
                     readvance_heloc_balance=pick.choice([150e3, 400e3]))
    return simulation


def count_kinds(seen, ws, ctx):
    private = ctx.primary_private_loan_deduction + ctx.spouse_private_loan_deduction
    sold = sum(1 for prop in ctx.config.properties
               if prop.get('sale', {}).get('year') == ctx.calendar_year)
    for kind, happened in {
            'home loan': ws.sm_interest_deduction > 1, 'private loan': private > 1,
            'home loan and private loan':
                ws.sm_interest_deduction > 1 and ctx.primary_private_loan_deduction > 1,
            'money lent':
                ctx.primary_private_loan_income + ctx.spouse_private_loan_income > 1,
            'two adults': len(ctx.config.family_members) == 2, 'retired': ctx.primary_retired,
            'working': not ctx.primary_retired and ctx.primary_taxable_income > 1,
            'one property sale': sold == 1 and ws.sale_realized_gain > 1,
            'two property sales': sold == 2 and ws.sale_realized_gain > 1,
            'recaptured depreciation':
                sold > 0 and ws.sale_disposition_tax > 1 and any(
                    prop['rental']['cca']['opening_ucc'] < prop['rental']['cca']['capital_cost']
                    for prop in ctx.config.properties if 'cca' in prop.get('rental', {})),
            'loan repaid by a sale': ws.loan_prepayment_taxable > 1,
            'interest paid by a sale': ws.heloc_servicing_taxable > 1,
            'sale of the borrowed portfolio': ws.sm_unwind_realized_gain > 1,
            'emergency sale': ws.solvency_tax_paid > 1,
            'losses of other years': ws.cg_loss_offset_used + ws.capital_loss_offset_applied > 1,
            'losses of the year':
                ws.solvency_realized_loss < -1 and ws.drawdown_realized_capital_gain
                + ws.sale_realized_gain + ws.loan_prepayment_realized_gain > 1,
            'OAS': ws.drawdown_oas_gross_primary > 1,
            'RRSP deduction': ws.rrsp_deducted_by_owner.get('primary', 0.0) > 1,
            'forced minimum': ws.forced_taxable_by_owner.get('primary', 0.0) > 1}.items():
        seen[kind] += bool(happened)


def nothing_missing(seen, kinds=KINDS):
    missing = sorted(kind for kind in kinds if not seen[kind])
    assert not missing, f'these kinds of case never reached the engine: {missing}'


def spy_on(monkeypatch, name, before=None, after=None):
    rule = RULES[name]

    def spied(ws, ctx):
        if before:
            before(ws, ctx)
        fired = rule(ws, ctx)
        if after:
            after(ws, ctx)
        return fired
    monkeypatch.setitem(RULES, name, spied)


def run_all(seen, monkeypatch, start=lambda: None, **household):
    spy_on(monkeypatch, 'amt', before=lambda ws, ctx: count_kinds(seen, ws, ctx))
    pick = random.Random(834)
    for _ in range(HOUSEHOLDS):
        start()
        random_household(pick, **household).run()
    print(dict(seen))


def test_a_loan_that_never_reaches_the_engine_is_named(monkeypatch):
    """The first version of this check named the adult 'p1' and the borrower 'primary'. No
    private loan counted, and it said "no difference"."""
    seen = Counter()
    run_all(seen, monkeypatch, name_of=lambda role: {'primary': 'p1', 'spouse': 'p2'}[role])
    with pytest.raises(AssertionError) as error:
        nothing_missing(seen)
    assert "['home loan and private loan', 'money lent', 'private loan']" in str(error.value)


def test_the_minimum_taxs_expenses_follow_work_chart_6(monkeypatch):
    """Form TP-776.42-V (2026-10), Work Chart 6, for each adult and each year."""
    from rules_amt import whole_gains, taxable_gains
    seen, waits, differences = Counter(), {}, []

    def chart(ws, ctx):
        roles = ('primary', 'spouse')
        taxed = {role: taxable_gains(ws, ctx, role) for role in roles}
        losses = min(sum(taxed.values()), ws.cg_loss_offset_used + ws.capital_loss_offset_applied)
        for role in roles:
            loans = getattr(ctx, f'{role}_private_loan_deduction')
            waited = ws.opening_qc_loan_carry_forward.get(role, 0.0)
            regular = loans + waited - ws.new_qc_loan_carry_forward.get(role, 0.0)
            owed, never_waits = loans, 0.0
            if role == 'primary':
                owed += ws.sm_interest_deduction
                regular += ws.qc_deductible
                never_waits = ws.qc_interest_above_limit
            line_181 = losses * taxed[role] / sum(taxed.values()) if losses else 0.0
            line_201 = (owed - never_waits) / 2 + line_181
            line_213 = ws.qc_minimum_tax_income_by_owner.get(role, 0.0) + whole_gains(
                ws, ctx, role)
            line_215 = max(0.0, line_201 - line_213)
            line_233 = max(0.0, line_213 - line_201)
            line_234 = waits.get(role, 0.0)
            line_235 = min(max(0.0, regular - owed), line_233, line_234)
            waits[role] = line_234 + line_215 - line_235
            differences.append(owed / 2 - line_215 + line_235
                               - ws.qc_minimum_tax_expenses.get(role, 0.0))
            differences.append(waits[role] - ws.new_qc_minimum_tax_carry.get(role, 0.0))
            seen['balance used'] += line_235 > 1
    spy_on(monkeypatch, 'quebec_minimum_tax_expenses', after=chart)
    run_all(seen, monkeypatch, start=waits.clear)
    nothing_missing(seen)
    assert seen['balance used']
    assert max(map(abs, differences)) < 0.01
