"""Issue #516: ``decisions.disability`` and ``incomes[].disability_coverage`` ->
the income overrides the engine already folds.

A long-term disability needs no new state in the simulation. It is a dated
change in one person's income, which is what ``income_overrides`` express
(#674): over ``[from, to)`` an override replaces one income, and on every other
day that income is paid. The benefits of all the person's plans are on one of
their jobs, and the other jobs pay nothing meanwhile (#618). So the event
becomes, in order:

1. the waiting period of each plan: nothing is paid;
2. the rest of the disability: each plan pays the lower of its replacement
   rate times the salary at the start and twelve times its monthly cap, per
   year;
3. an optional partial return: a reduced salary from each job;
4. then nothing more -- the salaries resume by themselves.

Each override carries ``taxable``. A benefit is taxable or tax-free under ITA
s.6(1)(f) depending on who pays the premium; the fold keeps a tax-free benefit
out of taxable income and adds it to after-tax income.

Everything that cannot be expressed is refused, never guessed (DP#32): an event
for a person whose coverage is not declared, a taxability that contradicts the
premium payer, a start before ``as_of``, a person who is not the primary or
the spouse, or an income scenario that would replace the same person's
overrides.
"""
from __future__ import annotations

import calendar
from datetime import date
from typing import Any, Dict, List, Optional

from contract_errors import ContractAdaptationError
from member_config import pay_growth

#: ``premium_payer`` -> the only taxability ITA s.6(1)(f) allows for it.
_TAXABLE_FOR_PAYER = {"employer": True, "employee": False}


def add_months(d: date, months: int) -> date:
    """``d`` moved forward by whole months; a day past the end of the target
    month is clamped to its last day (January 31 + 1 month = February 28)."""
    month_index = d.month - 1 + months
    year = d.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(d.day, calendar.monthrange(year, month)[1]))


def disability_start(birth_date: str, age: int) -> date:
    """The person's birthday at ``age`` (DP#1: derived from the stored birth
    date). A February 29 birthday falls on February 28 in a common year."""
    born = date.fromisoformat(birth_date)
    year = born.year + age
    return date(year, born.month,
                min(born.day, calendar.monthrange(year, born.month)[1]))


def declared_event(doc: Dict) -> Optional[Dict]:
    """The declared event, or None. ``decisions.disability`` is optional, and
    ``null`` is its explicit spelling of "none"."""
    return doc["decisions"].get("disability")


def validate_disability_event(doc: Dict, primary_id: str,
                              spouse_id: Optional[str]) -> None:
    """Refuse an event the engine cannot carry, before any mapping."""
    event = declared_event(doc)
    if event is None:
        return
    person = event["person"]
    if person not in (primary_id, spouse_id):
        raise ContractAdaptationError(
            f"decisions.disability names person {person!r}, who is neither the "
            f"primary ({primary_id!r}) nor the spouse ({spouse_id!r}). A "
            f"disability event can only reach those two today (issue #516)."
        )
    own_income_ids = {inc["id"] for p in doc["people"] if p["id"] == person
                      for inc in p.get("incomes", [])}
    for scenario in doc["decisions"]["income"]:  # schema-required (may be [])
        hit = sorted({ov["income_id"] for ov in scenario["overrides"]} & own_income_ids)
        if hit:
            raise ContractAdaptationError(
                f"decisions.income[] scenario {scenario['id']!r} overrides "
                f"{hit} of {person!r}, who also has a decisions.disability "
                f"event. A scenario replaces that person's income overrides "
                f"wholesale, so it would erase the disability in every "
                f"run of that scenario. Declare one or the other (issue #516)."
            )


def _salary(job: Dict, growth: float, as_of: date, year: int) -> float:
    """What the projection pays for ``job`` in calendar ``year``, at the yearly rate."""
    return job["amount"] * pay_growth(job["from"] > as_of.isoformat(), growth,
                                      year - as_of.year)


def _active_employment(person: Dict, on: date) -> List[Dict]:
    on_iso = on.isoformat()
    return [inc for inc in person.get("incomes", [])
            if inc["kind"] == "employment"
            and inc["from"] <= on_iso
            and (inc["to"] is None or inc["to"] > on_iso)]


def _coverage(person_id: str, inc: Dict) -> Optional[Dict]:
    if "disability_coverage" not in inc:
        raise ContractAdaptationError(
            f"decisions.disability is declared for {person_id!r}, but their "
            f"employment income {inc['id']!r} does not declare "
            f"disability_coverage. State the plan, or null if the job has none: "
            f"a missing coverage is never read as no coverage (issue #516, DP#32)."
        )
    cov = inc["disability_coverage"]
    if cov is not None and cov["taxable"] is not _TAXABLE_FOR_PAYER[cov["premium_payer"]]:
        raise ContractAdaptationError(
            f"incomes[{inc['id']!r}].disability_coverage declares taxable="
            f"{cov['taxable']} with premium_payer={cov['premium_payer']!r}. Under "
            f"ITA s.6(1)(f) the benefit is taxable when the employer pays the "
            f"premium and tax-free when the employee pays all of it (issue #516)."
        )
    return cov


def disability_overrides(doc: Dict, person_id: str) -> List[Dict[str, Any]]:
    """The income overrides the event puts on ``person_id``, or ``[]``
    when no event is declared for that person."""
    event = declared_event(doc)
    if event is None or event["person"] != person_id:
        return []
    person = next(p for p in doc["people"] if p["id"] == person_id)
    as_of = date.fromisoformat(doc["as_of"])
    growth = doc["assumptions"]["salary_growth"]
    start = disability_start(person["birth_date"], event["start_age"])
    if start < as_of:
        raise ContractAdaptationError(
            f"decisions.disability starts on {start.isoformat()} (age "
            f"{event['start_age']} of {person_id!r}), before as_of "
            f"{as_of.isoformat()}. A disability already in pay cannot be "
            f"declared today: the engine does not model it (issues #516, "
            f"#620)."
        )
    # Issue #599: nothing says yet whether a disability stops a business too.
    for inc in person.get("incomes", []):
        if inc["kind"] == "self_employment" and (
                inc["to"] is None or inc["to"] > start.isoformat()):
            raise ContractAdaptationError(
                f"decisions.disability starts on {start.isoformat()} for {person_id!r}, "
                f"whose self-employment income {inc['id']!r} has no end before that day. "
                f"The document can't say whether the disability stops this business, so the "
                f"two can't be projected together. Remove the disability, or end the income "
                f"on or before {start.isoformat()} (issue #599)."
            )
    # duration_months >= 1 and the partial return's bounds are the schema's,
    # which to_internal_config checks on every call, swept values included.
    end = add_months(start, event["duration_months"])
    jobs = _active_employment(person, start)
    if not jobs:
        raise ContractAdaptationError(
            f"decisions.disability starts on {start.isoformat()}, when "
            f"{person_id!r} has no employment income in effect. A disability "
            f"replaces a salary; with none there is nothing for it to stop "
            f"(issue #516)."
        )
    partial = event["partial_return"]
    back = end if partial is None else add_months(end, partial["months"])
    for inc in person["incomes"]:
        if inc["kind"] == "employment" and start.isoformat() < inc["from"] < back.isoformat():
            raise ContractAdaptationError(
                f"The job {inc['id']!r} of {person_id!r} starts on {inc['from']}, during "
                f"their decisions.disability, which runs from {start.isoformat()} to "
                f"{back.isoformat()}. The document can't say whether they start it while "
                f"disabled. Move the disability, or the start of the job (issue #516)."
            )

    # Each plan pays from the end of its own waiting period to the end of the
    # event. Cut the event at every date a payment starts, and sum the plans
    # paying over each piece.
    plans = []
    for inc in jobs:
        cov = _coverage(person_id, inc)
        if cov is None:
            continue
        pays_from = start.toordinal() + cov["waiting_period_days"]
        benefit = min(cov["replacement_rate"] * _salary(inc, growth, as_of, start.year),
                      cov["monthly_cap"] * 12)
        plans.append((date.fromordinal(pays_from), benefit, cov["taxable"]))
    taxability = {taxable for _, _, taxable in plans}
    if len(taxability) > 1:
        raise ContractAdaptationError(
            f"{person_id!r} has disability plans whose benefits are taxed "
            f"differently. Two concurrent benefits with different tax treatment "
            f"are not modelled (issue #516)."
        )
    taxable = taxability.pop() if taxability else True
    cuts = sorted({start, end} | {d for d, _, _ in plans if start < d < end})
    benefits: List[Dict[str, Any]] = []
    for lo, hi in zip(cuts, cuts[1:]):
        amount = sum(b for d, b, _ in plans if d <= lo)
        if benefits and benefits[-1]["amount"] == amount:
            benefits[-1]["to"] = hi.isoformat()
            continue
        benefits.append({"kind": "other", "amount": amount, "from": lo.isoformat(),
                         "to": hi.isoformat(), "taxable": taxable})
    paying = next((inc for inc in jobs if inc["disability_coverage"] is not None), jobs[0])
    overrides = [{**benefit, "income_id": paying["id"]} for benefit in benefits]
    overrides += [{"kind": "other", "amount": 0.0, "from": start.isoformat(),
                   "to": end.isoformat(), "taxable": True, "income_id": inc["id"]}
                  for inc in jobs if inc is not paying]

    if partial is not None:
        returning_to = _active_employment(person, end)
        if not returning_to:
            raise ContractAdaptationError(
                f"decisions.disability.partial_return starts on {end.isoformat()}, "
                f"when {person_id!r} has no employment income in effect: there is "
                f"no salary to return to a fraction of (issue #516)."
            )
        overrides += [{"kind": "employment",
                       "amount": partial["salary_fraction"] * _salary(
                           inc, growth, as_of, end.year),
                       "from": end.isoformat(), "to": back.isoformat(),
                       "taxable": True, "income_id": inc["id"]}
                      for inc in returning_to]
    return overrides


def refuse_past_retirement(person_id: str, overrides: List[Dict],
                           birth_year: Optional[int], retirement_age: int) -> None:
    """Refuse a disability that reaches the person's retirement.

    The fold treats a member as retired for the whole calendar year in which
    they reach ``retirement_age`` and stops all of their income from then on,
    benefits included. A benefit or partial return reaching that year would
    therefore be dropped without a word (DP#32). A plan that pays to the
    retirement age is the usual case, so the event must end before it."""
    if not overrides:
        return
    retires = date(birth_year + retirement_age, 1, 1)
    last = max(date.fromisoformat(s["to"]) for s in overrides)
    if last > retires:
        raise ContractAdaptationError(
            f"decisions.disability for {person_id!r} runs to {last.isoformat()}, "
            f"past {retires.isoformat()}, when the engine retires them (age "
            f"{retirement_age}) and stops all their income, benefits included. "
            f"Shorten the event or its partial return, or move the retirement "
            f"age (issue #516)."
        )
