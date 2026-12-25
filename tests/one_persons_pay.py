"""One fabricated person's pay for one year, for the tests of ``member_income``."""
from member_config import snapshot_pay
from member_income import member_year_income


def job(amount, start="2015-01-01", end=None, *, name="job", state="held"):
    """A job as the loader writes it."""
    return {"id": name, "kind": "employment", "amount": amount, "expenses_annual": None,
            "from": start, "to": end, "at_snapshot": state}


def pay_of(*jobs, overrides=(), year=2026, growth=0.0, index=0):
    """The year's figures. An override replaces the first job unless it names another."""
    return member_year_income(
        {"role": "primary", "gross_income": snapshot_pay(jobs), "incomes": list(jobs),
         "income_overrides": [{"income_id": jobs[0]["id"], **o} for o in overrides]},
        year, growth, index)


def incomes_at(member, state):
    """``(amount, from, to)`` of each of the person's incomes in that state at the snapshot."""
    return [(i["amount"], i["from"], i["to"])
            for i in member.get("incomes", []) if i["at_snapshot"] == state]


def paid_instead(amount, start="2026-01-01", end=None, *, income_id=None, kind="employment"):
    """An override. Without an ``income_id`` it replaces the one undated salary of a
    configuration that gives a person's pay as ``gross_income`` alone."""
    return {"income_id": income_id, "kind": kind, "amount": amount,
            "expenses_annual": None, "from": start, "to": end}
