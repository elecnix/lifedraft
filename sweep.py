#!/usr/bin/env python3
"""Generalized sensitivity sweeps (issue #771).

``sensitivity.sweeps`` is a GENERAL map ``{ contract-path -> [values] }``. For
each declared path the sweep sets that leaf to each value in a fresh copy of the
contract document, re-maps the copy to the engine's internal config, runs the
optimizer, and records the objective the optimizer reaches AND the first
decumulation-shortfall year (#707/#770) for that value. That makes "how does the
answer change as X varies?" expressible IN the contract, for any leaf X -- not
just the three axes the schema used to hard-code (#771's whole point).

Three properties this module exists to guarantee:

* **A path that does not resolve fails loudly, naming the path** (DP#32). A
  mistyped ``assumptions.retirement.spendign_target`` must raise
  :class:`SweepPathError` naming the bad path, never silently produce a
  single-point run that looks like a sweep -- that silent no-op is precisely the
  "engine substitutes nothing" defect this repo exists to kill (#591/#593/DP#18).
  A leaf is only settable if it ALREADY EXISTS in the document: inventing a new
  key would be an overlay written to a key nothing reads.

* **The three legacy axes are sugar over the SAME resolver** (DP#9 -- no second
  spelling of a sweep path). ``investment_return`` / ``mortgage_rate`` /
  ``savings_rate`` are aliases for the canonical contract path(s) they always
  meant; there is no separate hardcoded per-axis code path. A legacy axis that
  cannot resolve on THIS household (e.g. ``mortgage_rate`` with no mortgage
  liability) fails loudly too.

* **A row's drawdown facts NAME the candidate they describe** (issue #386).
  ``run_optimization`` RANKS candidates and this module used to read
  ``results[0]`` -- the objective's argmax -- and publish its shortfall summary as
  though it described the swept axis. An argmax need not vary monotonically in
  the swept value: adjacent values can select different winners, so the published
  sequence could move in either direction and nothing in the row said which
  candidate it quoted. Every row now carries BOTH families, each keyed by the
  candidate it came from:

  * ``plan_*`` -- the PASS-1 candidate the optimizer ranks first on the contract
    **as declared**, held constant across the sweep (DP#5: anchor the decision,
    overlay the sensitivity). The decision is frozen -- including the
    household's own declared drawdown order, which pass 2 (#618) exists to search
    around -- so these facts move with the swept axis ALONE; this is the frontier
    a reader locates.
  * ``winner_*`` -- whatever the objective ranks first at that value, WITH its
    identity (``strategy`` / ``drawdown_order_id`` / ``draw_fraction``), so a
    reader can see when adjacent rows stopped describing the same plan.

  Each family carries BOTH verdicts the optimizer attaches to a ranked row
  (issue #499): the drawdown's (``<prefix>_exhausted`` and its shortfall years,
  from ``drawdown_shortfall``) and the solvency identity's
  (``<prefix>_solvency_engaged``, ``<prefix>_ruined``,
  ``<prefix>_first_ruin_year``, from ``solvency``). They answer different
  questions -- see ``decumulation.summarize_drawdown_shortfall`` (#491) -- and
  ``ruined`` is the one that brackets a sustainable level on any axis.

  A plan candidate missing from a value's ranking is reported as
  ``plan_present = False`` -- an explicit absence, never a silently substituted
  winner (DP#32) -- and the table prints it as such rather than as a zero.

Pure functions (DP#3): :func:`run_sweeps` is a pure function of ``(doc,
objective)``; only the ``__main__`` CLI touches disk. The JSON-Pointer *set*
itself is delegated to the one shared implementation (``voi._with_value`` ->
``provenance.Provenance.with_value``), so this module adds a loud *validation*
layer, never a second pointer-set (DP#9). This mirrors ``voi.sweep`` (#661),
which does the same set-leaf/re-map/score dance to price value-of-information;
the difference is the axis set (an author's declared ``sensitivity.sweeps`` here
vs. every uncertain leaf there) and the reported facts (objective + shortfall
year here vs. the objective spread there).

**Grids (issue #526) are the two-axis sibling of a sweep.** A sweep varies ONE
path and holds every other value at what the contract declares -- the right
default, and also why a genuinely two-dimensional question could not be asked
from the document: *"if I stop working at age x and spend y a year, what is
left?"* is two axes, and two one-axis sweeps give the answer along each axis
and say nothing about the interaction, which is the whole question (the
frontier moves with the spending level). ``sensitivity.grids`` declares the
axes and their values, and :func:`run_grids` crosses them into one row per
CELL:

* **each row names the cell it came from** (``cell``: the axis values that
  produced it). A row that did not say which of the nine it was could not tell
  a reader where the plan breaks.
* **each row carries the SAME fact fields a sweep row carries** -- the same
  ``plan_*``/``winner_*`` families, the same objective/after-tax-estate/
  solvency/exhaustion spellings -- so a reader compares the two outputs without
  relearning the vocabulary.
* **the product of the declared values is bounded** by :data:`MAX_GRID_CELLS`:
  nine cells are a table, nine hundred are an accident. The refusal names both
  the requested cell count and the limit.

A grid's axis is a sweep axis: it resolves through the SAME
:func:`_expand_axis`/:func:`_prepare_axis` resolver (DP#9 -- no second
spelling of "which leaf does this name mean"), so ``retirement_age.p1`` and the
three legacy short-names work on either. Two axes that expand to the SAME leaf
are refused: the second assignment would silently overwrite the first, which is
precisely a cell whose declared value never reached the run (DP#32).
"""
from __future__ import annotations

import math
from itertools import product
from typing import Any, Dict, List, Optional, Tuple

import disability_runway
import input_contract
from dollars import at_document_date
from model_fidelity import amounts_lines, comparison_dollars
import voi
from decumulation import summarize_drawdown_shortfall, shortfall_of
from liquidation_waterfall import solvency_of, summarize_solvency
from objective import EACH_YEARS_DOLLARS, LAST_YEAR_DOLLARS, MAX_NET_BENEFIT, ObjectiveFunction
from optimize import run_optimization
from simulation_config import SimulationConfig
import contract_schema


class SweepPathError(ValueError):
    """A declared sweep path does not resolve to an existing contract leaf.

    Raised loudly, naming the offending path, rather than letting a mistyped or
    inapplicable path silently collapse a sweep into a single-point run (DP#32).
    """


class GridError(ValueError):
    """A declared ``sensitivity.grids`` entry is malformed or over the cell bound.

    Deliberately NOT a :class:`SweepPathError`: an axis that does not resolve is
    a path problem and keeps that class (a grid axis goes through the same
    resolver as a sweep axis), while a declaration with two axes and one value
    list -- or one asking for 900 cells -- is a problem with the GRID itself.
    Both are loud, which is the property that matters (DP#32).
    """


#: The product bound on one declared grid (issue #526). Every cell is a full
#: optimizer pass, so the cost of a declaration is linear in the product of its
#: axis lengths and nothing about the document limits it: a careless declaration
#: of ten values on each of two axes is 100 runs, and three axes of ten is 1000.
#: 81 is a 9x9 table -- wider than any question this format answers by hand --
#: and a refusal past it names both the requested count and this number, so the
#: author can see how far over they are instead of guessing. Deliberately a
#: NUMBER, not a heuristic: a bound nobody can read off the constant is not a
#: guarantee.
MAX_GRID_CELLS = 81


# ── Legacy-axis sugar (DP#9) ────────────────────────────────────────────────
# The three names the schema used to hard-code are now aliases for the canonical
# contract path(s) they always meant. `investment_return`/`savings_rate` each
# resolve to exactly one scalar leaf; `mortgage_rate` broadcasts to EVERY
# mortgage liability's rate (a household may carry more than one mortgage against
# the same or different charges -- returning the first match would silently drop
# the rest, the exact "returned the first match" trap AGENTS.md lists). All three
# go through the same resolver as any author-written path below; nothing about
# them is special once expanded.

_SCALAR_ALIASES = {
    "investment_return": "assumptions.return_model.rate",
    "savings_rate": "assumptions.savings_rate",
}


#: Issue #517: ``retirement_age.<person_id>`` sweeps one person's retirement
#: age. The contract declares it as ``decisions.retirement_age[]`` candidates,
#: and the adapter reads the first; the axis sets the person's whole
#: ``candidate_ages`` list to ``[value]`` so the swept age is the one the run
#: uses, never a candidate beside a stale first one.
_RETIREMENT_AGE_AXIS = "retirement_age."


def _axis_value(axis: str, value: Any) -> Any:
    """The value written at the axis's path(s) for one swept value."""
    return [value] if axis.startswith(_RETIREMENT_AGE_AXIS) else value


def _expand_axis(doc: Dict, axis: str) -> List[str]:
    """Expand a sweep key into the concrete dotted contract path(s) it sets.

    A legacy short-name is sugar (one or more canonical paths); anything else is
    taken literally (a dotted path or an RFC-6901 JSON Pointer). Raises
    :class:`SweepPathError` for a legacy axis that has no target on THIS
    household (e.g. ``mortgage_rate`` with no mortgage) -- an inapplicable axis
    is a loud error, not an empty sweep (DP#32)."""
    if axis in _SCALAR_ALIASES:
        return [_SCALAR_ALIASES[axis]]
    if axis.startswith(_RETIREMENT_AGE_AXIS):
        person = axis[len(_RETIREMENT_AGE_AXIS):]
        paths = [f"decisions.retirement_age.{i}.candidate_ages"
                 for i, cand in enumerate(doc["decisions"]["retirement_age"])
                 if cand["person"] == person]
        if len(paths) != 1:
            raise SweepPathError(
                f"sweep axis {axis!r} does not resolve: decisions.retirement_age "
                f"declares {len(paths)} candidacies for person {person!r}, and the "
                f"axis needs exactly one to pin. Declare that person's "
                f"retirement_age candidacy first (issue #517, DP#32)."
            )
        return paths
    if axis == "mortgage_rate":
        paths = [
            f"liabilities.{i}.rate"
            for i, liab in enumerate(doc.get("liabilities", []))
            if liab.get("kind") == "mortgage"
        ]
        if not paths:
            raise SweepPathError(
                "sweep axis 'mortgage_rate' does not resolve: this household "
                "declares no liability of kind 'mortgage' to sweep the rate of. "
                "Sweep a specific liability's rate by its path "
                "(e.g. 'liabilities.0.rate') instead."
            )
        return paths
    return [axis]


# ── Path resolution + validation (DP#32) ────────────────────────────────────


def _to_pointer(path: str) -> str:
    """A dotted path or an already-RFC-6901 JSON Pointer -> a JSON Pointer.

    ``assumptions.retirement.spending_target`` -> ``/assumptions/retirement/
    spending_target``; ``liabilities.0.rate`` -> ``/liabilities/0/rate``. A path
    already starting with ``/`` is taken as a pointer verbatim."""
    if path.startswith("/"):
        return path
    return "/" + "/".join(path.split("."))


def resolve_leaf(doc: Dict, path: str) -> Tuple[Any, Any]:
    """Return ``(container, key)`` for an EXISTING leaf at ``path``.

    Walks the document to the leaf's parent container and confirms the final
    key/index is already present. Raises :class:`SweepPathError` -- naming the
    full path and the segment that failed -- if any segment is missing, indexes
    past a list, or the final leaf does not already exist. Requiring prior
    existence is deliberate: a sweep may only vary a value the household actually
    declared, never invent a new key the engine would ignore (DP#18/DP#32)."""
    pointer = _to_pointer(path)
    # A dotted/pointer path always yields at least one token (an empty path maps
    # to the single empty token ''), so a missing/empty final key falls through
    # to the "key absent" failure below with the path named -- no empty-list case
    # to special-case.
    tokens = [t.replace("~1", "/").replace("~0", "~") for t in pointer.split("/")[1:]]

    node: Any = doc
    for depth, token in enumerate(tokens[:-1]):
        node = _descend(node, token, path)
        if node is _MISSING:
            failed = "/".join(tokens[: depth + 1])
            raise SweepPathError(
                f"sweep path {path!r} does not resolve: no contract leaf at "
                f"/{failed}. Fix the path or remove the sweep (DP#32: a mistyped "
                f"path must not silently produce a single-point run)."
            )

    last = tokens[-1]
    if isinstance(node, list):
        idx = _as_index(last, path)
        if idx is None or not (0 <= idx < len(node)):
            raise SweepPathError(
                f"sweep path {path!r} does not resolve: index {last!r} is out of "
                f"range for the {len(node)}-element list at "
                f"/{'/'.join(tokens[:-1])} (DP#32)."
            )
        return node, idx
    if isinstance(node, dict):
        if last not in node:
            raise SweepPathError(
                f"sweep path {path!r} does not resolve: key {last!r} is absent "
                f"from the object at /{'/'.join(tokens[:-1])}. Fix the path or "
                f"remove the sweep (DP#32: a mistyped path must not silently "
                f"produce a single-point run)."
            )
        return node, last
    raise SweepPathError(
        f"sweep path {path!r} does not resolve: /{'/'.join(tokens[:-1])} is a "
        f"scalar, not a container that can hold {last!r} (DP#32)."
    )


_MISSING = object()


def _descend(node: Any, token: str, path: str) -> Any:
    if isinstance(node, dict):
        return node.get(token, _MISSING)
    if isinstance(node, list):
        idx = _as_index(token, path)
        if idx is None or not (0 <= idx < len(node)):
            return _MISSING
        return node[idx]
    return _MISSING


def _as_index(token: str, path: str) -> Optional[int]:
    try:
        return int(token)
    except (TypeError, ValueError):
        return None


# ── The sweep ───────────────────────────────────────────────────────────────


# The ``drawdown_order_id`` ``run_optimization`` stamps on every PASS-1 row: the
# row priced at the household's OWN configured drawdown order
# (``optimize.py``'s pass-1 loop; the same id ``scenario_discovery
# .discover_drawdown_orders`` gives its gated-off single candidate). Pass 2 is the
# #618 search: it re-runs every pass-1 row under OTHER orders and renames
# the row ``"<strategy> + <order label>"``. Used below to keep the anchored plan
# a pass-1 candidate -- see :func:`_anchor_identity`.
_CONFIGURED_DRAWDOWN_ORDER_ID = "configured"


def _candidate_identity(result: Dict) -> Optional[Tuple[Any, Any, Any]]:
    """The identity that names ONE candidate across swept values (issue #386).

    ``(strategy, drawdown_order_id, draw_fraction)`` -- the three fields
    ``run_optimization`` stamps on every ranked result (the accumulation
    strategy's name, the pass-2 drawdown order's id, and the #735 draw
    fraction).

    The guard is on the row's NAME, not on an optional block, and the identity is
    built before it is returned: a row with no ``strategy`` name cannot be NAMED
    as one candidate, and a tuple of Nones would otherwise match another unnamed
    row by accident. That distinction is also why this is not the shape of the
    "optional block, then one key" read ``asset_location_optimize
    ._cross_member_sleeve`` performs (DP#32) -- a blind-rename clone detector
    paired the two on shape alone before this was made explicit."""
    strategy = result.get("strategy")
    identity = (strategy, result.get("drawdown_order_id"), result.get("draw_fraction"))
    return identity if strategy is not None else None


def _anchor_identity(doc: Dict, objective: Optional[ObjectiveFunction]):
    """The PLAN's identity: the PASS-1 candidate the optimizer ranks first on the
    contract AS DECLARED (issue #386, DP#5 ``anchor decisions, overlay
    sensitivities``).

    The anchor is the decision the model reaches on the household's OWN declared
    numbers; freezing it is what lets the ``plan_*`` facts move with the swept
    axis ALONE. Computed once per axis (once per report in :func:`run_sweeps`),
    never re-derived per swept value -- a per-value anchor would be the argmax
    again, which is the defect this exists to remove.

    It is deliberately the top-ranked PASS-1 row, not the overall winner: the
    household's ``assumptions.retirement.drawdown_order`` is a DECLARED
    arrangement, and pass 2 (#618) is the optimizer searching arrangements the
    household did not declare. Anchoring on a pass-2 row would make the plan
    itself an artifact of that search. Measured on the shipped example, the
    overall winner is a pass-2 row at every spend.

    Returns None when the declared run yields no pass-1 candidate at all, or a
    candidate carrying no name; :func:`_row` then reports the plan as ABSENT
    rather than substituting the winner (DP#32)."""
    internal = input_contract.to_internal_config(doc)
    results = run_optimization(internal, objective=objective,
                               include_year_by_year=False)  # score-only, #1058
    # Results arrive ``ranking_key``-ordered, so the FIRST pass-1 row is pass 1's
    # own winner -- the accumulation decision, read at the declared drawdown
    # order.
    for result in results:
        if result.get("drawdown_order_id") == _CONFIGURED_DRAWDOWN_ORDER_ID:
            return _candidate_identity(result)
    return None


def _row(doc: Dict, axis: str, path_group: List[str], value: Any,
         objective: Optional[ObjectiveFunction], anchor) -> Dict[str, Any]:
    """Set every concrete path for one swept value, re-map, optimize, and read
    the drawdown facts off BOTH the frozen plan and the value's winner.

    The optimizer already sorts its results ``ranking_key``-first, so a
    trajectory that went bankrupt sorts BELOW a solvent one regardless of
    headline score (#707); ``results[0]`` is therefore the answer the optimizer
    would report -- but it is an ARGMAX, and an argmax need not vary
    monotonically in the swept value (issue #386). So the frozen plan's facts
    (``plan_*``, found by ``anchor`` identity, not by rank) are published
    alongside the winner's, each under a name that says which it is.

    Each family carries two verdicts that answer different questions (#491,
    #499), and a row may set one without the other:

    * ``<prefix>_exhausted`` / ``<prefix>_first_shortfall_year`` /
      ``<prefix>_shortfall_years``: did retirement SPENDING stay unpaid
      after the yearly cash check (#805)?
    * ``<prefix>_ruined`` / ``<prefix>_first_ruin_year``: did any year leave a
      must-pay outflow -- spending, debt service, contributions, purchases,
      carrying costs, dated expenses, fees -- that the whole liquidation
      waterfall could not cover? Read it only with
      ``<prefix>_solvency_engaged`` True; False means it was not checked.

    A year ruined by a non-spending outflow while spending was met is
    ``ruined`` and not ``exhausted``. A gap that the emergency reserve, a credit
    facility or a sale paid is neither. Both folds count the final projected year like every other. To bracket a sustainable level on
    any axis, read ``ruined``. The full semantics sit on
    ``decumulation.summarize_drawdown_shortfall`` and
    ``liquidation_waterfall.summarize_solvency``."""
    doc_v, results = _run_doc(doc, [(axis, path, value) for path in path_group],
                              objective)
    return {"axis": axis, "value": value, **_facts(doc_v, results, anchor)}


def _with_values(doc: Dict, assignments: List[Tuple[str, str, Any]]) -> Dict:
    """A copy of ``doc`` with ``(axis, path, value)`` assignments applied."""
    for axis, path, value in assignments:
        # voi._with_value deep-copies, so the base doc is never mutated and each
        # path lands on the copy the previous one returned (DP#9: one shared
        # pointer-set implementation, not a second spelling here).
        doc = voi._with_value(doc, _to_pointer(path), _axis_value(axis, value))
    return doc


def _run_doc(doc: Dict, assignments: List[Tuple[str, str, Any]],
             objective: Optional[ObjectiveFunction]) -> Tuple[Dict, List[Dict]]:
    """Apply ``(axis, path, value)`` assignments to a COPY of ``doc``, re-map it,
    and return ``(mapped document, the optimizer's ranking)``. Its scores and estates
    are in dollars of the document's date (issue #649): rows that differ in inflation
    or in length end in years whose dollars buy different amounts.

    The ONE place a swept point becomes a run: a sweep row passes one axis and
    one value, a grid row (issue #526) passes every axis of its cell, and both
    land here, so a grid cell is priced by exactly the code path a sweep value
    is -- which is what makes the two outputs comparable rather than merely
    similarly shaped (DP#9)."""
    doc_v = _with_values(doc, assignments)
    internal = input_contract.to_internal_config(doc_v)
    results = run_optimization(internal, objective=objective,
                               include_year_by_year=False)  # score-only caller -- skip year_by_year serialization, #1058
    config = SimulationConfig.from_dict(internal)
    counted = MAX_NET_BENEFIT if objective is None else objective
    return doc_v, [{**result,
                    "objective_score": counted.at_document_date(
                        result.get("objective_score", result.get("net_benefit")), config),
                    "after_tax_estate": at_document_date(result["after_tax_estate"], config)}
                   for result in results]


def _facts(doc_v: Dict, results: List[Dict], anchor) -> Dict[str, Any]:
    """The fact fields ONE run contributes to a row -- shared verbatim by a sweep
    row and a grid row (issue #526), so the two outputs cannot drift apart into
    different vocabularies for the same facts.

    Both families, each keyed by the candidate it describes (issue #386): the
    frozen plan, found by IDENTITY and never by rank, and the value's winner.
    The plan is looked up by identity so a candidate absent from this run's
    ranking leaves the plan ABSENT (DP#32) instead of falling back to the
    winner; ``anchor is None`` means the contract's own declared run ranked no
    named candidate to freeze."""
    winner = results[0] if results else None
    plan = None
    if anchor is not None:
        plan = next((r for r in results if _candidate_identity(r) == anchor), None)
    return {
        # `plan_present` says whether the frozen candidate was RANKED here; the
        # plan's identity below is the anchor's either way, so a row whose plan
        # is absent still NAMES the plan it could not find.
        "plan_present": plan is not None,
        **_candidate_fields("plan", plan, identity=anchor),
        "winner_present": winner is not None,
        **_candidate_fields("winner", winner),
        # Issue #516: with a declared disability, how long the household's own
        # money lasts (no salary, no benefit) next to the runway with its
        # coverage, both from the event's start. {} without an event.
        **disability_runway.sweep_row_fields(doc_v),
    }


def _candidate_fields(prefix: str, result: Optional[Dict], identity=None) -> Dict[str, Any]:
    """One candidate's identity, objective, drawdown and solvency facts, keyed under
    ``prefix`` (``plan``/``winner``) so no field can be read as the other's
    (issue #386: the whole defect was two families of facts sharing no name).

    ``identity`` overrides the identity read off ``result``: the PLAN passes the
    frozen anchor's identity, so the plan stays NAMED even at a value whose
    ranking did not contain it (``plan_present`` is then False). An absent
    candidate gets all-None identity/objective and the un-engaged summaries -- the
    "not checked" values, never a zero standing in for one that was not there
    (DP#32).

    The solvency facts (#499) come from the SAME result dict as the drawdown
    facts, by the same explicit absence test, so a row can never pair one
    candidate's ``exhausted`` with another's ``ruined``."""
    if identity is None and result is not None:
        identity = _candidate_identity(result)
    strategy, order_id, draw_fraction = (identity if identity is not None
                                         else (None, None, None))
    if result is None:
        summary = summarize_drawdown_shortfall([])
    else:
        # Explicit absence test (DP#32): shortfall_of returns None for a row that
        # carries no summary, never a present-but-empty dict to coerce.
        summary = shortfall_of(result)
        if summary is None:
            summary = summarize_drawdown_shortfall([])
    solvency = solvency_of(result)
    if solvency is None:
        solvency = summarize_solvency([])
    return {
        f"{prefix}_strategy": strategy,
        f"{prefix}_drawdown_order_id": order_id,
        f"{prefix}_draw_fraction": draw_fraction,
        f"{prefix}_objective_score": (result["objective_score"]
                                      if result is not None else None),
        f"{prefix}_label": result.get("label") if result is not None else None,
        # Issue #517: the candidate's after-tax estate, so a row answers "what
        # is left at this value" beside "does it hold". None when absent.
        f"{prefix}_after_tax_estate": (result["after_tax_estate"]
                                       if result is not None else None),
        **_summary_fields(prefix, summary, _DRAWDOWN_FIELDS),
        **_summary_fields(prefix, solvency, _SOLVENCY_FIELDS),
    }


# ``(row suffix, summary key, value when the summary lacks the key)`` for each
# fact a row publishes from one summary. The drawdown summary
# (``decumulation.summarize_drawdown_shortfall``) and the solvency summary
# (``liquidation_waterfall.summarize_solvency``) both name their engagement flag
# ``engaged``, so the solvency one is published as ``solvency_engaged``.
# ``<prefix>_solvency_engaged`` False means that the living costs of
# a year are unknown (#625): ``<prefix>_ruined`` False is then "not checked", not
# "solvent" (DP#32), and the table prints it as such (#499).
_DRAWDOWN_FIELDS = (
    ("engaged", "engaged", False),
    ("exhausted", "exhausted", False),
    ("first_shortfall_year", "first_shortfall_year", None),
    ("shortfall_years", "shortfall_years", 0),
)
_SOLVENCY_FIELDS = (
    ("solvency_engaged", "engaged", False),
    ("ruined", "ruined", False),
    ("first_ruin_year", "first_ruin_year", None),
    ("solvency_unchecked_reason", "unchecked_reason", None),
)


def _summary_fields(prefix: str, summary: Dict[str, Any],
                    fields: Tuple[Tuple[str, str, Any], ...]) -> Dict[str, Any]:
    """One summary's facts, keyed ``<prefix>_<suffix>`` (DP#9: one spelling of
    the summary-to-row mapping for both verdicts)."""
    return {f"{prefix}_{suffix}": summary.get(key, absent)
            for suffix, key, absent in fields}


def _prepare_axis(doc: Dict, axis: str, values: List[Any]) -> List[str]:
    """Validate one axis -- non-empty values, every target path resolving on
    THIS document -- and return its concrete path group.

    Raises :class:`SweepPathError` BEFORE any simulation runs, so a typo costs
    no optimizer pass (DP#32). Called for EVERY declared axis before the anchor
    run, so a bad path anywhere in ``sensitivity.sweeps`` is caught first."""
    if not values:
        raise SweepPathError(
            f"sweep axis {axis!r} declares an empty value list -- a sweep over no "
            f"values is not a sweep (DP#32)."
        )
    path_group = _expand_axis(doc, axis)
    for path in path_group:
        resolve_leaf(doc, path)  # loud failure here if any target is bad
    if axis.startswith(_RETIREMENT_AGE_AXIS):
        # A retirement age is a whole number of years (issue #517), and a swept
        # item may be ANY JSON value (issue #532) -- so a structured arm here is
        # refused BY NAME rather than crashing on ``int()``, which raised a bare
        # ``TypeError`` naming nothing a household could act on (DP#32).
        non_numeric = [v for v in values
                       if isinstance(v, bool) or not isinstance(v, (int, float))]
        if non_numeric:
            raise SweepPathError(
                f"sweep axis {axis!r} declares non-numeric ages {non_numeric}: a "
                f"retirement age is a whole number of years, not a structured "
                f"value (issue #517, #532)."
            )
        fractional = [v for v in values if v != int(v)]
        if fractional:
            raise SweepPathError(
                f"sweep axis {axis!r} declares fractional ages {fractional}: a "
                f"retirement age is a whole number of years (issue #517)."
            )
    return path_group


def _axis_rows(doc: Dict, axis: str, path_group: List[str], values: List[Any],
               objective: Optional[ObjectiveFunction], anchor) -> List[Dict[str, Any]]:
    return [_row(doc, axis, path_group, v, objective, anchor) for v in values]


def run_axis_sweep(doc: Dict, axis: str, values: List[Any],
                   objective: Optional[ObjectiveFunction] = None) -> List[Dict[str, Any]]:
    """Sweep one axis: one result row per value (DP#3, pure).

    Validates the axis resolves to real leaf(s) on ``doc`` BEFORE running any
    simulation -- a bad path fails loudly here, naming it, rather than after
    burning a full optimizer pass (DP#32). ``values`` must be non-empty: a sweep
    over nothing is not a sweep.

    One extra optimizer pass is spent up front on the contract AS DECLARED: the
    top-ranked PASS-1 candidate it returns is the frozen plan every row's
    ``plan_*`` facts come from (issue #386; see :func:`_anchor_identity` for why
    it is pass 1 and not the overall winner)."""
    path_group = _prepare_axis(doc, axis, values)
    return _axis_rows(doc, axis, path_group, values, objective,
                      _anchor_identity(doc, objective))


def run_sweeps(doc: Dict,
               objective: Optional[ObjectiveFunction] = None) -> Dict[str, List[Dict[str, Any]]]:
    """Run every axis declared under ``sensitivity.sweeps`` (DP#3, pure).

    Returns ``{axis -> rows}``. An absent/empty ``sweeps`` block yields ``{}``:
    a household that declared no sweep is a no-op, not an error (DP#13).
    Explicit absence tests, not truthiness fallbacks -- a present-but-empty
    ``sweeps`` block is a legitimate "no axes declared", not a value to coerce
    (DP#32).

    Every axis is validated first, then the frozen plan's identity is resolved
    ONCE for the whole report (the anchor depends on the contract and the
    objective, never on the axis or the swept value), so the extra #386 anchor
    pass is paid once rather than once per axis."""
    sensitivity = doc.get("sensitivity")
    if sensitivity is None:
        return {}
    sweeps = sensitivity.get("sweeps")
    if not sweeps:  # absent (None) or explicitly empty ({}) -> no axes to run
        return {}
    prepared = {axis: _prepare_axis(doc, axis, values)
                for axis, values in sweeps.items()}
    anchor = _anchor_identity(doc, objective)
    return {axis: _axis_rows(doc, axis, path_group, sweeps[axis], objective, anchor)
            for axis, path_group in prepared.items()}



# ── The grid (issue #526): two axes crossed, one row per cell ───────────────


def _declared_grids(doc: Dict) -> List[Dict[str, Any]]:
    """Every grid declared under ``sensitivity.grids``, in declaration order.

    An absent ``sensitivity``, an absent ``grids`` key and an explicitly empty
    list all mean "no grid declared" -- a no-op, not an error (DP#13), the same
    explicit-absence test :func:`run_sweeps` makes for ``sweeps``."""
    sensitivity = doc.get("sensitivity")
    if sensitivity is None:
        return []
    grids = sensitivity.get("grids")
    if grids is None:
        return []
    if not isinstance(grids, list):
        raise GridError(
            f"sensitivity.grids must be a list of grid declarations, got "
            f"{type(grids).__name__} (issue #526)."
        )
    return grids


def _prepare_grid(doc: Dict, grid: Dict[str, Any], index: int) -> Dict[str, Any]:
    """Validate one declaration and expand it into ``{axes, groups, cells}``.

    Every refusal here happens BEFORE any simulation runs, and every message
    names the declaration by index and the axes it declares, so a careless or
    mistyped grid costs no optimizer pass and no guessing (DP#32):

    * at least two axes -- one axis IS a sweep, and spelling it as a grid would
      be a second way to ask one question (DP#9);
    * no axis twice -- the second assignment of a repeated axis would overwrite
      the first, silently ignoring the value the author declared for it;
    * exactly one value list per axis, each non-empty; the axis itself is
      validated by :func:`_prepare_axis`, the SAME resolver a sweep uses;
    * two axes may not resolve to the SAME contract leaf (``investment_return``
      and ``assumptions.return_model.rate`` are one leaf under two names): the
      later assignment would win and the earlier axis's value would never reach
      the run -- a cell that quietly is not the cell the author declared;
    * the product of the axis lengths may not exceed :data:`MAX_GRID_CELLS`.

    The cells are the CARTESIAN product in declaration order (``product``), so
    row order is predictable: the last axis varies fastest, exactly as the
    declaration reads."""
    axes = grid.get("axes")
    values = grid.get("values")
    label = f"sensitivity.grids[{index}]"
    if not isinstance(axes, list) or len(axes) < 2:
        raise GridError(
            f"{label} must declare at least two axes -- one axis is a sweep, so "
            f"declare it under sensitivity.sweeps instead (issue #526)."
        )
    if any(not isinstance(axis, str) or not axis for axis in axes):
        raise GridError(
            f"{label} declares an axis that is not a non-empty string: {axes!r} "
            f"(issue #526)."
        )
    repeated = sorted({axis for axis in axes if axes.count(axis) > 1})
    if repeated:
        raise GridError(
            f"{label} declares the axis {repeated[0]!r} more than once. A grid "
            f"crosses DISTINCT axes; a repeated one would overwrite the value "
            f"declared for it (DP#32, issue #526)."
        )
    if not isinstance(values, list) or len(values) != len(axes):
        declared = (f"{len(values)} value lists" if isinstance(values, list)
                    else "no value lists")
        raise GridError(
            f"{label} declares {len(axes)} axes {axes!r} but {declared} -- each "
            f"axis needs exactly one list of values to cross (issue #526)."
        )
    for axis, axis_values in zip(axes, values, strict=True):
        if not isinstance(axis_values, list):
            raise GridError(
                f"{label}: the values for axis {axis!r} must be a list, got "
                f"{type(axis_values).__name__} -- every axis crossed needs a "
                f"list of the values to cross it at (issue #526)."
            )
    # `_prepare_axis` refuses an empty value list and an unresolvable axis, both
    # naming the axis; the grid adds only the shape and bound checks above.
    groups = [_prepare_axis(doc, axis, axis_values)
              for axis, axis_values in zip(axes, values, strict=True)]

    owner: Dict[str, str] = {}
    for axis, group in zip(axes, groups, strict=True):
        for path in group:
            if path in owner:
                raise GridError(
                    f"{label} crosses the axes {owner[path]!r} and {axis!r}, but "
                    f"both resolve to the contract leaf {path!r}. One of them "
                    f"would silently overwrite the other, so the cell would not "
                    f"be the one declared -- sweep the leaf ONCE, under one name "
                    f"(DP#9/DP#32, issue #526)."
                )
            owner[path] = axis

    cells = math.prod(len(axis_values) for axis_values in values)
    if cells > MAX_GRID_CELLS:
        raise GridError(
            f"{label} asks for {cells} cells "
            f"({' x '.join(str(len(v)) for v in values)} values across the axes "
            f"{axes!r}) but a grid is limited to {MAX_GRID_CELLS} cells "
            f"(issue #526). Every cell is a full optimizer pass: trim the axes "
            f"or split the question into two smaller grids."
        )
    return {"axes": list(axes), "groups": groups,
            "cells": list(product(*values))}


def _cell_assignments(grid: Dict[str, Any], cell: Tuple[Any, ...]) -> List[Tuple[str, str, Any]]:
    """What :func:`_with_values` sets for one cell: every path of every axis."""
    return [(axis, path, value)
            for axis, paths, value in zip(grid["axes"], grid["groups"], cell, strict=True)
            for path in paths]


def _grid_row(doc: Dict, grid: Dict[str, Any], cell: Tuple[Any, ...],
              objective: Optional[ObjectiveFunction], anchor) -> Dict[str, Any]:
    """One CELL of a grid: every axis set to that cell's value, one run, and the
    facts :func:`_facts` reads off it -- the same fields a sweep row carries.

    ``cell`` names the axis values that produced the row (issue #526's whole
    readability requirement): without it a reader cannot tell which of the nine
    rows is where the plan breaks. It is a ``{axis: value}`` map rather than a
    positional tuple so a row stays self-describing once the axes are gone --
    printed, logged, or pasted into a report."""
    doc_v, results = _run_doc(doc, _cell_assignments(grid, cell), objective)
    return {"cell": dict(zip(grid["axes"], cell, strict=True)),
            **_facts(doc_v, results, anchor)}


def run_grids(doc: Dict,
              objective: Optional[ObjectiveFunction] = None) -> List[Dict[str, Any]]:
    """Cross every grid declared under ``sensitivity.grids`` (DP#3, pure).

    Returns one entry per declared grid -- ``{"axes": [axis, ...], "rows":
    [cell row, ...]}`` -- in declaration order, and ``[]`` when no grid is
    declared (a household that declared none is a no-op, not an error, DP#13).
    The cell order is the cartesian product of the declared values, so it is
    stable and reads the way the declaration does.

    Every declaration is validated BEFORE any simulation runs -- a typo in the
    second axis, a repeated axis, two axes on the same leaf, or a declaration
    over the cell bound costs no optimizer pass (DP#32). The frozen plan's
    identity is then resolved ONCE for the whole report, exactly as
    :func:`run_sweeps` does: it depends on the contract and the objective, never
    on the axis or the value, so the #386 anchor pass is paid once rather than
    once per grid or per cell."""
    declared = _declared_grids(doc)
    if not declared:
        return []
    prepared = [_prepare_grid(doc, grid, index)
                for index, grid in enumerate(declared)]
    anchor = _anchor_identity(doc, objective)
    return [{"axes": grid["axes"],
             "rows": [_grid_row(doc, grid, cell, objective, anchor)
                      for cell in grid["cells"]]}
            for grid in prepared]


# ── Readable output (acceptance criterion 4) ────────────────────────────────


def _num_cell(value: Any) -> str:
    """One declared value as a cell: dollar-scale figures read as grouped
    integers, sub-100 values are rates/fractions and keep their decimals.

    Shared by a sweep row's value and a grid row's axis values (issue #526), so
    the same number cannot print two ways in the two tables."""
    if isinstance(value, (int, float)):
        return f"{value:,.0f}" if abs(value) >= 100 else f"{value:g}"
    return str(value)


def _value_cell(row: Dict[str, Any]) -> str:
    return _num_cell(row.get("value"))


def _ruined_cell(row: Dict[str, Any], prefix: str) -> str:
    """Issue #499: the solvency verdict cell. A ruined candidate names its first
    ruin year; an identity that never ran reads as unchecked, never as "no". A ruin
    found while some costs were unknown says so (#625): it would come sooner."""
    if not row.get(f"{prefix}_solvency_engaged"):
        return "n/a (unchecked)"
    if row.get(f"{prefix}_ruined"):
        year = row.get(f"{prefix}_first_ruin_year")
        missing = ("" if row.get(f"{prefix}_solvency_unchecked_reason") is None
                   else ", costs missing")
        return f"YES (yr {year}{missing})" if year is not None else "YES"
    return "no"


def _candidate_cells(row: Dict[str, Any], prefix: str) -> Tuple[str, str, str, str, str]:
    """The ``(objective, first year, shortfall years, exhausted, ruined)`` cells
    for ONE candidate block. Each kind of absence renders as itself: a candidate
    the sweep never ranked (``<prefix>_present`` False), an un-engaged drawdown
    (the module never ran), an unchecked solvency identity, and a drawdown that
    never exhausted all read differently -- none of them is a zero (DP#32)."""
    if not row.get(f"{prefix}_present"):
        return "n/a", "n/a (absent)", "n/a", "n/a", "n/a"
    score = row.get(f"{prefix}_objective_score")
    score_txt = f"{score:,.0f}" if isinstance(score, (int, float)) else "n/a"
    year = row.get(f"{prefix}_first_shortfall_year")
    if not row.get(f"{prefix}_engaged"):
        year_txt = "n/a (no drawdown)"
    elif year is None:
        year_txt = "none"
    else:
        year_txt = str(year)
    years_txt = str(row.get(f"{prefix}_shortfall_years", 0))
    exhausted_txt = "YES" if row.get(f"{prefix}_exhausted") else "no"
    return score_txt, year_txt, years_txt, exhausted_txt, _ruined_cell(row, prefix)


def _plan_candidate_line(rows: List[Dict[str, Any]], noun: str) -> List[str]:
    """The PLAN block's header line(s): the frozen candidate's name, plus how many
    rows actually ranked it (issue #386).

    The plan's NAME is carried on every row (``identity=anchor``), so the header
    can name the frozen candidate even when some -- or every -- swept value never
    ranked it. That is deliberate, and it is why the header states the COVERAGE:
    a named candidate with no measurements beside its name would otherwise read
    as a plan that was measured.

    The name comes from the rows' AGREEMENT, not from ``rows[0]``: every row of
    one sweep (or one grid, issue #526) takes its identity from one anchor, so
    this is constant by construction -- but a caller that concatenated two
    sweeps (or hand-built rows) must not see one row's candidate crowned as "the
    decision FROZEN" beside a count describing another (DP#32).

    ``noun`` names what a row is -- "swept values" for a sweep table, "cells" for
    a grid -- so the coverage count reads in the table it appears in."""
    ranked = sum(1 for r in rows if r.get("plan_present"))
    unmeasured = len(rows) - ranked
    status = ("measured" if unmeasured == 0
              else "ABSENT" if ranked == 0
              else "PARTIAL-ABSENT")
    coverage = f"[plan {status}: ranked {ranked} of {len(rows)} {noun}]"
    identities = {(r.get("plan_strategy"), r.get("plan_drawdown_order_id"),
                   r.get("plan_draw_fraction")) for r in rows}
    identity = identities.pop() if len(identities) == 1 else None
    if identity is None or identity[0] is None:
        reason = ("these rows name DIFFERENT frozen candidates" if identities
                  else "no named candidate was ranked on the contract as declared")
        return [f"  plan candidate: n/a - {reason}"]
    strategy, order_id, draw_fraction = identity
    fraction_txt = (f"{draw_fraction:.0%}"
                    if isinstance(draw_fraction, (int, float)) else str(draw_fraction))
    return [f"  plan candidate: {strategy} / drawdown {order_id} / "
            f"draw {fraction_txt}   {coverage}"]


def format_sweep_table(axis: str, rows: List[Dict[str, Any]],
                       objective_name: str = "max_net_benefit") -> str:
    """A single sweep axis as a readable curve (issue #386).

    TWO blocks, because the two families of facts measure different things and
    the artifact must say which is which:

    * **PLAN** -- the frozen decision's facts (DP#5). The decision is the
      candidate the optimizer ranked first on the contract AS DECLARED, held
      constant across every swept value, so the swept axis is the only thing
      moving. This block is the frontier ("which value is still fundable?").
    * **WINNER** -- the objective's argmax at EACH value (#707), with its
      identity. An argmax need not vary monotonically in the swept value, so
      adjacent rows can quote different plans; this block is the optimizer's
      answer, not a frontier."""
    lines = [
        f"Sweep: {axis}   (objective: {objective_name})",
        "",
        "PLAN - the decision FROZEN (DP#5): the candidate the optimizer ranks FIRST on",
        "the contract AS DECLARED, held constant across the sweep. The swept axis alone",
        "moves these facts, so this block is the frontier.",
    ]
    lines += _plan_candidate_line(rows, "swept values")
    if any(not r.get("plan_present") for r in rows):
        lines.append("  (a value that did not rank the plan was NOT checked on it; each such")
        lines.append("   row's plan cells read n/a (absent) and its winner is that value's)")
    lines.append(f"  {'value':>16} | {'objective':>15} | {'first yr':>13} | "
                 f"{'shortfall yrs':>13} | exhausted | ruined")
    lines.append(f"  {'-' * 16}-+-{'-' * 15}-+-{'-' * 13}-+-{'-' * 13}-+-----------+"
                 f"----------------")
    for r in rows:
        score, year, years, exhausted, ruined = _candidate_cells(r, "plan")
        lines.append(f"  {_value_cell(r):>16} | {score:>15} | {year:>13} | "
                     f"{years:>13} | {exhausted:>9} | {ruined}")
    lines += [
        "",
        "WINNER - the objective's argmax at EACH value (#707). Adjacent values may select",
        "different winners, so this is the optimizer's answer, NOT a frontier.",
        f"  {'value':>16} | {'objective':>15} | {'first yr':>13} | exhausted | "
        f"{'ruined':>15} | winner strategy",
        f"  {'-' * 16}-+-{'-' * 15}-+-{'-' * 13}-+-----------+-{'-' * 15}-+----------------",
    ]
    for r in rows:
        score, year, _years, exhausted, ruined = _candidate_cells(r, "winner")
        winner = r.get("winner_strategy")
        lines.append(f"  {_value_cell(r):>16} | {score:>15} | {year:>13} | "
                     f"{exhausted:>9} | {ruined:>15} | "
                     f"{winner if winner is not None else 'n/a'}")
    return "\n".join(lines)


def _pipe_table(headers: List[str], cells: List[List[str]]) -> List[str]:
    """A right-aligned pipe table: header, separator, one line per row.

    Widths are MEASURED from the header and the cells rather than fixed, because
    a grid's leading columns are contract paths (issue #526): a fixed width would
    clip or pad an axis name of unknown length, and a clipped axis name is the
    one thing the table exists to say."""
    widths = [max([len(headers[i])] + [len(cell[i]) for cell in cells])
              for i in range(len(headers))]

    def line(parts: List[str]) -> str:
        return "  " + " | ".join(part.rjust(width)
                                 for part, width in zip(parts, widths, strict=True))

    return ([line(headers), "  " + "-+-".join("-" * w for w in widths)]
            + [line(cell) for cell in cells])


def format_grid(entry: Dict[str, Any],
               objective_name: str = "max_net_benefit") -> str:
    """One declared grid as a readable table (issue #526).

    The SAME two blocks a sweep table prints -- PLAN (the decision frozen on the
    contract as declared, the frontier) and WINNER (each cell's argmax) -- with
    the same fact columns, so a reader compares the two outputs without
    relearning the vocabulary. The difference is the leading columns: one per
    declared axis, carrying the cell's value, so every row says WHICH cell it
    came from. Without that, none of the nine rows says which one is where the
    plan breaks, which is the only question a grid answers.

    ``entry`` is one element of :func:`run_grids`' return value."""
    axes: List[str] = entry["axes"]
    rows: List[Dict[str, Any]] = entry["rows"]
    lines = [
        f"Grid: {' x '.join(axes)}   (objective: {objective_name})",
        "",
        "PLAN - the decision FROZEN (DP#5): the candidate the optimizer ranks FIRST on",
        "the contract AS DECLARED, held constant across every cell. Each row names the",
        "cell it came from, so the cell where the plan breaks is readable off the table.",
    ]
    lines += _plan_candidate_line(rows, "cells")
    if any(not r.get("plan_present") for r in rows):
        lines.append("  (a cell that did not rank the plan was NOT checked on it; each such")
        lines.append("   row's plan cells read n/a (absent) and its winner is that cell's)")
    lines += _pipe_table(
        axes + ["objective", "first yr", "shortfall yrs", "exhausted", "ruined"],
        [[_num_cell(r["cell"][axis]) for axis in axes]
         + list(_candidate_cells(r, "plan"))
         for r in rows],
    )
    lines += [
        "",
        "WINNER - the objective's argmax in EACH cell (#707). Adjacent cells may select",
        "different winners, so this is the optimizer's answer, NOT a frontier.",
    ]
    winner_cells = []
    for r in rows:
        score, year, _years, exhausted, ruined = _candidate_cells(r, "winner")
        winner = r.get("winner_strategy")
        winner_cells.append(
            [_num_cell(r["cell"][axis]) for axis in axes]
            + [score, year, exhausted, ruined, winner if winner is not None else "n/a"])
    lines += _pipe_table(
        axes + ["objective", "first yr", "exhausted", "ruined", "winner strategy"],
        winner_cells,
    )
    return "\n".join(lines)


def earliest_solvent(rows: List[Dict[str, Any]], prefix: str) -> Dict[str, Any]:
    """Issue #517: the smallest swept value from which every larger swept
    value is solvent for ``prefix`` (``plan`` or ``winner``), and that row's
    after-tax estate.

    Asked of a retirement-age axis it is the earliest age at which the plan
    holds. A solvent value below a ruined one is not the answer: the plan does
    not hold from there on. ``value`` None with ``engaged`` True means the
    largest swept value is ruined. ``engaged`` False means at least one row's
    solvency was not checked, so no value can be read (DP#32)."""
    ordered = sorted(rows, key=lambda r: r["value"])
    if not all(r[f"{prefix}_solvency_engaged"] for r in ordered):
        return {"engaged": False, "value": None, "after_tax_estate": None}
    frontier = None
    for row in reversed(ordered):
        if row[f"{prefix}_ruined"]:
            break
        frontier = row
    if frontier is None:
        return {"engaged": True, "value": None, "after_tax_estate": None}
    return {"engaged": True, "value": frontier["value"],
            "after_tax_estate": frontier[f"{prefix}_after_tax_estate"]}


def format_frontier(axis: str, rows: List[Dict[str, Any]]) -> str:
    """One line per family: the earliest solvent value and its estate."""
    lines = []
    for prefix in ("plan", "winner"):
        f = earliest_solvent(rows, prefix)
        if not f["engaged"]:
            text = "solvency not checked on every row"
        elif f["value"] is None:
            text = "ruined at the largest swept value"
        else:
            text = (f"earliest solvent {f['value']:g}, after-tax estate "
                    f"${f['after_tax_estate']:,.0f}")
        lines.append(f"  {prefix}: {text}")
    return f"{axis}:\n" + "\n".join(lines)


def format_all(report: Dict[str, List[Dict[str, Any]]],
               objective_name: str = "max_net_benefit",
               grids: Optional[List[Dict[str, Any]]] = None) -> str:
    """Every declared sensitivity output: one block per sweep axis, one frontier
    line per retirement-age axis (#517), then one table per declared grid
    (issue #526). ``grids`` is :func:`run_grids`' return value."""
    if grids is None:
        grids = []
    blocks = [format_sweep_table(axis, rows, objective_name)
              for axis, rows in report.items()]
    # Issue #517: a retirement-age axis answers "how early can I stop".
    blocks += [format_frontier(axis, rows) for axis, rows in report.items()
               if axis.startswith(_RETIREMENT_AGE_AXIS)]
    blocks += [format_grid(entry, objective_name) for entry in grids]
    if not blocks:
        return "No sweeps declared under sensitivity.sweeps."
    return "\n\n".join(blocks)


def _swept_documents(doc: Dict) -> List[Dict]:
    """The document of every row that a report of ``doc`` prints."""
    axes = doc["sensitivity"]["sweeps"].items()
    rows = [[(axis, path, value) for path in _prepare_axis(doc, axis, values)]
            for axis, values in axes for value in values]
    for index, declared in enumerate(_declared_grids(doc)):
        grid = _prepare_grid(doc, declared, index)
        rows += [_cell_assignments(grid, cell) for cell in grid["cells"]]
    return [_with_values(doc, assignments) for assignments in rows]


def amounts_above_the_rows(doc: Dict, objective: ObjectiveFunction) -> str:
    """What the amounts of the report mean, in sentences true for every row (#649)."""
    rows = [input_contract.to_internal_config(swept) for swept in [doc, *_swept_documents(doc)]]
    by_row = {rate for rate in ("inflation", "salary_growth")
              if len({row["assumptions"][rate] for row in rows}) > 1}
    lines = [set(amounts_lines(row, by_row)) for row in rows]
    said = [line for line in amounts_lines(rows[0], by_row) if all(line in row for row in lines)]
    subject = {LAST_YEAR_DOLLARS: "Each objective and estate below is in ",
               EACH_YEARS_DOLLARS: "The objective adds up dollars of different years, and each "
                                   "estate below is in "}.get(objective.unit, "Each estate below is in ")
    return " ".join(said + [subject + comparison_dollars(rows[0]) + "."])


def _main() -> None:
    import argparse
    # Issue #1017 (DP#22): resolve the objective the SAME way optimize.py does
    # -- CLI --objective wins over the contract's decisions.objective, which
    # wins over the historical max_net_benefit default -- instead of hard-coding
    # MAX_NET_BENEFIT. A sweep of ``assumptions.retirement.spending_target`` was
    # reporting the WEALTH-MAXIMISING strategy's first_shortfall_year per value,
    # so the die-with-zero frontier came out non-monotone ($150k->yr32, $250k
    # ->15, $400k->12, $600k->25): the objective picked a different winner at
    # each spend than the estate-minimising one the user asking "when can we
    # retire and burn savings to ~zero by death?" actually wanted. Resolution is
    # delegated to optimize.resolve_objective (DP#9 -- one spelling of the
    # objective-choice, including its loud refusal of an unknown name, DP#32);
    # absent both the flag and decisions.objective it returns MAX_NET_BENEFIT,
    # byte-identical to the previous behaviour (the golden household declares
    # no objective).
    from optimize import ObjectiveSelectionError, resolve_objective

    parser = argparse.ArgumentParser(
        description="Run the sensitivity.sweeps and sensitivity.grids declared "
                    "in a contract (#771, #526).")
    parser.add_argument("--input", default="input.json",
                        help="Path to the contract document.")
    parser.add_argument(
        "--objective", default=None,
        help="Override the objective used to rank each swept value. Defaults "
             "to the contract's decisions.objective, then max_net_benefit -- "
             "the same resolution as optimize.py (issue #1017).")
    args = parser.parse_args()

    doc = contract_schema.load_contract_json(args.input)
    contract_schema.validate_contract(doc)
    # ``decisions.objective`` is carried onto the internal config as
    # ``cfg['objective']`` by input_contract (the single ingestion boundary
    # that validates the name); resolve_objective reads it from there, so the
    # contract-sourced name is validated once at ingestion and re-validated
    # here only for a hand-built internal config (DP#32).
    internal = input_contract.to_internal_config(doc)
    try:
        objective = resolve_objective(args.objective, internal)
    except ObjectiveSelectionError as exc:
        print(f"Error: {exc}")
        return
    report = run_sweeps(doc, objective=objective)
    grids = run_grids(doc, objective=objective)
    print(amounts_above_the_rows(doc, objective) + "\n")
    print(format_all(report, objective_name=objective.name, grids=grids))


if __name__ == "__main__":
    _main()
