"""What one person is paid in one calendar year, from their dated incomes.

Below the simulation layer (DP#25): the yearly and monthly folds read a person's pay here,
and so does the pension estimate of each plan. Pure functions (DP#3).
"""

from dataclasses import replace
from datetime import date
from typing import Dict, List, NamedTuple, Optional

from member_config import pay_growth, self_employment_net_amount, snapshot_pay
from simulation_config import SimulationConfig


class MemberYearIncome(NamedTuple):
    """One person's income figures for one calendar year (issue #492)."""
    income: float           # taxable
    earned: float           # the RRSP-room base (ITA s.146(1) kinds only)
    self_employment: float  # the #978 contribution-stack base, net of expenses
    shock: bool             # #761: the overrides pay less than what they replace
    tax_free: float         # #516: tax-free benefits, added after tax


def _days(start: str, end: Optional[str], calendar_year: int) -> int:
    """The days ``[start, end)`` shares with the year. ``end`` None has no end."""
    first = max(date.fromisoformat(start), date(calendar_year, 1, 1))
    last = date(calendar_year + 1, 1, 1)
    if end is not None:
        last = min(last, date.fromisoformat(end))
    return max(0, (last - first).days)


def _yearly_amount(entry: Dict) -> float:
    """An income or override's yearly amount, which for a business is net of expenses."""
    return (self_employment_net_amount(entry) if entry['kind'] == 'self_employment'
            else entry['amount'])


def _incomes(member: Dict) -> List[Dict]:
    """The person's declared incomes. A configuration written by hand may give the pay as
    ``gross_income`` alone: it is then one salary without a name or dates."""
    if 'incomes' in member:
        declared = snapshot_pay(member['incomes'])
        if abs(member['gross_income'] - declared) > 0.005:
            raise ValueError(
                f"The gross_income of {member['role']!r} is {member['gross_income']:,.2f} a "
                f"year, but the incomes they have at the snapshot add up to {declared:,.2f}. "
                f"The projection pays the incomes. To change someone's pay, change an income "
                f"or add an entry to income_overrides (issue #618).")
        return member['incomes']
    if 'gross_income' not in member:
        return []
    return [{'id': None, 'kind': 'employment', 'amount': member['gross_income'],
             'expenses_annual': None, 'from': '0001-01-01', 'to': None,
             'at_snapshot': 'held'}]


def _overrides_by_income(member: Dict, incomes: List[Dict]) -> Dict[Optional[str], List[Dict]]:
    """``member['income_overrides']`` under the ``income_id`` each replaces. An override of an
    unknown income is refused, and so are two of one income on the same day: paying only one
    of them, or neither, would lose money without a word (DP#32). Two incomes with one id
    are refused too."""
    found: Dict[Optional[str], List[Dict]] = {}
    for income in incomes:
        if income['id'] in found:
            raise ValueError(
                f"{member['role']!r} has two incomes with the id {income['id']!r}, so an "
                f"override of one would replace both. Give each income its own id "
                f"(issue #618).")
        found[income['id']] = []
    for override in sorted(member.get('income_overrides', []), key=lambda o: o['from']):
        name = override.get('income_id')
        if name not in found:
            raise ValueError(
                f"An income override names {name!r}, which {member['role']!r} doesn't have. "
                f"Their incomes: {list(found)} (issue #618).")
        if found[name]:
            before = found[name][-1]
            if before['to'] is None or before['to'] > override['from']:
                until = 'with no end' if before['to'] is None else f"to {before['to']}"
                raise ValueError(
                    f"The income {name!r} is replaced twice at the same time: from "
                    f"{before['from']} {until}, and from {override['from']}. Change the from "
                    f"and to dates of these overrides in decisions.income[] so that they "
                    f"don't overlap (issue #674).")
        found[name].append(override)
    return found


def member_year_income(member: Dict, calendar_year: int, salary_growth: float,
                       year_index: int) -> MemberYearIncome:
    """Every income figure the folds read for one person and one year (issue #492).

    Each of ``member['incomes']`` is paid by day count on its own dates, beside the others
    (#618). An entry of ``member['income_overrides']`` is paid in place of the income it
    names, on the override's dates. Outside them that income is paid as if there had been no
    override. Each amount grows from its own start (#619). DP#1: the source of truth is the
    dates.

    Only an override that pays less than what it replaces is a shock (#761). A new job isn't
    one, and neither is an end date that the household declared.
    """
    # DP#25: ITA s.146(1) is Canadian tax law, imported lazily.
    from countries.canada.earned_income import is_earned_income

    days_in_year = _days(f'{calendar_year}-01-01', None, calendar_year)
    incomes = _incomes(member)
    overrides = _overrides_by_income(member, incomes)

    def grown(entry: Dict) -> float:
        return pay_growth(entry['kind'], entry['from'], salary_growth, calendar_year,
                          calendar_year - year_index)

    paid = []
    replaced = replacing = tax_free = 0.0
    for income in incomes:
        amount = _yearly_amount(income) * grown(income)
        days = _days(income['from'], income['to'], calendar_year)
        for override in overrides[income['id']]:
            ends = [end for end in (income['to'], override['to']) if end is not None]
            covered = _days(max(income['from'], override['from']),
                            min(ends) if ends else None, calendar_year)
            days -= covered
            replaced += amount * (covered / days_in_year)
            pays = _yearly_amount(override) * grown(override) * (
                _days(override['from'], override['to'], calendar_year) / days_in_year)
            if override.get('taxable') is False:
                tax_free += pays
            else:
                replacing += pays
                paid.append((override['kind'], pays))
        paid.append((income['kind'], amount * (days / days_in_year)))
    return MemberYearIncome(
        income=sum((pay for _, pay in paid), 0.0),
        earned=sum((pay for kind, pay in paid if is_earned_income(kind)), 0.0),
        self_employment=sum((pay for kind, pay in paid if kind == 'self_employment'), 0.0),
        shock=replacing < replaced - 1e-6,
        tax_free=tax_free,
    )


def with_income_overrides(members: List[Dict], overrides: Dict[str, List[Dict]]) -> List[Dict]:
    """``members`` with a scenario's overrides, given by role. A role that isn't there, or
    has none, keeps its pay as declared (DP#18, #665). The input isn't changed."""
    unknown = set(overrides) - {m['role'] for m in members}
    if unknown:
        raise ValueError(f"An income scenario overrides the pay of {sorted(unknown)}, and the "
                         f"household has nobody in that role.")
    return [{**m, 'income_overrides': overrides[m['role']]} if overrides.get(m['role']) else m
            for m in members]


def with_pension_estimates(config: SimulationConfig) -> SimulationConfig:
    """``config`` with each QPP or CPP pension estimated for this plan (#830, #832).

    Each compared plan has its own retirement age and salary. So the estimate counts what
    this projection pays the person for work, from the first projected year until the
    retirement age or 65, after the earnings the document declares (``cpp_estimate_from``).
    An amount from a statement, and a pension already paid, have no such facts and are left
    alone. Pure (DP#3): the loaded ``config`` isn't changed.
    """
    if not any('cpp_estimate_from' in m for m in config.family_members):
        return config
    # DP#25: the plans' rules live in the jurisdiction module, imported lazily.
    from countries.canada.cpp_estimator import estimate_with_pay
    from countries.canada.retirement_transition import (
        is_retired, DEFAULT_RETIREMENT_AGE,
    )
    members = []
    for member in config.family_members:
        if 'cpp_estimate_from' in member:
            facts = member['cpp_estimate_from']
            born, start = member['birth_year'], config.start_year
            age = member.get('retirement_age', DEFAULT_RETIREMENT_AGE)
            pay = {
                year: member_year_income(member, year, config.salary_growth, year - start).earned
                for year in range(start, born + 66) if not is_retired(born, age, year)}
            member = {**member, 'cpp_monthly_estimated': estimate_with_pay(facts, pay)}
        members.append(member)
    return replace(config, family_members=members)
