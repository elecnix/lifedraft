"""The tax of a retired borrower's year without their loan interest, from the engine itself.

Each rule that prices a withdrawal or a sale runs a second time on a copy of the year, from the
incomes that the engine has when the interest is 0. The pricing functions then answer what they
answered the first time, so the copy takes the same steps, and the tax of the same withdrawals
on the new incomes is noted beside it. No formula of the interest rule is repeated here.
"""
import copy
import dataclasses

import rules_solvency
from countries.canada import retirement_transition as pricing
import simulation_rules  # noqa: F401  (registers the rules)
import tax_schedule
from rule_registry import RULES

EVERYTHING = 1e9
PRICED = ('retirement_drawdown', 'rrif_minimum', 'sm_unwind', 'solvency')


def _planned(real, result, args, kwargs):
    """The same withdrawals from accounts that hold nothing else, so all of them are sold."""
    if result.total_withdrawn <= 0:
        return 0.0
    _, order, accounts, invested, cost, *rest = args
    taken = {key: -delta for key, delta in result.balance_deltas.items()}
    sold = taken.get('non_reg_balance', 0.0)
    again = real(EVERYTHING, order, {key: taken.get(key, 0.0) for key in accounts}, sold,
                 cost * sold / invested if invested else 0.0, *rest,
                 **{**kwargs, 'lif_max_withdrawal': None})
    assert abs(again.total_withdrawn - result.total_withdrawn) < 0.01
    return again.total_withdrawn - again.net_delivered


def _forced(real, result, args, kwargs):
    return real(*args, **kwargs)[0]


def _unwound(real, result, args, kwargs):
    part = result.gross_sold / kwargs['sm_fmv'] if kwargs['sm_fmv'] else 0.0
    return real(**{**kwargs, 'net_need': EVERYTHING, **{
        name: part * kwargs[name] for name in ('sm_fmv', 'sm_acb', 'sm_heloc')}}).tax


def only_quebec(monkeypatch):
    """Quebec's brackets alone, so every tax that the rules charge is Quebec's."""
    split = tax_schedule.TaxSchedule.split
    monkeypatch.setattr(tax_schedule.TaxSchedule, 'split', lambda self, year: (
        [{**bracket, 'rate': 0.0} for bracket in split(self, year)[0]], split(self, year)[1]))
    monkeypatch.setattr(tax_schedule.TaxSchedule, 'brackets',
                        lambda self, year: split(self, year)[1])


class Repricing:
    """``saved`` is the tax that the interest saved on the year's withdrawals and sales."""

    def __init__(self, monkeypatch):
        self.calls, self.answers, self.booked = [], None, True
        self.selling, self.saved, self.incomes = False, 0.0, {}
        for name, again in (('plan_drawdown_net', _planned), ('price_forced_rrif_tax', _forced),
                            ('price_sm_unwind', _unwound)):
            monkeypatch.setattr(pricing, name, self._recorded(getattr(pricing, name), again))
        # A plan that is only a question, and never sold, is taxed by nobody.
        plan_sale, sell = rules_solvency.plan_sale, rules_solvency.sell_for_cash

        def asked(*args):
            before, self.booked = self.booked, self.selling
            try:
                return plan_sale(*args)
            finally:
                self.booked = before

        def sold(*args):
            self.selling = True
            try:
                return sell(*args)
            finally:
                self.selling = False
        monkeypatch.setattr(rules_solvency, 'plan_sale', asked)
        monkeypatch.setattr(rules_solvency, 'sell_for_cash', sold)
        for name in PRICED:
            monkeypatch.setitem(RULES, name, self._twice(name, RULES[name]))

    def _recorded(self, real, again):
        def priced(*args, **kwargs):
            if self.answers is None:
                result = real(*args, **kwargs)
            else:
                result = next(self.answers)
            self.calls.append((again(real, result, args, kwargs) if self.booked else 0.0, result))
            return result
        return priced

    def _twice(self, name, rule):
        def run(ws, ctx):
            if name == 'retirement_drawdown':
                self.saved, self.incomes = 0.0, {}
            if not (ctx.primary_retired and ws.sm_interest_deduction > 0):
                return rule(ws, ctx)
            without = copy.deepcopy(ws)
            for field, amount in self.incomes.items():
                setattr(without, field, amount)
            without.sm_interest_deduction = 0.0
            self.calls = []
            fired = rule(ws, ctx)
            first = self.calls
            self.calls, self.answers = [], iter([result for _, result in first])
            rule(without, ctx)
            left, self.answers = len(list(self.answers)), None
            assert not left and len(self.calls) == len(first), f'{name} took other steps'
            self.saved += sum(tax for tax, _ in self.calls) - sum(tax for tax, _ in first)
            if name == 'retirement_drawdown':
                self.incomes = {
                    field.name: getattr(without, field.name) for field in dataclasses.fields(ws)
                    if 'taxable_income' in field.name
                    and getattr(without, field.name) != getattr(ws, field.name)}
                # The rent is taxed before the withdrawals. This is what the engine took off.
                self.saved += ws.sm_interest_nondrawdown_tax_saving
            return fired
        return run
