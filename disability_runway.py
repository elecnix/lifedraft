"""Issue #516: how long a household's own money lasts through a declared
disability, next to how long it lasts with the coverage it has.

The runway itself is #758's (``runway.compute_runway``): months from a shock
date to the first ruined year, read off the solvency rule's own per-year
verdict. This module asks it twice about the same event, measured from the
disability's start date:

* ``with_coverage`` -- the contract as declared: no salary, the plans' benefits
  after their waiting periods, the partial return if any;
* ``self_funded`` -- the same event with every plan of the disabled person set
  to null: no salary and no benefit, so only the reserve and the portfolio pay.
  This is the household's answer to "how long do we last before any benefit
  arrives", to read against ``waiting_period_days``.

Both runs use the declared configuration (the contract's own strategy), not an
optimizer winner: the question is about the household's money, not about a
ranking. ``runway_months`` None with ``engaged`` True means the household never
ruins within the horizon; ``engaged`` False means that a year went unchecked or
its living costs are unknown, and no figure may be read (DP#32). Each run has its
own flag, because a ruin counts even without a budget and only one may have it (#625).
"""
from __future__ import annotations

import copy
from datetime import date
from typing import Dict, Optional

import input_contract
from contract_disability import declared_event, disability_start
from countries.canada.adapter import CanadaAdapter
from runway import compute_runway
from simulation import FamilySimulation
from simulation_config import SimulationConfig


def _runway(doc: Dict, start: date) -> Dict:
    cfg = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    results = FamilySimulation(cfg, adapter=CanadaAdapter(cfg)).run()
    return compute_runway(results, shock_date=start, start_year=cfg.start_year).to_dict()


def _waiting_period_days(person: Dict, start: date) -> Optional[int]:
    """The shortest waiting period among the person's plans in effect at the
    start, or None when no plan covers them (no benefit ever arrives)."""
    on = start.isoformat()
    days = [inc["disability_coverage"]["waiting_period_days"]
            for inc in person.get("incomes", [])
            if inc["kind"] == "employment" and inc["from"] <= on
            and (inc["to"] is None or inc["to"] > on)
            and inc.get("disability_coverage") is not None]
    return min(days) if days else None


def disability_runway(doc: Dict) -> Dict:
    """The runway pair for the contract's declared disability. Raises
    ValueError when the contract declares none: there is nothing to measure."""
    event = declared_event(doc)
    if event is None:
        raise ValueError("the contract declares no decisions.disability event")
    person = next(p for p in doc["people"] if p["id"] == event["person"])
    start = disability_start(person["birth_date"], event["start_age"])
    bare = copy.deepcopy(doc)
    for p in bare["people"]:
        if p["id"] == event["person"]:
            for inc in p.get("incomes", []):
                if "disability_coverage" in inc:
                    inc["disability_coverage"] = None
    with_coverage = _runway(doc, start)
    self_funded = _runway(bare, start)
    return {
        "start": start.isoformat(),
        "waiting_period_days": _waiting_period_days(person, start),
        "with_coverage": with_coverage,
        "self_funded": self_funded,
    }


def sweep_row_fields(doc: Dict) -> Dict:
    """The disability facts a sweep row publishes, or ``{}`` when the
    contract declares no event (DP#16: the fields appear with their trigger)."""
    if declared_event(doc) is None:
        return {}
    rw = disability_runway(doc)
    return {
        "disability_start": rw["start"],
        "disability_waiting_period_days": rw["waiting_period_days"],
        "disability_runway_engaged": rw["with_coverage"]["engaged"],
        "disability_runway_unengaged_reason": rw["with_coverage"]["unengaged_reason"],
        "disability_runway_months": rw["with_coverage"]["runway_months"],
        "disability_self_funded_runway_engaged": rw["self_funded"]["engaged"],
        "disability_self_funded_runway_unengaged_reason":
            rw["self_funded"]["unengaged_reason"],
        "disability_self_funded_runway_months": rw["self_funded"]["runway_months"],
        "disability_self_funded_stress_begins_months":
            rw["self_funded"]["stress_begins_months"],
    }
