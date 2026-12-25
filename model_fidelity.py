#!/usr/bin/env python3
"""Model Fidelity Registry — approximations declare themselves into the output.

DP#32: absence must fail loudly; a rule that is disabled must say so in the
output. This module extends that principle to approximations: a computation
that biases a headline figure (over- or under-states it, in a known or
unknown direction) must not rely on a docstring or a `# NOTE:` comment for
disclosure. It must register itself here, and every output surface
(console header, TextReport, JsonReport, HtmlReport — see output_plugins.py)
renders whatever is registered as *active for this run's config*.

Why a registry and not per-call-site printing (issue #585):

- One place to look ("is this run's headline number exact?") instead of
  grepping docstrings.
- `Approximation.__post_init__` refuses to construct an entry that has no
  `biased_figure` or `direction` — DP#32's "a caveat with no target figure
  is not a caveat" made structural, not a review nit.
- `active_approximations(cfg, objective_name)` is a pure function of the run
  context (DP#3): whether an approximation actually bites is itself
  data-driven (e.g. the gross-drawdown approximation only fires when
  `retirement.drawdown_tax_mode` is left at its default 'gross'; the pre-tax
  terminal-wealth caveat only fires for objectives that really are pre-tax),
  so a run that avoids an approximated code path does not carry a caveat that
  does not apply to it — while a run that hits it cannot omit the caveat.
- **The registry is only trustworthy if entries LEAVE it when the underlying
  approximation is fixed.** A caveat for an approximation that no longer
  exists is a false disclosure; it teaches the reader to ignore the section,
  which destroys the value of the entries that are still true. When you fix
  an approximation, delete its entry in the same PR (see the "NOTE ON REMOVED
  ENTRIES" comment below for a worked example).
- `tests/test_issue_585_model_fidelity.py::test_known_caveat_language_is_registered_or_allowlisted`
  greps the source tree for the caveat vocabulary ("approximate",
  "conservative (never", "simplified", "overstate", "understate") near
  headline computations and fails CI if a new hit is neither registered
  here nor added to `_KNOWN_NON_BIASING` with a reason. That is the
  mechanical half of "impossible to add a biasing approximation without it
  appearing in the output": you cannot introduce the vocabulary without the
  test forcing a decision.

This module is deliberately import-light (stdlib only) so it can be
imported from `output_plugins.py`, `optimize.py`, `simulation.py` and tests
without pulling in a heavier dependency cycle (DP#25: dependencies point
inward).
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Dict, List, Optional


class Direction(Enum):
    """Which way a known approximation pushes the figure it biases."""
    OVERSTATES = "overstates"    # the reported figure is too high
    UNDERSTATES = "understates"  # the reported figure is too low
    UNKNOWN = "unknown"          # biases it, but the sign isn't established

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.value


@dataclass(frozen=True)
class FidelityContext:
    """What an ``applies`` predicate gets to look at.

    The resolved config, plus the *objective the run is actually ranking on*.
    The objective matters because several approximations bite only for some
    objectives: ``max_terminal_wealth`` sums balances pre-tax, while
    ``max_net_benefit`` deducts a terminal tax on part of it. A caveat that
    fires for both would be wrong for one of them.

    ``objective_name`` is None when the surface has no single objective in view
    (e.g. the pre-run console header). Predicates must treat None as "unknown,
    so report the caveat" — DP#32: fail loud, not silent.
    """
    cfg: dict = field(default_factory=dict)
    objective_name: Optional[str] = None


@dataclass(frozen=True)
class Approximation:
    """A single declared modelling approximation.

    Attributes:
        id: Stable identifier (used in JSON output and tests).
        summary: One line — what is approximated. Shown in every report.
        biased_figure: Which headline output figure this approximation
            biases (e.g. "retirement withdrawal amount", "terminal net
            worth"). DP#32: an approximation with no named target is not
            a real disclosure.
        direction: Direction the figure is pushed. Direction.UNKNOWN is a
            legitimate, honestly-reported value — it is NOT the same as
            omitting direction entirely (which __post_init__ rejects).
        detail: Longer explanation for the JSON/HTML reports.
        issue: Tracking issue reference, e.g. "#363". Optional but expected.
        applies: Optional predicate over a FidelityContext. If None, the
            approximation is active whenever it is registered (it is
            unconditionally on the code path). If provided, the
            approximation is only surfaced for runs where it actually
            bites — a rule that has been fixed, disabled, or routed around
            for this run must NOT keep claiming to bias output. A caveat
            for an approximation that no longer exists is as corrosive to
            trust as a missing one, and harder to notice.
        findings: Optional function from a FidelityContext to a list of
            one-line strings naming THIS RUN's specific figures. `summary`
            and `detail` are static — they can say "a belief contradicts a
            signed rate", but they cannot say *which* liability, or *which
            two rates*, because the registry is built at import time and an
            Approximation is frozen. A caveat that depends on the run's own
            numbers (#685's input contradiction, #707's trajectory shortfall)
            supplies them here and every surface (console, TXT, JSON, HTML)
            renders them alongside the summary.
    """
    id: str
    summary: str
    biased_figure: str
    direction: Direction
    detail: str = ""
    issue: str = ""
    applies: Optional[Callable[['FidelityContext'], bool]] = field(
        default=None, repr=False, compare=False)
    findings: Optional[Callable[['FidelityContext'], List[str]]] = field(
        default=None, repr=False, compare=False)

    def __post_init__(self):
        if not self.id:
            raise ValueError("Approximation requires a non-empty id")
        if not self.summary:
            raise ValueError(f"Approximation {self.id!r}: summary is required — "
                              "a caveat that doesn't say what is approximated is not a caveat")
        if not self.biased_figure:
            raise ValueError(f"Approximation {self.id!r}: biased_figure is required (DP#32) — "
                              "an approximation that doesn't name the headline figure it "
                              "affects cannot be surfaced meaningfully")
        if not isinstance(self.direction, Direction):
            raise ValueError(f"Approximation {self.id!r}: direction must be a model_fidelity.Direction "
                              "member (OVERSTATES/UNDERSTATES/UNKNOWN), not a free-text guess")

    def is_active(self, ctx: 'FidelityContext') -> bool:
        """Whether this approximation actually bites for the given run context."""
        if self.applies is None:
            return True
        try:
            return bool(self.applies(ctx))
        except Exception:
            # DP#32: a predicate that fails to evaluate must not silently
            # hide the caveat — fail open (report it) rather than fail closed.
            return True

    def findings_for(self, ctx: 'FidelityContext') -> List[str]:
        """This run's specific, named figures. Empty when the caveat carries
        no run-specific detail (the common case)."""
        if self.findings is None:
            return []
        return list(self.findings(ctx))

    def to_dict(self, ctx: Optional['FidelityContext'] = None) -> Dict:
        d = {
            'id': self.id,
            'summary': self.summary,
            'biased_figure': self.biased_figure,
            'direction': self.direction.value,
        }
        if self.detail:
            d['detail'] = self.detail
        if self.issue:
            d['issue'] = self.issue
        if ctx is not None:
            found = self.findings_for(ctx)
            if found:
                d['findings'] = found
        return d


# ── Registry ─────────────────────────────────────────────────────────────

_REGISTRY: Dict[str, Approximation] = {}


def register(approx: Approximation) -> Approximation:
    """Register an approximation. Returns it so a module-level constant can
    bind the same object, e.g. ``GROSS_UP = register(Approximation(...))``.

    This is the only sanctioned way to declare that a computation biases a
    headline figure (DP#32). See the module docstring for the enforcement
    story around comments that use the caveat vocabulary without a matching
    entry here.
    """
    existing = _REGISTRY.get(approx.id)
    if existing is not None and existing != approx:
        raise ValueError(f"Approximation id {approx.id!r} already registered with different content")
    _REGISTRY[approx.id] = approx
    return approx


def all_approximations() -> List[Approximation]:
    """Every known approximation, regardless of whether it applies to any particular run."""
    return list(_REGISTRY.values())


def active_approximations(cfg: dict,
                          objective_name: Optional[str] = None) -> List[Approximation]:
    """Approximations that actually bias headline output for this run.

    Pure function of (cfg, objective_name) (DP#3) — no simulation run
    required. ``objective_name`` narrows the objective-sensitive caveats
    (a pre-tax terminal-wealth caveat must not fire for a run ranking on an
    after-tax estate objective). Passing None means "objective unknown", and
    the objective-sensitive caveats then report themselves rather than
    silently disappear.

    Callers that additionally want to show "known but not active in this run"
    can diff this against ``all_approximations()``.
    """
    ctx = FidelityContext(cfg=cfg or {}, objective_name=objective_name)
    return [a for a in _REGISTRY.values() if a.is_active(ctx)]


def reset_registry_for_tests() -> None:
    """Test-only: clear the registry so a test can register a throwaway
    Approximation without colliding with the real ones. Not called by
    production code."""
    _REGISTRY.clear()


# ── Units / dollar-basis disclosure (issue #597, output half) ─────────────
#
# The full fix (dated, unitless input contract) is Track C (#602). What can
# be done now, from today's config shape, is: state plainly what IS known
# (as_of year, currency, whether the run is nominal or real dollars) rather
# than let the reader guess. `assumptions.dollar_basis` / `assumptions.currency`
# / `assumptions.base_year` are new OPTIONAL input keys (default preserves
# today's behaviour — nominal dollars, CAD) added alongside this mechanism;
# see input_schema.json and make_retirement_input.py.

def describe_units(cfg: dict) -> Dict[str, str]:
    """Best-effort unit disclosure for the current config.

    Returns a dict with as_of, currency, dollar_basis, and (if real) base_year.
    Every key is always present — DP#32: a field that cannot be determined is
    reported as 'unspecified', never silently omitted.
    """
    cfg = cfg or {}
    assumptions = cfg.get('assumptions', {}) or {}
    tax = cfg.get('tax', {}) or {}

    # DP#32 (#606): an explicit start_year=0 is erroneous data (never a
    # legitimate calendar year), not absence -- it must surface, not
    # silently fall through to tax.get('year').
    as_of = assumptions.get('start_year')
    as_of = tax.get('year') if as_of is None else as_of
    dollar_basis = assumptions.get('dollar_basis', 'nominal')
    currency = assumptions.get('currency', 'CAD')

    out = {
        'as_of': str(as_of) if as_of else 'unspecified',
        'currency': currency,
        'dollar_basis': dollar_basis,
    }
    if dollar_basis == 'real':
        base_year = assumptions.get('base_year', as_of)
        out['base_year'] = str(base_year) if base_year else 'unspecified'
    return out


def units_line(cfg: dict) -> str:
    """One-line rendering of describe_units(), for console/TXT headers."""
    u = describe_units(cfg)
    basis = f"real (base year {u['base_year']})" if u['dollar_basis'] == 'real' else 'nominal'
    return f"As of {u['as_of']} | {u['currency']} | {basis} dollars"


# ── Rendering helpers shared by output_plugins.py ──────────────────────────

def render_text(cfg: dict, objective_name: Optional[str] = None) -> List[str]:
    """Lines for the TXT/console 'MODEL FIDELITY' section. Empty caveats list
    still renders the units line — units are stated unconditionally."""
    lines = [units_line(cfg)]
    ctx = FidelityContext(cfg=cfg or {}, objective_name=objective_name)
    active = active_approximations(cfg, objective_name)
    if active:
        lines.append("Known approximations affecting this run's headline figures:")
        for a in active:
            issue = f" ({a.issue})" if a.issue else ""
            lines.append(f"  - {a.summary} -> {a.biased_figure} [{a.direction.value}]{issue}")
            # #685/#707: the run's OWN figures, not just the static caveat.
            for finding in a.findings_for(ctx):
                lines.append(f"      * {finding}")
    else:
        lines.append("No registered approximations are active for this configuration.")
    return lines


def to_dict(cfg: dict, objective_name: Optional[str] = None) -> Dict:
    """Structured 'model_fidelity' block for JSON/HTML consumption."""
    ctx = FidelityContext(cfg=cfg or {}, objective_name=objective_name)
    return {
        'units': describe_units(cfg),
        'objective': objective_name or 'unspecified',
        'approximations': [a.to_dict(ctx)
                           for a in active_approximations(cfg, objective_name)],
    }


# ── Known approximations (the inventory, wired live) ────────────────────────
#
# Each entry below corresponds to a real approximation in this codebase today
# (file:line noted in `detail`). Predicates are deliberately conservative:
# when in doubt, report the caveat rather than suppress it (DP#32 applied to
# the caveat mechanism itself). Fixing any of these is out of scope for
# #585 — surfacing them is the deliverable; see the referenced issues for
# the fix.

#
# NOTE ON REMOVED ENTRIES — a stale caveat is a bug, and this file has already
# had to eat its own dog food twice.
#
# `sm_vs_nonreg_return_asymmetry` (#576) — DELETED, not merely disabled. PR #613
#   unified the two models of taxable investing, so SM/readvanceable investments
#   now compound at the SAME after-tax rate as non-registered ones (see
#   simulation_state.py, "Grow SM investment").
#
# `retirement_drawdown_gross_up` (#363/#579) — DELETED. PR #614 made the
#   tax-exact net drawdown the ONLY path and removed `gross_up_for_tax` and the
#   `drawdown_tax_mode` switch entirely. The over-draw it described cannot occur
#   any more. Its residual — the flat-rate pricing that #614 did NOT close —
#   survived as `drawdown_flat_marginal_rate`, itself now DELETED by #363 PR 4
#   (see the per-spouse-split note below).
#
# `drawdown_bracket_fill_target_excludes_oas` (#618) — DELETED. #363 PR 3 made
#   the 'rrsp_bracket_fill' headroom fill against an OAS-INCLUSIVE taxable base
#   (CPP + pension + full OAS): OAS is taxable income for bracket purposes even
#   though it is received net of the recovery tax, so the ceiling no longer
#   omits it and the bracket-fill order no longer over-draws by the OAS slice
#   (simulation_rules.apply_retirement_income: `bracket_fill_base = ... + oas`;
#   plan_drawdown_net's `bracket_fill_base` headroom). The entry's SECONDARY
#   claim — that the bracket-fill draw is not split across two spouses' separate
#   brackets — was the SAME single-household simplification carried by
#   `drawdown_flat_marginal_rate` clause (c); #363 PR 4 has since split the draw
#   (and the bracket-fill headroom) per spouse, so that simplification is now
#   closed too, not merely relocated.
#
# Both were caught by TestNoStaleCaveats, which pins every entry to a code
# anchor; the second was caught *in flight*, when #614 merged mid-review and CI
# went red on a branch that had been green locally an hour earlier. That is the
# mechanism working: continuing to print a caveat for an approximation somebody
# has since fixed is a FALSE disclosure. It corrodes trust exactly the way a
# missing disclosure does, and it is harder to notice, because it teaches the
# reader to skim the section. When an approximation is fixed, its entry leaves
# this file in the same PR.

# `_has_retirement_data()` was removed with #825: it existed ONLY to gate the
#   `rrif_forced_excess_tax_rate` approximation (its `applies=` predicate). #825
#   deleted that approximation (the forced RRIF minimum is now priced through the
#   real progressive + OAS-clawback path), leaving the helper with zero callers.
#   Per this file's own rule above — "when an approximation is fixed, its entry
#   leaves this file in the same PR" — its supporting predicate leaves too (DP#9).


# `drawdown_flat_marginal_rate` (#363/#579) — DELETED, not merely disabled. This
#   entry outlived its three clauses one at a time: (a) no re-bracketing of the
#   incremental draw — retired by #363 PR 1 (progressive bracket walk); (b) the
#   OAS 15% recovery tax not folded into the rate — retired by #363 PR 2 (the
#   clawback fixpoint); and finally (c) a couple's draw and its clawback priced
#   against ONE household schedule rather than split across two spouses' separate
#   bracket sets — retired by #363 PR 4. plan_drawdown_net now takes a
#   `per_member` split: each spouse's RRSP/RRIF slice re-brackets against, and
#   claws back OAS from, that spouse's OWN income
#   (retirement_transition.py:_KEY_OWNER; simulation_rules.apply_retirement_income
#   computes the per-member bases; apply_retirement_drawdown passes them when both
#   spouses are retired). With all three clauses gone the approximation no longer
#   exists, so its entry leaves this file in the same PR (TestNoStaleCaveats: a
#   caveat for a fixed approximation is a FALSE disclosure). The per-spouse
#   marginal rates this unlocked are what #711 (CPP sharing) and #712 (pension
#   split) needed in the live drawdown.


# `rrif_forced_excess_tax_rate` (#294/#301/#363) — DELETED, not merely disabled.
#   The forced RRIF minimum's tax used to be a flat placeholder marginal rate
#   evaluated at ``cpp + pension + max(net_shortfall, 40000)`` and applied to the
#   whole forced slice, with the OAS 15% recovery tax the minimum triggers
#   omitted entirely. Issue #825 routes it through the SAME machinery the
#   discretionary drawdown already uses: apply_rrif_minimum now prices each
#   spouse's forced slice via retirement_transition.price_forced_rrif_tax —
#   progressive re-bracketing (#363 PR 1) on top of that spouse's own recognized
#   income, the incremental OAS clawback (#363 PR 2) it triggers booked as
#   reduced OAS income, per spouse (#363 PR 4). With the flat placeholder gone
#   the approximation no longer exists, so its entry leaves this file in the same
#   PR (TestNoStaleCaveats: a caveat for a fixed approximation is a FALSE
#   disclosure).


# Objectives that sum balances with NO deduction for the tax owed on
# registered dollars. `max_terminal_wealth` says so in its own docstring
# ("Does NOT deduct future tax on RRSP withdrawals"). The after-tax
# objectives `max_after_tax_estate` (PR #616) and `min_after_tax_estate`
# (issue #1009, the die-with-near-zero mirror) must NOT carry this caveat —
# hence the predicate rather than `applies=None`.
_PRETAX_WEALTH_OBJECTIVES = {'max_terminal_wealth'}

# The objectives whose figure is derived from the after-tax estate under the
# SAME deemed-disposition math (compute_after_tax_estate): the maximising
# `max_after_tax_estate` and `min_after_tax_estate` (issues #1009/#1065/#1081:
# since #1081 it ranks the SPEND-DOWN surface -- drawable_after_tax -- with
# terminal debt priced as a pure penalty, no longer the plain negated
# estate). Every estate-figure caveat below applies equally to
# both — a household optimising toward die-with-zero runs the same estate
# defaults and the same point-in-time valuation, so suppressing the
# caveat under the min objective would be a false disclosure gap.
_AFTER_TAX_ESTATE_OBJECTIVES = {'max_after_tax_estate', 'min_after_tax_estate'}


def _pretax_objective_active(ctx: FidelityContext) -> bool:
    # DP#32: an unknown objective is reported, not silently exonerated.
    if ctx.objective_name is None:
        return True
    return ctx.objective_name in _PRETAX_WEALTH_OBJECTIVES


register(Approximation(
    id='terminal_wealth_is_pretax',
    summary=("The terminal-wealth ranking figure sums account balances at face value: "
             "a dollar inside an RRSP/RRIF counts the same as a dollar inside a TFSA, "
             "though the registered dollar still owes income tax on withdrawal or at "
             "death and the TFSA dollar does not"),
    biased_figure="terminal wealth (max_terminal_wealth objective), which over-values registered assets",
    direction=Direction.OVERSTATES,
    detail=("objective.py:_terminal_wealth() returns total_assets - total_debt with no "
             "tax deducted, over a simulation_state.py total_assets that is a gross sum "
             "of RRSP+TFSA+non-reg+... PR #616 added the max_after_tax_estate objective, "
             "which applies the deemed disposition properly; rank on that one to avoid "
             "this approximation entirely. This caveat is scoped to the objectives that "
             "remain pre-tax BY DESIGN, so it does not fire for the after-tax one."),
    issue='#580',
    applies=_pretax_objective_active,
))


def _after_tax_estate_objective_active(ctx: FidelityContext) -> bool:
    # Only fires for the objectives whose figure these defaults actually
    # shape -- the after-tax-estate family (max + its #1009 min mirror).
    return ctx.objective_name in _AFTER_TAX_ESTATE_OBJECTIVES


# ── epic #603 Track C Phase 2c (#600): `after_tax_estate_defaulted_assumptions`
# is GONE from this registry, not merely edited.
#
# It said the five estate assumptions rest on things "the input schema cannot
# yet express". That sentence is now FALSE — the contract's `estate` namespace
# expresses every one of them (spousal_rollover, per-account
# beneficiary/successor_holder, the real non-registered ownership split, the
# per-property principal-residence designation, life_insurance[], per-person
# mortality), `contract_estate._map_estate` maps them, and
# `estate.EstatePlan`/`compute_estate` consume them. A caveat that describes a
# limitation that no longer exists is a FALSE disclosure — exactly what
# TestNoStaleCaveats exists to catch, and exactly as corrosive as a missing one.
#
# Two NARROWER, still-true caveats replace it below. Neither is the old one
# renamed: the first fires only when a config declines to declare its elections
# at all (a real DP#32 absence, and a real possibility for an in-memory config,
# though never for a contract-sourced run), and the second declares a genuinely
# NEW, residual modelling gap that this phase surfaced rather than closed.


def _estate_elections_undeclared(ctx: FidelityContext) -> bool:
    """Fires only when the after-tax-estate figure is being reported for a config
    that never declared its estate elections — so the numbers are running on
    objective._UNDECLARED_ESTATE_DEFAULTS. A contract-sourced run always
    declares them (`estate` is a required key of the schema), so this is the
    in-memory/ad-hoc-config case."""
    if ctx.objective_name not in _AFTER_TAX_ESTATE_OBJECTIVES:
        return False
    from objective import estate_is_declared
    return not estate_is_declared(ctx.cfg or {})


register(Approximation(
    id='estate_elections_not_declared',
    summary=("This config declares no `estate` block, so the after-tax estate figure is "
             "running on defaulted elections: no spousal rollover, the TFSA treated as "
             "passing to a successor holder, the non-registered gain split 50/50 across "
             "the two terminal returns, and the residence assumed designated as the "
             "principal residence"),
    biased_figure=('after-tax estate / legacy to heirs (max_after_tax_estate objective), '
                    'and net_benefit for a leveraged household (post-#1034 it prices the SM '
                    'sleeve via the same estate path, so defaulted elections bias it too)'),
    direction=Direction.OVERSTATES,
    detail=("Every one of these is now an INPUT (epic #603 Track C Phase 2c / #600): the "
            "contract's `estate` namespace carries default_spousal_rollover, per-account "
            "rollover_overrides and beneficiary/successor_holder designations, "
            "per-property designated_principal_residence_years, life_insurance[], and "
            "assumptions.mortality. This caveat fires only because THIS config supplied "
            "none of them, so objective._UNDECLARED_ESTATE_DEFAULTS were used. Direction "
            "is OVERSTATES because the defaults are the favourable branch of each choice: "
            "the residence is assumed to attract the s.40(2)(b) exemption (worth ~$213k of "
            "tax on the #581 golden household if it does NOT), and the TFSA is assumed to "
            "keep its shelter. Declare the estate block and this caveat disappears — "
            "because the numbers stop being a guess."),
    issue='#600',
    applies=_estate_elections_undeclared,
))


register(Approximation(
    id='estate_is_a_point_in_time_valuation',
    summary=("The estate is valued at ONE date — the projection horizon — so the interval "
             "between the first and second death is not modelled: assets that roll to a "
             "survivor are not grown (or drawn down, or taxed) over the years they would "
             "actually be held, and a TFSA left to a beneficiary rather than a successor "
             "holder loses its shelter at a death this model never reaches"),
    biased_figure=('after-tax estate / legacy to heirs (max_after_tax_estate objective), '
                    'and net_benefit for a leveraged household (post-#1034 it prices the SM '
                    'sleeve via the same estate path, so the point-in-time valuation biases it too)'),
    direction=Direction.UNKNOWN,
    detail=("Phase 2c (#600) made the estate ELECTIONS real inputs, and the rollover "
            "election's bracket-compression effect is now priced exactly (on the #581 "
            "golden household: electing the rollover costs $78,525 MORE tax than declining "
            "it, because one combined terminal return runs the progressive brackets once "
            "instead of twice). What it does NOT price is the TIMING: countries/canada/"
            "estate.py values everything at a single horizon date, so it cannot model the "
            "years between the two deaths — during which rolled-over assets keep "
            "compounding (which would RAISE the eventual tax base) while a declined "
            "rollover has already paid its tax and compounds a smaller, after-tax pot "
            "(which would LOWER it). The two effects push in opposite directions, so the "
            "direction of the residual bias is genuinely UNKNOWN rather than conveniently "
            "favourable. The same gap is why EstatePlan.tfsa_successor_holder is consumed "
            "and reported (EstateResult.tfsa_shelter_ends) but moves no dollars: under the "
            "ITA a TFSA is tax-free at its death-date VALUE under BOTH designations, and "
            "the difference is entirely in the post-death growth this snapshot does not "
            "reach. Closing it needs a two-date (first-death / second-death) estate model, "
            "which is a real modelling extension, not a config gap."),
    issue='#600',
    applies=_after_tax_estate_objective_active,
))


register(Approximation(
    id='retirement_income_leaves_out_some_debt_costs',
    summary=("The retirement income score adds up each retired year's after-tax income "
             "and the savings withdrawn for spending, then subtracts what was paid on "
             "debts. It leaves out money taken from savings to repay a loan early or to "
             "buy a property, and the interest on a mortgage's re-borrowed part, which "
             "the projection never charges"),
    biased_figure='total after-tax retirement income (max_after_tax_income objective)',
    direction=Direction.OVERSTATES,
    detail=("objective.py:_debt_payments() counts the home's mortgage, a second "
             "property's mortgage, consumer loans, instalment plans, and the interest on "
             "a drawn home-equity line that the household paid. Interest added to a debt "
             "is left out, because nobody paid it that year. apply_sm_interest deducts "
             "the interest on the re-borrowed part from tax, but no rule pays it (#744)."),
    issue='#744',
    applies=lambda ctx: ctx.objective_name == 'max_after_tax_income',
))


def _net_benefit_objective_active(ctx: FidelityContext) -> bool:
    if ctx.objective_name is None:
        return True
    return ctx.objective_name == 'max_net_benefit'


register(Approximation(
    id='net_benefit_registered_tax_at_horizon',
    summary=("net_benefit prices the RRSP / RRIF / spousal RRSP / LIF / LIRA balances as "
             "a deemed disposition AT THE PROJECTION HORIZON, via the same estate path as "
             "max_after_tax_estate: it treats the horizon as the date of death, so it does "
             "not model a pre-death drawdown that would spread that income over "
             "lower-bracket years"),
    biased_figure='net_benefit ranking figure (the default objective, and the console headline)',
    direction=Direction.UNKNOWN,
    detail=("objective.py:compute_net_benefit() subtracts "
             "compute_estate(**_estate_call_args(...)).registered_tax -- the ITA "
             "s.146(8.8)/146.3(6) terminal inclusion, the SAME spelling "
             "max_after_tax_estate uses (issue #290, DP#9). What remains assumed: "
             "(1) the horizon is the date of death -- a household that instead draws "
             "the balance down over retirement would pay less (lower brackets) or more "
             "(OAS clawback, higher rates later), so the direction is UNKNOWN; "
             "(2) the terminal-year brackets are cfg tax.province at "
             "tax.start_year + len(results) - 1; "
             "(3) the primary's RRSP is taxed on the primary's return and the spouse's "
             "and spousal RRSP on the spouse's, but the LIF and LIRA balances are "
             "attributed wholly to the PRIMARY's return (the terminal YearResult carries "
             "no per-owner locked-in split); "
             "(4) undeclared estate elections fall back to "
             "objective._UNDECLARED_ESTATE_DEFAULTS (see "
             "'estate_elections_not_declared'); "
             "(5) the FHSA balance is still counted at face value with no terminal tax; "
             "(6) the leg is the estate's REGISTERED component only: on each terminal "
             "return the estate runs the registered income through the brackets from "
             "$0 and stacks the capital gains on top, while net_benefit prices the "
             "non-reg pot with its own marginal_rate -- so an election that shifts "
             "registered income between the two returns can move net_benefit while "
             "the estate's TOTAL tax does not move (see "
             "'net_benefit_sm_sleeve_cheaper_than_non_reg' for the same basis mismatch). "
             "Before #290 this leg re-projected a retirement drawdown on hidden "
             "constants and summed a key its rows never carried, pricing the terminal "
             "RRSP at $0."),
    issue='#290',
    applies=_net_benefit_objective_active,
))


# Issue #672: #661's VOI sweep measured that the estate election levers moved
# net_benefit by EXACTLY $0 -- a distinct, sharper claim ("no sensitivity",
# not "an approximation") that needs its own entry, per DP#32's
# caveat-vocabulary discipline. #1034 (SM sleeve) and #290 (registered
# balances) have since routed two pots through the estate path; this entry
# names the blindness that remains.
register(Approximation(
    id='net_benefit_omits_estate_elections',
    summary=("net_benefit prices the registered balances (issue #290) and the SM "
             "sleeve (issue #1034) via the estate code path, so the spousal-rollover "
             "election MOVES it; but it still prices the non-reg pot with its own "
             "marginal_rate (not the estate's progressive stacking + rollover), and it "
             "does not price TFSA / principal-residence / life-insurance at death at "
             "all -- so those estate elections remain inert; rank on "
             "max_after_tax_estate to see the FULL estate priced"),
    biased_figure=('net_benefit ranking figure (the default objective, and the console '
                    'headline) -- its partial blindness to the /estate election levers specifically'),
    direction=Direction.UNKNOWN,
    detail=("#661's VOI sweep (voi.py) measured /estate/default_spousal_rollover at $0 "
             "VOI under max_net_benefit and $84,998 under max_after_tax_estate on a "
             "reference household, before #1034 and #290 -- proof, not inference, that "
             "compute_net_benefit() (objective.py) then never routed through "
             "countries/canada/estate.py. Issue #1034 routed the SM sleeve's terminal "
             "deemed disposition through the same estate code path (DP#9, one "
             "spelling), and issue #290 did the same for the registered balances "
             "(RRSP / spousal RRSP / LIF / LIRA), so the spousal-rollover election and "
             "the per-account rollover overrides now move net_benefit. The blindness "
             "that remains is the NON-REG pot: net_benefit still prices it with its own "
             "marginal_rate, not the estate's progressive stacking + rollover, so the "
             "rollover's effect on the non-reg pot's deemed disposition does not move "
             "it; and TFSA (tax-free), principal-residence designation, and "
             "life-insurance death benefits are not priced at death at all. Rank on "
             "max_after_tax_estate to see the full estate priced, or read both: "
             "optimize.py prints them side by side whenever `estate` is declared "
             "(issue #672)."),
    issue='#672',
    applies=_net_benefit_objective_active,
))


register(Approximation(
    id='net_benefit_sm_sleeve_cheaper_than_non_reg',
    summary=("#1034 closed the SM sleeve's UNTAXED terminal gain but left a residual "
             "pro-leverage bias: net_benefit prices the SM sleeve's deemed disposition "
             "via the estate path (split across two terminal returns, progressive "
             "terminal-YEAR indexed brackets) but the non-reg pot via its own flat "
             "marginal_rate on ONE household return against START-year brackets -- so an "
             "IDENTICAL dollar of accrued gain is worth roughly 5% more inside the SM "
             "sleeve than outside it (measured: a $700k/$500k pot scores ~$674k as the "
             "sleeve vs ~$664k as non-reg, a ~$10k gap on a $200k gain). The two pots use "
             "different bases, not one; the inconsistency is not conservatively biased -- "
             "it favours leverage"),
    biased_figure=('net_benefit ranking figure (the default objective) -- the residual '
                    'cross-pot basis inconsistency that still tilts it toward leverage'),
    direction=Direction.UNKNOWN,
    detail=("compute_net_benefit charges the non-reg pot gain x inclusion x "
             "marginal_rate(retirement_income + ..., brackets_2026), but "
             "the SM sleeve via the estate path "
             "compute_estate(**_estate_call_args(...)).sm_investment_tax "
             "-- two terminal returns running progressive brackets "
             "from $0 on terminal-YEAR indexed brackets, with the rollover election. The "
             "estate path is the SAME spelling max_after_tax_estate uses (DP#9 for the SM "
             "sleeve), but the non-reg pot kept net_benefit's pre-#1034 formula, so the two "
             "pots are priced on inconsistent bases. Fixing it (routing the non-reg pot "
             "through the estate path too) would change net_benefit for every household "
             "with non-reg, not just leveraged ones, and is out of #1034's scope; tracked "
             "as a follow-up. Read max_after_tax_estate for a single consistent estate "
             "valuation."),
    issue='#1034',
    applies=_net_benefit_objective_active,
))


def _resp_child_label(child: dict) -> str:
    """A beneficiary's label, for naming it in a caveat (never a person name)."""
    label = child.get('name', child.get('id'))
    return label if label else 'a beneficiary'


def _resp_children_predating_projection(ctx: FidelityContext) -> list:
    """(label, birth_year_or_None) for children born before the projection.

    Issue #534. A child whose birth year precedes ``start_year`` has grant
    room (and possibly grants already received) that this model never saw.
    ``birth_year`` is None when the config does not date the child -- that is
    unknown, not absent, so the caveat still fires (DP#32: fail open).
    """
    cfg = ctx.cfg if ctx.cfg is not None else {}
    family = cfg.get('family', {})
    children = family.get('children', cfg.get('children', []))
    if isinstance(children, dict):
        children = list(children.values())
    assumptions = cfg.get('assumptions', {})
    start = assumptions.get('start_year', cfg.get('start_year'))
    if not children:
        return []
    if not start:
        return [(_resp_child_label(ch), None) for ch in children]
    accounts = cfg.get('accounts')
    if not isinstance(accounts, dict):
        accounts = {}
    composition = accounts.get('resp_composition')
    if not isinstance(composition, dict):
        composition = {}
    declared = composition.get('beneficiary_history')
    if declared is None:
        declared = {}
    out = []
    for ch in children:
        # Issue #295: a declared history that reaches before the projection
        # is the record this caveat says is missing. An EMPTY declaration does
        # not tell us whether unused room accrued before the horizon, so the
        # conservative #534 caveat still applies there.
        child_id = ch.get('id')
        if child_id is None:
            child_id = ch.get('name')
        history = declared.get(child_id)
        if history is None:
            child_name = ch.get('name')
            if child_name is not None and child_name != child_id:
                history = declared.get(child_name)
        if isinstance(history, dict) and (
                any(int(year) < start
                    for year, _ in history.get('contribution_years', []))
                or history.get('total_cesg_received', 0) > 0
                or history.get('total_qesi_received', 0) > 0
                or history.get('total_clb_received', 0) > 0):
            continue
        birth = ch.get('birth_year')
        if birth is None and ch.get('age') is not None:
            birth = start - ch.get('age')
        if birth is None or birth < start:
            out.append((_resp_child_label(ch), birth))
    return out


def _resp_room_accrual_partial(ctx: FidelityContext) -> bool:
    return bool(_resp_children_predating_projection(ctx))


def _describe_resp_room_accrual(ctx: FidelityContext) -> list:
    findings = []
    for label, birth in _resp_children_predating_projection(ctx):
        if birth is None:
            findings.append(
                f"{label}: birth year unknown, so grant room accrued before the "
                f"projection start is not modelled")
        else:
            findings.append(
                f"{label}: born {birth}, so grant room accrued before the "
                f"projection start is not modelled")
    return findings


register(Approximation(
    id='resp_grant_room_accrues_only_inside_the_projection',
    summary=("A beneficiary who predates the projection starts with NO modelled "
             "CESG room history: room is accrued from the projection start (or "
             "birth, if later) and grants received are counted only from modelled "
             "years, so accumulated room from before the horizon -- and the grants "
             "already paid -- are invisible. The contribution ceiling and the "
             "per-beneficiary split (issue #534) are computed from the room this "
             "model can see, so a family with pre-horizon room can fund less "
             "catch-up here than it really can; and a lifetime cap that should "
             "already be partly used reads as untouched"),
    biased_figure=('RESP grant entitlement (CESG) credited inside the projection, and '
                    'the RESP contribution ceiling derived from it'),
    direction=Direction.UNDERSTATES,
    detail=("resp_rules.grant_room_accrued counts years from the later of the child's "
             "birth, 2007, and RESPChild.room_accrual_start_year. FamilySimulation and the "
             "optimizer set that start to config.start_year unless the declared history "
             "contains a contribution year or grant before the projection. That is "
             "deliberate (DP#32): absent history is not a zero, so no pre-start room is "
             "invented. Declare accounts[kind=resp].resp.beneficiary_history with dated "
             "pre-projection contributions (and grants received) to model the full window "
             "and silence this caveat; an undeclared pre-existing RESP otherwise shows the "
             "base match only, never a fabricated catch-up."),
    issue='#534',
    applies=_resp_room_accrual_partial,
    findings=_describe_resp_room_accrual,
))


def _dollar_basis_unlabeled(ctx: FidelityContext) -> bool:
    assumptions = ctx.cfg.get('assumptions', {}) or {}
    return 'dollar_basis' not in assumptions


register(Approximation(
    id='unlabeled_dollar_basis',
    summary=("The config does not declare assumptions.dollar_basis, so it is not "
             "possible to state from the input alone whether headline dollar "
             "figures are nominal or real (today's) dollars"),
    biased_figure='every dollar-denominated headline figure (ambiguous units, not a numeric bias)',
    direction=Direction.UNKNOWN,
    detail=('See #597: retirement_analysis.py / make_retirement_input.py recast the '
            'retirement scenario into real dollars (real return, 0% real salary '
            'growth, frozen brackets) but previously the only record of that fact '
            'was a Python comment. Set assumptions.dollar_basis to "nominal" or '
            '"real" (and assumptions.base_year when real) to silence this caveat.'),
    issue='#597',
    applies=_dollar_basis_unlabeled,
))


# ── Issue #685: a belief that contradicts a signed rate ───────────────────
#
# NOT an approximation the CODE makes — a contradiction the INPUT contains.
# It is surfaced through this mechanism anyway, and deliberately: the
# household reads a rate off a signed mortgage, types a different one into
# `assumptions.rate_paths`, and gets a confident 44-year projection. Before
# the fix the belief silently won; now the signed rate wins, and the fact
# that the two disagreed is stated on every surface that prints a number
# derived from it. "The right one happened to win" is only half a fix —
# the next person to write a conflicting rate_path deserves to be told.

def rate_path_conflicts(cfg: dict) -> List[Dict]:
    """Contradictions between a declared (signed) liability rate and the
    `assumptions.rate_paths` belief for the same borrowing at year zero.

    Recorded by `input_contract.to_internal_config` (which is the only place
    that can see both the contract's `liabilities[]` and its
    `assumptions.rate_paths` at once); read here so every output surface can
    name the same liability and the same two rates the load-time warning did.
    """
    # DP#32: explicit absence-testing, never truthiness. `x or {}` here would
    # be the very idiom this fix exists to punish -- and the guard in
    # tests/architecture/test_dp32_zero_fallback.py caught it when this
    # function was first written that way.
    cfg = {} if cfg is None else cfg
    assumptions = cfg.get('assumptions')
    if assumptions is None:
        return []
    conflicts = assumptions.get('rate_path_conflicts')
    return [] if conflicts is None else list(conflicts)


def _describe_rate_path_conflicts(ctx: FidelityContext) -> List[str]:
    return [
        (f"{c['liability_kind']} {c['liability_id']!r}: SIGNED rate "
         f"{c['declared_rate']:.2%} (liabilities[].rate) vs. BELIEF "
         f"{c['believed_rate']:.2%} (assumptions.rate_paths.{c['liability_kind']}) "
         f"-- the SIGNED {c['declared_rate']:.2%} is what this run charges")
        for c in rate_path_conflicts(ctx.cfg)
    ]


register(Approximation(
    id='rate_path_contradicts_signed_rate',
    summary=("A declared assumptions.rate_paths belief contradicts the SIGNED rate on "
             "the liability it describes; the signed rate WINS at year zero (a rate "
             "path describes what the borrowing costs AFTER the current term, and "
             "cannot reprice a rate the contract has already pinned)"),
    biased_figure=("the cost of debt on the named liability -- mortgage/HELOC interest, "
                   "the after-tax Smith-Manoeuvre spread, and every ranking that "
                   "depends on them"),
    direction=Direction.UNKNOWN,
    detail=("contract_liabilities.py, _reconcile_rate_paths(): the run uses the rate declared "
            "on the liability, so the figures are computed from the FACT, not the "
            "belief. Direction is UNKNOWN because it names an inconsistency in the "
            "input, not a bias in the code: the belief may sit either side of the "
            "signed rate. Nothing is silently substituted -- but the document "
            "contains two different answers to the same question, and only one of "
            "them can be right. Reconcile them: set the rate path to the signed rate "
            "(or delete it) unless you meant it as a post-renewal belief, which it "
            "cannot be while it disagrees with the contract at year zero."),
    issue='#685',
    applies=lambda ctx: bool(rate_path_conflicts(ctx.cfg)),
    findings=_describe_rate_path_conflicts,
))


# ── Issue #766: two unreconciled spending figures ────────────────────────────────
#
# A contract can declare TWO answers to "how much does this household spend"
# and nothing reconciles them: `household_budget.annual_living_costs` (the
# working-life figure, MEASURED) and `assumptions.retirement.spending_target`
# (the retirement figure, often a GUESS). They are consumed by different
# subsystems (solvency #679 vs. decumulation #707) and never compared, so a
# guessed retirement target silently outranks a measured living-cost figure
# and the decumulation shortfall it produces is an artifact of the guess. Same
# defect class as #685 (a belief silently outranking a fact) in a different
# costume. Recorded by contract_assumptions._reconcile_spending_figures() (the only
# place both figures are visible at once) and read here so every surface that
# prints a decumulation number also names the two spending figures that
# disagree.

def spending_figure_conflicts(cfg: dict) -> List[Dict]:
    """A material disagreement between `household_budget.annual_living_costs`
    (working-life, measured) and `assumptions.retirement.spending_target`
    (retirement, often guessed). Recorded by `input_contract.to_internal_config`;
    read here so every output surface names the same two figures the load-time
    warning did (#685's same bridge for input contradictions)."""
    cfg = {} if cfg is None else cfg
    assumptions = cfg.get('assumptions')
    if assumptions is None:
        return []
    conflicts = assumptions.get('spending_figure_conflicts')
    return [] if conflicts is None else list(conflicts)


def _describe_spending_figure_conflicts(ctx: 'FidelityContext') -> List[str]:
    out = []
    for c in spending_figure_conflicts(ctx.cfg):
        lc = c.get('living_costs_confidence')
        lc_conf = 'no provenance entry' if lc is None else lc
        st = c.get('spending_target_confidence')
        st_conf = 'no provenance entry' if st is None else st
        out.append(
            f"household_budget.annual_living_costs = {c['living_costs']:.0f} "
            f"(provenance: {lc_conf}) vs. assumptions.retirement.spending_target "
            f"= {c['spending_target']:.0f} (provenance: {st_conf}) -- a "
            f"{c['ratio']:.2f}x gap. The decumulation sizes to the retirement "
            f"target; if it is a guess outranking a measured living cost, the "
            f"shortfall it produces is an artifact of the guess."
        )
    return out


register(Approximation(
    id='spending_figures_unreconciled',
    summary=("The contract declares two unreconciled spending figures -- a "
             "MEASURED working-life `household_budget.annual_living_costs` and a "
             "retirement `assumptions.retirement.spending_target` that is often a "
             "guess -- and a guessed target silently outranks the measured figure "
             "in the decumulation"),
    biased_figure=("the decumulation drawdown amount, the shortfall year, and the "
                  "total net spending reported unfunded"),
    direction=Direction.UNKNOWN,
    detail=("contract_assumptions.py, _reconcile_spending_figures(): the two figures "
            "are consumed by different subsystems (solvency #679 vs. decumulation "
            "#707) and never compared. They are not the same quantity (working-life "
            "vs. retirement), so a small gap is legitimate; the defect is a MATERIAL "
            "gap (ratio outside [0.75, 1.25]) where a guessed retirement target "
            "outranks a measured living-cost figure. Direction is UNKNOWN because it "
            "names an input inconsistency, not a code bias: the gap may sit either "
            "side. Reconcile them -- derive the retirement target from the measured "
            "living cost, or confirm the gap is intended."),
    issue='#766',
    applies=lambda ctx: bool(spending_figure_conflicts(ctx.cfg)),
    findings=_describe_spending_figure_conflicts,
))


# ── Issue #565: contribution room older than the document ───────────────
#
# Contribution room is declared once with its own `as_of`, and nothing aged it:
# a contribution made after that statement spends the room while the engine
# keeps ranking contributions against the older figure. The contract loader now
# refuses an older room unless the document's provenance sidecar names that
# room's pointer, so an acknowledged stale declaration is the one case that can
# still reach a run. It must remain a DECLARED fact on every output surface,
# not a load-time log line the household never sees.

def stale_contribution_rooms(cfg: dict) -> List[Dict]:
    """Acknowledged contribution rooms older than the document (#565)."""
    cfg = {} if cfg is None else cfg
    assumptions = cfg.get('assumptions')
    if assumptions is None:
        return []
    rooms = assumptions.get('stale_contribution_rooms')
    return [] if rooms is None else list(rooms)


def _describe_stale_contribution_rooms(ctx: FidelityContext) -> List[str]:
    return [
        (f"{room['pointer']}: {room['kind'].upper()} room "
         f"{room['contribution_room']:.2f} is dated {room['room_as_of']}, older "
         f"than the document's {room['document_as_of']}; its provenance entry "
         f"acknowledges the stale declaration")
        for room in stale_contribution_rooms(ctx.cfg)
    ]


register(Approximation(
    id='stale_contribution_room',
    summary=("A contribution-room declaration predates the document and is used "
             "as declared: the engine cannot tell whether contributions made "
             "after its statement already spent some of that room"),
    biased_figure=("the contribution-room ceiling and every contribution placement "
                  "or ranking computed against it"),
    direction=Direction.UNKNOWN,
    detail=("contract_people.stale_contribution_rooms(): room dated before the "
            "document is accepted only when /people/<i>/room/<kind> is named in "
            "the provenance sidecar. Direction is UNKNOWN because a later statement "
            "could show either more room (annual accrual) or less (contributions "
            "already made). Refresh the declaration, or keep the provenance entry "
            "to acknowledge that the ranking uses the older figure."),
    issue='#565',
    applies=lambda ctx: bool(stale_contribution_rooms(ctx.cfg)),
    findings=_describe_stale_contribution_rooms,
))


# ── Issue #707: a decumulation plan that runs out of money before the horizon ─
#
# NOT an approximation the CODE makes -- a RUNTIME RUIN the trajectory
# produced: the retirement drawdown could not deliver the net spending target
# because every drawable account was exhausted, and the run nonetheless
# completed and printed a confident terminal number. This is the repo's
# founding defect class (the engine silently substitutes zero), and it is
# surfaced through this mechanism deliberately, for the same reason #685's
# input contradiction is: every output surface that prints a number derived
# from the trajectory must also print the fact that the trajectory went
# bankrupt, or the number is a lie of omission. "The right terminal figure
# happened to print" is only half a fix -- the household needs to be told the
# money ran out in year N, $G short, not handed a number and left to infer it.
#
# Unlike the config-driven caveats above, this one's content depends on the
# TRAJECTORY, not the input alone: which year the shortfall first occurred and
# the size of the gap. The run's caller (optimize.main) records the
# worst-case (earliest-exhausting) summary onto assumptions.decumulation_shortfall
# after the run and before any surface renders, so the same finding reaches
# the console header, TXT, JSON, and HTML -- one spelling (DP#9), every
# surface (DP#32).

def _run_recorded_summary(cfg: dict, key: str, all_clear: Dict) -> Dict:
    """The ONE reader behind every run-recorded fidelity caveat (the #685/
    #707 bridge): the optimize caller writes a findings summary onto the
    cfg's ``assumptions`` block; the registry is built at import time and an
    Approximation is frozen, so a caveat can only READ what the run wrote.
    This helper is that read -- key and all-clear defaults supplied by each
    delegate (``decumulation_shortfall_summary`` / ``runway_summary`` /
    ``rrsp_refusal_summary``), which exist to give the shared mechanics a
    named, documented home per finding.

    Returns a FRESH copy of ``all_clear`` when nothing was recorded, so a
    caller mutating the returned dict cannot corrupt another reader or a
    later call (DP#3); a recorded summary is returned as recorded, never
    merged with or overwritten by the defaults."""
    assumptions = cfg.get('assumptions') if isinstance(cfg, dict) else None
    if assumptions is None:
        assumptions = {}
    recorded = assumptions.get(key)
    if recorded is None:
        return dict(all_clear)
    return recorded


def decumulation_shortfall_summary(cfg: dict) -> Dict:
    """The worst-case decumulation shortfall recorded on the run's config by
    the caller (``optimize.main``), or an all-False summary when no scenario
    exhausted its assets. Recorded as data, not recomputed here -- see
    ``_run_recorded_summary`` for the bridge; this lives at
    ``assumptions.decumulation_shortfall`` -- one spelling."""
    return _run_recorded_summary(cfg, 'decumulation_shortfall', {
        'engaged': False, 'exhausted': False,
        'first_shortfall_year': None, 'first_shortfall_gap': 0.0,
        'shortfall_years': 0, 'total_unmet': 0.0,
    })


def _describe_decumulation_shortfall(ctx: FidelityContext) -> List[str]:
    s = decumulation_shortfall_summary(ctx.cfg)
    if not s.get('exhausted'):
        return []
    year = s.get('first_shortfall_year')
    gap = s.get('first_shortfall_gap', 0.0)
    yrs = s.get('shortfall_years', 0)
    unmet = s.get('total_unmet', 0.0)
    return [
        (f"first shortfall in year {year}: the retirement drawdown could not "
         f"deliver ${gap:,.0f} of the net spending target -- every drawable "
         f"account was exhausted"),
        (f"{yrs} shortfall year(s) across the trajectory; ${unmet:,.0f} of net "
         f"spending went unfunded in total"),
    ]


def _has_decumulation_shortfall(ctx: FidelityContext) -> bool:
    return bool(decumulation_shortfall_summary(ctx.cfg).get('exhausted'))


register(Approximation(
    id='decumulation_shortfall',
    summary=("The retirement drawdown exhausted every drawable account before the "
             "projection horizon ended -- a year arrived where the net spending "
             "target could not be met, and the run nonetheless completed and "
             "printed a terminal figure. That figure is the ledger's truth "
             "(what the balances say), NOT an achievable retirement: the "
             "household ran out of money"),
    biased_figure=("terminal net worth / retirement income -- the headline figure "
                   "a bankrupt plan still prints with confidence, and any ranking "
                   "that scores it side-by-side with a non-bankrupt plan"),
    direction=Direction.UNKNOWN,
    detail=("YearResult.drawdown_shortfall (rules_drawdown._settle_rrif_spending_slice) "
            "records the per-year NET gap left unfunded when selling what is left "
            "cannot pay it; decumulation.summarize_drawdown_shortfall folds a "
            "trajectory into {exhausted, first_shortfall_year, first_shortfall_gap, "
            "shortfall_years, total_unmet}; optimize.main records the worst case "
            "(earliest-exhausting scenario) onto assumptions.decumulation_shortfall so "
            "this caveat can name the year and the gap on every surface. Direction "
            "is UNKNOWN because this names a runtime ruin, not a code approximation: "
            "the terminal figure may be high (an illiquid house, an estate the "
            "bankrupt household will not live to spend) or zero, and the bias is "
            "that the figure is reported at all as if reachable. Distinct from "
            "solvency ruin (#679, the cash-flow identity against declared "
            "household_budget.annual_living_costs): a household whose drawdown ran "
            "out may also fail the cash-flow identity, and both are surfaced."),
    issue='#707',
    applies=_has_decumulation_shortfall,
    findings=_describe_decumulation_shortfall,
))


# ── Issue #758: runway caveats ────────────────────────────────────────────
#
# Runway (months-to-ruin after a dated income shock) reuses the #679 solvency
# verdict as-is, which by construction counts the year's booked contributions
# as a committed outflow and treats ALL of household_budget.annual_living_costs
# as rigid. Both UNDERSTATE runway (the household would in reality stop saving
# and compress discretionary spend under a shock). The safe direction -- a
# runway that errs short -- but a number that flatters is the defect class this
# repo exists to kill, so the bias is surfaced here, not hidden. Two further
# caveats name the liquidation waterfall's real-world fragility: an unsecured
# credit line a lender can cut, and an ordering that liquidates non-reg before
# TFSA (the engine's #679 order differs from the issue's suggested order).

def runway_summary(cfg: dict) -> Dict:
    """The worst-case (shortest-runway) scenario's verdict recorded on the run's
    config by optimize.main (runway.worst_runway_summary), or an all-False
    summary when no scenario engaged. Recorded as data, not recomputed here
    -- see ``_run_recorded_summary`` for the bridge; this lives at
    ``assumptions.runway`` -- one spelling."""
    return _run_recorded_summary(cfg, 'runway', {
        'engaged': False, 'runway_months': None,
        'relies_on_credit_facility': False, 'taxed_accounts_drawn': [],
        'scenario_label': None, 'unengaged_reason': None,
    })


def _has_engaged_runway(ctx: FidelityContext) -> bool:
    return bool(runway_summary(ctx.cfg).get('engaged'))


def _runway_leaves_costs_out(ctx: FidelityContext) -> bool:
    """Issue #625: a ruin was found, but some costs were unknown or unchecked."""
    return _has_engaged_runway(ctx) and runway_summary(ctx.cfg).get('unengaged_reason') is not None


def _runway_discretionary_split_declared(ctx: FidelityContext) -> bool:
    """Issue #761: True when the contract declared
    household_budget.discretionary_fraction -- the split that lets the
    solvency/runway identity compress discretionary spending under a shock.
    Absent (None) means "no split" -- the whole scalar is treated as rigid.
    """
    hb = (ctx.cfg.get('household_budget') if isinstance(ctx.cfg, dict) else None) or {}
    return hb.get('discretionary_fraction') is not None


def _runway_relies_on_credit(ctx: FidelityContext) -> bool:
    return bool(runway_summary(ctx.cfg).get('relies_on_credit_facility'))


register(Approximation(
    id='runway_treats_all_spend_as_rigid',
    summary=("Runway treats every dollar of household_budget.annual_living_costs "
             "as non-discretionary -- the contract declares no discretionary/"
             "non-discretionary split, so a household that would compress dining "
             "out, vacations and entertainment under a shock is modelled as keeping "
             "them. This UNDERSTATES runway (the true runway is longer)"),
    biased_figure='runway (months to insolvency after an income shock)',
    direction=Direction.UNDERSTATES,
    detail=("The contract's household_budget.annual_living_costs is a single scalar "
            "(schema/input_schema.json $defs/household_budget); the household "
            "declared no discretionary_fraction, so there is no field marking part "
            "of it discretionary. runway.compute_runway reuses the #679 solvency "
            "identity, which reads the whole scalar as the committed outflow. "
            "Declare household_budget.discretionary_fraction (issue #761) to engage "
            "the discretionary-compression path under a shock; this caveat is "
            "suppressed once a split is declared, so the output always states which "
            "assumption it is making (DP#32)."),
    issue='#758',
    applies=lambda ctx: (_has_engaged_runway(ctx) and not _runway_leaves_costs_out(ctx)
                         and not _runway_discretionary_split_declared(ctx)),
))


# Issue #625: the opposite bias. A dated bill can ruin a household that declares
# no budget; that ruin is real, but nothing was charged for its living costs.
register(Approximation(
    id='runway_leaves_costs_out',
    summary=("Runway was measured without all of the household's costs, so the "
             "costs left out would make the money run out sooner. This OVERSTATES "
             "runway (the true runway is shorter)"),
    biased_figure='runway (months to insolvency after an income shock)',
    direction=Direction.OVERSTATES,
    detail=("simulation_rules.apply_solvency charges only what is declared: "
            "without household_budget.annual_living_costs, a working year is "
            "checked against its debt payments, contributions, fees, dated expenses, "
            "purchases and property costs alone. "
            "runway.compute_runway still reports a ruin found that way, because "
            "it is real. Declare household_budget.annual_living_costs to measure "
            "the runway."),
    issue='#625',
    applies=_runway_leaves_costs_out,
    findings=lambda ctx: [runway_summary(ctx.cfg)['unengaged_reason']],
))


# Issue #761: the counterpart caveat -- when a discretionary split IS
# declared, the identity compresses the discretionary portion to ZERO under a
# dated income shock. That is a LABELLED stress assumption (a household in
# genuine distress stops dining out and taking vacations; it does not stop
# buying groceries or paying insurance), not a silent default. Surfaced so a
# reader knows the runway figure assumes full discretionary compression, and
# can judge whether a partial cut is more realistic for this household.
register(Approximation(
    id='runway_compresses_discretionary_under_shock',
    summary=("Under a dated income shock the runway identity compresses the "
             "declared discretionary portion of household_budget.annual_living_costs "
             "to ZERO (restaurants, vacations, entertainment cut entirely) while the "
             "non-discretionary core (groceries, utilities, insurance, debt service) "
             "stays rigid. This OVERSTATES runway vs the all-rigid case -- a real "
             "household may keep some discretionary spend"),
    biased_figure='runway (months to insolvency after an income shock)',
    direction=Direction.OVERSTATES,
    detail=("simulation_rules.apply_solvency charges living_costs * (1 - "
            "discretionary_fraction) as the spending outflow in any working-life "
            "year where income_shock_active is True (a decisions.income[] override "
            "reduced income below baseline). The compression-to-zero rule is a "
            "documented stress assumption (issue #761), surfaced here rather than "
            "silently absorbed; a household that would keep some discretionary spend "
            "under a shock should read the runway as an upper bound on the "
            "compressible benefit. The non-discretionary portion, debt service, and "
            "committed installments (#759) are never compressed."),
    issue='#761',
    applies=lambda ctx: _has_engaged_runway(ctx) and _runway_discretionary_split_declared(ctx),
))


register(Approximation(
    id='runway_counts_contributions_as_committed',
    summary=("Runway counts the year's booked RRSP/TFSA/non-reg contributions as a "
             "committed outflow -- the engine keeps booking them (clamped to room, "
             "not affordability) and the #679 waterfall liquidates to cover. A "
             "household in real distress stops contributing; modelling it as "
             "committed UNDERSTATES runway (and adds the tax friction of "
             "contribute-then-liquidate)"),
    biased_figure='runway (months to insolvency after an income shock)',
    direction=Direction.UNDERSTATES,
    detail=("simulation_rules.apply_solvency's cash-flow identity includes "
            "contributions_total on the required side; runway.compute_runway reads "
            "the resulting solvency_shortfall as-is rather than re-simulating a "
            "contributions-off path (DP#9: one spelling of the identity). The "
            "double-handling costs only the liquidation tax on the contributed "
            "dollars, a small pessimism on top of the larger one above."),
    issue='#758',
    applies=_has_engaged_runway,
))


register(Approximation(
    id='runway_relies_on_uncollateralized_credit',
    summary=("A runway figure that drew a revolving credit facility assumes the "
             "lender does not reduce or cancel it -- a lender can cut an unsecured "
             "line exactly when the borrower most needs it. The runway is contingent "
             "on a credit line that may not be there"),
    biased_figure='runway (months to insolvency after an income shock)',
    direction=Direction.OVERSTATES,
    detail=("The #679 waterfall's second rung draws liabilities[kind=line_of_credit] "
            "(issue #689). The draw is real debt at the declared rate, but the "
            "modelling assumes the facility stays available at its declared limit "
            "through the shock -- no lender-behaviour model exists. Direction is "
            "OVERSTATES: a runway leaning on a cuttable line is shorter than reported."),
    issue='#758',
    applies=_runway_relies_on_credit,
    findings=lambda ctx: [
        (f"the worst-case scenario "
         f"{'(' + repr(s.get('scenario_label')) + ') ' if s.get('scenario_label') else ''}"
         f"drew its revolving credit facility to fund the gap")
        for s in [runway_summary(ctx.cfg)]
        if s.get('relies_on_credit_facility')
    ],
))


register(Approximation(
    id='runway_waterfall_order',
    summary=("The liquidation waterfall draws non-registered BEFORE TFSA; the "
             "conventional emergency order is TFSA first (tax-free, instantly "
             "liquid, room restored next January). Runway reflects the engine's "
             "actual order, not the conventional one"),
    biased_figure='runway (months to insolvency after an income shock) and the tax paid to fund the gap',
    direction=Direction.UNKNOWN,
    detail=("rules_solvency.apply_solvency pays a shortfall in the order "
            "emergency_reserve -> revolving_credit -> non_reg -> tfsa -> registered -> "
            "lif -> fhsa. "
            "Reordering the shared #679 waterfall is out of scope for #758 (it would "
            "move the golden invariant and the ruin model is shared), so the runway "
            "number uses the engine's order and the difference is disclosed here. "
            "The counter-intuitive RRSP point -- a withdrawal in a job-loss year is "
            "taxed at an unusually LOW marginal rate, because that year's income is "
            "low -- the engine ALREADY gets right: the sale is taxed "
            "through its owner's brackets, on top of what that person earned this "
            "year. Direction UNKNOWN: liquidating non-reg first crystallises "
            "a capital gain (worse for tax) but preserves the TFSA's tax-free "
            "compounding (better for the long run) -- the net depends on the gain "
            "fraction and the horizon, which the run's own numbers already reflect."),
    issue='#758',
    applies=_has_engaged_runway,
))


def _runway_is_interpolated(ctx: FidelityContext) -> bool:
    s = runway_summary(ctx.cfg)
    return bool(s.get('engaged') and s.get('runway_months') is not None)


register(Approximation(
    id='runway_months_is_linear_interpolation',
    summary=("The runway headline is a LINEAR interpolation inside an honest "
             "bracket: the engine steps in years, and the months figure assumes "
             "uniform monthly burn within the ruin year. The bracket "
             "[start-of-ruin-year, end-of-ruin-year] is structural and always "
             "co-reported; the point estimate can be off by up to half a year"),
    biased_figure='runway (months to insolvency after an income shock) -- the point estimate',
    direction=Direction.UNKNOWN,
    detail=("runway.compute_runway interpolates as months_to_start_of_ruin_year + "
            "(covered/shortfall) * 12, where covered/shortfall is the #679 waterfall's "
            "own measurement of how far the liquid stock stretched in the ruin year. "
            "The uniform-burn assumption ignores that the shock year's income is "
            "day-count-blended by #674, so the true exhaustion month is within the "
            "bracket but not necessarily at the linear point. The bracket is always "
            "shown beside the point (DP#32: an estimate must be labelled as one). "
            "Direction UNKNOWN: uniform burn can land early or late depending on the "
            "blended-income shape within the ruin year."),
    issue='#758',
    applies=_runway_is_interpolated,
))


# ── Issue #170: refused RRSP contributions (a runtime fact, not a code
# approximation). When a household's declared RRSP contributions exceed the
# contributor's room, ``apply_contributions`` clips the excess -- and before
# #170 the clipped slice simply VANISHED: booked $0, no warning, no redirect,
# no disclosure. The per-year refusal amounts now ride every YearResult
# (rrsp_contribution_refused_own / _spousal / _spouse_own #176), and the
# optimize caller records
# the trajectory summary onto assumptions.rrsp_contribution_refused (the same
# bridge #707's decumulation_shortfall uses), so this caveat can name the
# first refused year and the refused totals on every surface. Direction is
# UNKNOWN because the bias runs both ways: the modeled balances UNDERSTATE the
# household's real position (the budgeted money exists off-model) while any
# plan derived from the output OVERSTATES the savings the household believes
# it deployed -- and in reality the money would either sit unsheltered or
# incur the CRA's 1%/month excess-contribution tax (T1-OVP).

def rrsp_refusal_summary(cfg: dict) -> Dict:
    """The run-recorded RRSP-refusal summary (written by the optimize caller
    onto ``assumptions.rrsp_contribution_refused``), or an all-clear summary
    when no contribution was refused. Recorded as data, not recomputed here
    -- see ``_run_recorded_summary`` for the bridge (#685/#707)."""
    return _run_recorded_summary(cfg, 'rrsp_contribution_refused', {
        'engaged': False, 'first_refused_year': None,
        'refused_own_total': 0.0, 'refused_spousal_total': 0.0,
        'refused_spouse_own_total': 0.0,
    })


def _has_rrsp_refusal(ctx: FidelityContext) -> bool:
    return bool(rrsp_refusal_summary(ctx.cfg).get('engaged'))


def _describe_rrsp_refusal(ctx: FidelityContext) -> List[str]:
    s = rrsp_refusal_summary(ctx.cfg)
    if not s.get('engaged'):
        return []
    year = s.get('first_refused_year')
    own = s.get('refused_own_total', 0.0)
    spousal = s.get('refused_spousal_total', 0.0)
    spouse_own = s.get('refused_spouse_own_total', 0.0)
    parts = []
    if year is not None:
        parts.append(f"first refused contribution in year {year}")
    if own > 0:
        parts.append(f"${own:,.0f} of declared OWN RRSP contributions were "
                     f"refused (above the contributor's room)")
    if spousal > 0:
        parts.append(f"${spousal:,.0f} of declared SPOUSAL RRSP contributions "
                     f"were refused (the contributor's pool was exhausted)")
    if spouse_own > 0:
        parts.append(f"${spouse_own:,.0f} of contributions declared to the "
                     f"SPOUSE'S OWN RRSP were refused (above the spouse's "
                     f"own room)")
    parts.append("the refused amounts were NOT redirected -- they entered no "
                 "account; a plan reading these contributions as made is wrong")
    return parts


register(Approximation(
    id='rrsp_contribution_refused',
    summary=("Declared RRSP contributions exceeded the contributor's room and "
             "the engine REFUSED the excess: the money booked $0 -- it entered "
             "no account, spilled nowhere, and stayed in no cash line. The "
             "output shows a plan whose contributions were not all made"),
    biased_figure=("any plan or ranking that assumes the declared RRSP "
                   "contributions were made; the household's real-world "
                   "contribution would either sit unsheltered or trigger the "
                   "CRA's 1%-per-month excess-contribution tax (T1-OVP)"),
    direction=Direction.UNKNOWN,
    detail=("apply_contributions clamps each declared contribution to the "
            "room remaining (own first, spousal from the remainder of the "
            "contributor's pool). Before #170 the clipped slice was dropped "
            "by the bare min() with no record. Now the per-year refusals are "
            "on YearResult.rrsp_contribution_refused_own/_spousal/_spouse_own "
            "(#176), and the "
            "run-wide totals are recorded onto assumptions."
            "rrsp_contribution_refused so this caveat fires identically in "
            "TXT/JSON/HTML. The optimizer rarely trips this (it ranks splits "
            "by net benefit and prefers fully-deployed ones); it bites when a "
            "household declares its contribution split manually."),
    issue='#170',
    applies=_has_rrsp_refusal,
    findings=_describe_rrsp_refusal,
))


# ── Issue #286: the RRSP deduction is capped at the tax it can reduce ──────
#
# A deduct-now contribution larger than the contributor's taxable income can
# absorb is no longer refunded at contribution x top marginal rate: the ledger
# claims only the useful slice (bracket-fill, down to the lowest taxed income)
# and CARRIES the rest forward (ITA s.146(5), Schedule 7). The carried amount
# is deducted in a later year against that year's taxable income -- a
# projection, valued at a projected rate. The deduction base is the
# contributor's prologue taxable income (employment + rental/loan income -
# interest - CCA) plus, once retired, their CPP/pension/OAS and forced RRIF
# minimum; the DISCRETIONARY drawdown is sized later in the fold and is
# outside it, so a carry can outlast a retiree whose only taxable income is
# that drawdown. Both are runtime facts, recorded by the optimize caller onto
# assumptions.rrsp_deduction_carried_forward.

def rrsp_carry_forward_summary(cfg: dict) -> Dict:
    """The run-recorded RRSP deduction carry-forward summary (written by the
    optimize caller onto ``assumptions.rrsp_deduction_carried_forward``), or
    the all-clear summary when no scenario carried a deduction forward."""
    return _run_recorded_summary(cfg, 'rrsp_deduction_carried_forward', {
        'engaged': False, 'first_carried_year': None,
        'first_carried_amount': 0.0, 'max_carried_forward': 0.0,
        'carried_at_horizon_end': 0.0,
    })


def _has_rrsp_carry_forward(ctx: FidelityContext) -> bool:
    return bool(rrsp_carry_forward_summary(ctx.cfg).get('engaged'))


def _describe_rrsp_carry_forward(ctx: FidelityContext) -> List[str]:
    s = rrsp_carry_forward_summary(ctx.cfg)
    if not s.get('engaged'):
        return []
    parts = [
        (f"year {s['first_carried_year']}: RRSP contributions exceeded the "
         f"deduction still useful against that year's taxable income; "
         f"${s['first_carried_amount']:,.0f} was carried forward undeducted "
         f"(not refunded that year)"),
        (f"largest year-end carry-forward: ${s['max_carried_forward']:,.0f}"),
    ]
    if s['carried_at_horizon_end'] > 0:
        parts.append(
            f"${s['carried_at_horizon_end']:,.0f} was still undeducted at the "
            f"end of the horizon -- the model never claimed it (the "
            f"discretionary retirement drawdown is outside the deduction "
            f"base)")
    return parts


register(Approximation(
    id='rrsp_deduction_carried_forward',
    summary=("An RRSP contribution exceeded the deduction that could still "
             "reduce that year's tax, so the excess was carried forward "
             "undeducted and is claimed in later years at a PROJECTED income "
             "and rate -- not refunded in the contribution year"),
    biased_figure=("rrsp_tax_savings (the RRSP refund) in the years after the "
                   "carry, and any ranking that sums it"),
    direction=Direction.UNKNOWN,
    detail=("apply_rrsp_deduction claims each contributor's undeducted "
            "contributions against their own taxable income, bracket-fill, "
            "down to the lowest taxed income (rrsp_ledger.claim_useful_"
            "deductions), and the ledger keeps the rest (YearResult."
            "rrsp_deduction_carried_forward). The later claim is valued at "
            "that later year's projected taxable income, which may be higher "
            "or lower than the contribution year's. The deduction base is the "
            "prologue's taxable income plus, for a retired contributor, their "
            "CPP/pension/OAS and forced RRIF minimum; the discretionary "
            "drawdown is sized later in the fold and is outside it, so a "
            "carry can remain unclaimed for a retiree living on that drawdown "
            "(understating the refund). Net sign UNKNOWN."),
    issue='#286',
    applies=_has_rrsp_carry_forward,
    findings=_describe_rrsp_carry_forward,
))


def _adult_rrsp_members(cfg: dict) -> List[Dict]:
    """The primary and the spouse member dicts (the two roles the RRSP
    deduction ledger holds), from the internal config."""
    if not isinstance(cfg, dict):
        return []
    family = cfg.get('family')
    if not isinstance(family, dict):
        return []
    return [m for m in family.get('members', [])
            if isinstance(m, dict) and m.get('role') in ('primary', 'spouse')]


def _undeducted_undeclared_members(cfg: dict) -> List[str]:
    return [m['role'] for m in _adult_rrsp_members(cfg)
            if 'rrsp_room_accumulated' in m
            and 'rrsp_undeducted_contributions' not in m]


def _has_undeclared_undeducted(ctx: FidelityContext) -> bool:
    return bool(_undeducted_undeclared_members(ctx.cfg))


def _describe_undeclared_undeducted(ctx: FidelityContext) -> List[str]:
    return [
        (f"{role}: RRSP room is declared but undeducted contributions are "
         f"not -- the deduction ledger started empty. Declare "
         f"room.rrsp.undeducted_contributions (Notice of Assessment > RRSP "
         f"deduction limit statement > unused RRSP contributions available "
         f"to deduct); 0 is a valid answer")
        for role in _undeducted_undeclared_members(ctx.cfg)
    ]


register(Approximation(
    id='rrsp_undeducted_contributions_undeclared',
    summary=("RRSP contributions already made but not yet deducted were not "
             "declared, so the deduction ledger starts empty: any carried-"
             "forward deduction on the Notice of Assessment is missing from "
             "the projection"),
    biased_figure="rrsp_tax_savings (the RRSP refund) in the early years",
    direction=Direction.UNDERSTATES,
    detail=("SimState.initial seeds the RRSP deduction ledger only from a "
            "declared people[].room.rrsp.undeducted_contributions. When it is "
            "absent the engine does not assume zero silently -- it starts the "
            "ledger empty and says so here. Declaring it (even as 0) clears "
            "this caveat."),
    issue='#286',
    applies=_has_undeclared_undeducted,
    findings=_describe_undeclared_undeducted,
))


def _rrsp_room_declared(ctx: FidelityContext) -> bool:
    return any(m.get('rrsp_room_accumulated', 0) > 0
               for m in _adult_rrsp_members(ctx.cfg))


register(Approximation(
    id='rrsp_refund_excludes_credits',
    summary=("The RRSP refund is the bracket tax the deduction removes from "
             "the contributor's taxable income, before non-refundable credits "
             "(basic personal amount, etc.): at low income, where credits "
             "already bring the tax to zero, the modelled refund is too high"),
    biased_figure="rrsp_tax_savings (the RRSP refund) for a low-income contributor",
    direction=Direction.OVERSTATES,
    detail=("rrsp_ledger.claim_useful_deductions caps the claim at the lowest "
            "taxed income from the loaded brackets (lowest_taxed_floor) and "
            "values it bracket-fill, so the refund never exceeds the pre-"
            "credit tax on the contributor's taxable income. The brackets "
            "carry no zero-rate band for the basic personal amount and the "
            "refund ignores other credits and OAS recovery, so it is an upper "
            "bound. Routing the deduction through the full tax computation is "
            "the #105 follow-up."),
    issue='#286',
    applies=_rrsp_room_declared,
))


# ── Issue #141: the annualized superficial-loss window ─────────────────────
#
# ITA s.53(1)(c)'s superficial-loss window is 61 days wide (30 days ending on
# the disposition + 30 days after). The engine's step is a YEAR and it cannot
# see intra-year timing, so the registered `superficial_loss` rule evaluates
# the window at two annual steps: a loss realized in step Y is denied when the
# household re-acquires in Y or Y+1 (unless the household declared non-identical
# substitute pairs), denied dollars are deferred into repurchase ACB under
# s.53(1)(f), and a loss with no Y+1 repurchase is released into Y+1's
# settlement -- one step late. Both directions err toward denial (conservative),
# but the abstraction is real: a January disposition and a December repurchase
# are >61 days apart in reality yet in-window here, and the released loss's
# benefit lands a year late. Surfaced through this registry for the same reason
# as every other disclosure: an output surface that prints a capital-loss
# benefit without saying the window was evaluated at year granularity is a lie
# of omission. The content depends on the TRAJECTORY (whether any loss was
# denied/held), so it rides the run-recorded bridge (#685/#707): the optimize
# caller writes the worst-across-scenarios summary onto
# assumptions.superficial_loss before any surface renders.

def superficial_loss_summary(cfg: dict) -> Dict:
    """The run-recorded superficial-loss summary (written by the optimize
    caller onto ``assumptions.superficial_loss``), or an all-clear summary
    when no loss was denied or held. Recorded as data, not recomputed here
    -- see ``_run_recorded_summary`` for the bridge (#685/#707)."""
    return _run_recorded_summary(cfg, 'superficial_loss', {
        'engaged': False, 'first_denied_year': None,
        'denied_total': 0.0, 'acb_added_total': 0.0,
        'pending_years': 0,
    })


def _has_superficial_loss(ctx: FidelityContext) -> bool:
    return bool(superficial_loss_summary(ctx.cfg).get('engaged'))


def _describe_superficial_loss(ctx: FidelityContext) -> List[str]:
    s = superficial_loss_summary(ctx.cfg)
    if not s.get('engaged'):
        return []
    parts = []
    year = s.get('first_denied_year')
    denied = s.get('denied_total', 0.0)
    acb = s.get('acb_added_total', 0.0)
    held = s.get('pending_years', 0)
    if year is not None:
        parts.append(f"first denial in projection year {year}")
    if denied > 0:
        parts.append(f"${denied:,.0f} of realized capital losses were denied "
                     f"as superficial (ITA s.53(1)(c))")
    if acb > 0:
        parts.append(f"the full ${acb:,.0f} was DEFERRED into the repurchased "
                     f"property's ACB under s.53(1)(f) -- it resurfaces on a "
                     f"genuine later disposition, it is not destroyed")
    if held > 0:
        parts.append(f"{held} year(s) held a loss over to the next year's "
                     f"window check")
    parts.append("the 61-day statutory window was evaluated at ANNUAL step "
                 "granularity: the engine cannot see intra-year timing, so "
                 "both directions err toward denial")
    return parts


register(Approximation(
    id='superficial_loss_annual_window',
    summary=("ITA s.53(1)(c)'s 61-day superficial-loss window was evaluated "
             "at annual-step granularity: losses whose household repurchase "
             "lands in the same or the immediately following annual step were "
             "denied and deferred into repurchase ACB, and both directions of "
             "the abstraction err toward denial"),
    biased_figure=("the realized capital-loss benefit -- the carry-forward "
                   "pool and the year of its availability; a non-superficial "
                   "loss whose window straddles the step boundary reaches the "
                   "pool one year late"),
    direction=Direction.UNDERSTATES,
    detail=("The engine's step is a year; the statutory window is 61 days. "
            "The registered `superficial_loss` rule denies a loss when the "
            "household re-acquires in the same or next annual step (absent a "
            "declared non-identical substitute pair), defers the denial into "
            "repurchase ACB (s.53(1)(f)), and releases an unpurchased loss "
            "into the next step's settlement. A January disposition followed "
            "by a December repurchase is >61 days apart in reality but "
            "in-window here; identity of property is evaluated by DECLARATION "
            "(decisions.superficial_loss.substitute_pairs), not per-security "
            "matching. The run-wide facts are recorded onto "
            "assumptions.superficial_loss so this caveat fires identically in "
            "TXT/JSON/HTML (DP#9)."),
    issue='#141',
    applies=_has_superficial_loss,
    findings=_describe_superficial_loss,
))


# ── Issue #136: mixed-pot MER limitation ───────────────────────────────────
#
# When a household declares `mer` on accounts of a growth-pot kind where OTHER
# accounts of the same kind declare no `mer`, AND every MER-flagged account
# opens at $0, the loader sets that kind's `mer_rate` to 0.0 (#136's
# mixed-pot-zero fallback). The engine tracks per-owner pots, not per-account
# sub-balances, so the loader cannot know what share of future contributions
# flows to the flagged vs non-flagged accounts — charging the whole pot the
# flagged rate would tax the non-flagged money a fee it never declared.
# Setting mer_rate = 0.0 is the honest (smallest-bias) mechanism: the flagged
# accounts have B=0, so fee = 0 (correct by definition), and the non-flagged
# money is fee-free (correct — it declared no fee). But the limitation is
# real and must surface, not stay silent: the flagged accounts' fee is
# unmodeled for the whole run, so any ranking or figure that depends on the
# flagged accounts' net growth is biased (the fees those accounts WOULD pay
# once funded are absent).
#
# Recorded by contract_accounts._map_account_overrides onto the run's
# assumptions (assumptions.mer_mixed_pot), mirroring the #685/#707 bridge: the
# loader is the only place that sees both the per-account `mer` declarations
# and the per-account opening balances, so it records the disclosure and
# this registry reads it back. Direction is UNKNOWN because the unmodeled
# fee could sit either side of the figure the household needs (it depends on
# how much of the pot the flagged accounts would eventually hold, which the
# engine cannot know).

def mer_mixed_pot(cfg: dict) -> List[Dict]:
    """Kinds where the #136 mixed-pot-zero fallback fired: a growth-pot kind
    with at least one MER-flagged account opening at $0 alongside at least
    one non-MER account of the same kind. Recorded by
    `contract_accounts._map_account_overrides` onto
    `assumptions.mer_mixed_pot`; read here so every output surface names the
    same accounts and kinds the load-time fallback handled silently."""
    cfg = {} if cfg is None else cfg
    assumptions = cfg.get('assumptions')
    if assumptions is None:
        return []
    records = assumptions.get('mer_mixed_pot')
    return [] if records is None else list(records)


def _has_mer_mixed_pot(ctx: FidelityContext) -> bool:
    return bool(mer_mixed_pot(ctx.cfg))


def _describe_mer_mixed_pot(ctx: FidelityContext) -> List[str]:
    out = []
    for r in mer_mixed_pot(ctx.cfg):
        kind = r.get('kind')
        flagged = r.get('flagged_account_ids', [])
        non_flagged = r.get('non_flagged_account_ids', [])
        out.append(
            f"kind {kind!r}: MER-flagged account(s) {flagged} open at $0 "
            f"alongside non-MER account(s) {non_flagged} of the same kind -- "
            f"the flagged accounts' fee (mer_rate set to 0.0) is unmodeled "
            f"for the whole run; the engine's per-owner-pot model cannot "
            f"route future contributions to the flagged sub-account"
        )
    return out


register(Approximation(
    id='mer_mixed_pot_zero_fee_unmodeled',
    summary=("A growth-pot kind has both a MER-flagged account opening at $0 "
             "and a non-MER account of the same kind, so the loader set that "
             "kind's MER rate to 0.0 (the #136 mixed-pot fallback): the "
             "flagged accounts' fee is unmodeled for the whole run because "
             "the engine tracks per-owner pots, not per-account sub-balances, "
             "and charging the non-flagged money would tax it a fee it never "
             "declared"),
    biased_figure=("any account balance, terminal wealth, or ranking whose "
                   "flagged accounts' net growth matters -- the fees those "
                   "accounts WOULD pay once funded are absent"),
    direction=Direction.UNKNOWN,
    detail=("contract_accounts._map_account_overrides: when every "
            "MER-flagged account of a kind opens at $0 and a non-MER account "
            "of the same kind coexists, mer_rate is set to 0.0 (the smallest "
            "honest mechanism — the flagged accounts have B=0 so fee=0 by "
            "definition, and the non-flagged money is fee-free). This is "
            "honest but the limitation must be disclosed, not silent: the "
            "flagged accounts' future fee share is unknowable at load time. "
            "Recorded onto assumptions.mer_mixed_pot and surfaced on every "
            "report. If the household's intent is that all future "
            "contributions flow to the flagged account, declare the MER on a "
            "single-account pot or on the funded account so the fee is "
            "modeled."),
    issue='#136',
    applies=_has_mer_mixed_pot,
    findings=_describe_mer_mixed_pot,
))


# ── Issue #137: deployment-lag disclosures (findings #4 multi-option bleed,
# #5 linear-carry window). The lag is a single scalar from the first option
# that declares one, applied across the refinance sweep (a continuous cash_out)
# and priced as a linear (non-compounded) opportunity cost over the window.
# Both are approximations the output must disclose, not bury in a docstring.

def _deployment_lag_declared(ctx: FidelityContext) -> bool:
    """True when the contract declared a deployment lag on a refinance option
    (property.deployment_lag_months > 0). The no-lag path carries no cost and
    no approximation to disclose."""
    if not isinstance(ctx.cfg, dict):
        return False
    prop = ctx.cfg.get('property')
    if not isinstance(prop, dict):
        return False
    return bool(prop.get('deployment_lag_months', 0))


def _deployment_lag_multi_option_bleed(ctx: FidelityContext) -> bool:
    """Finding #4: the lag is a single scalar from the FIRST option that
    declares one, applied across the refinance sweep (a continuous cash_out,
    not a specific chosen option). The bleed bites when there are two or more
    CASH-OUT refinance options (a later option's different lag is not
    distinguishable through the single scalar and is dropped), OR when the
    booked cash_out differs from the declaring option's cash_out (the lag is
    priced on a lump the declaring option never stated it for). The no_refi
    baseline (cash_out 0) carries no lag cost and is not counted as a cash-out
    option."""
    if not _deployment_lag_declared(ctx):
        return False
    prop = ctx.cfg.get('property')
    scenarios = ctx.cfg.get('scenarios')
    refi = scenarios.get('refinance') if isinstance(scenarios, dict) else None
    if not isinstance(refi, list):
        refi = []
    cash_out_opts = [
        o for o in refi if isinstance(o, dict) and o.get('cash_out', 0) > 0]
    if len(cash_out_opts) >= 2:
        return True
    declared = prop.get('deployment_lag_declared_cash_out')
    if declared is None:
        # DP#32: cannot determine the declaring option's cash_out (e.g. an
        # in-memory config that set the lag directly on property without the
        # contract path) -- disclose rather than silently exonerate.
        return True
    booked = prop.get('cash_out', 0)
    return declared != booked


register(Approximation(
    id='deployment_lag_multi_option_bleed',
    summary=("The deployment-lag carry is a single scalar from the FIRST "
             "refinance option that declares one, applied across the "
             "refinance sweep -- a continuous cash_out, not a specific "
             "chosen option. When two or more cash-out options declare "
             "different lags, only the first's is carried; and when the "
             "sweep books a cash_out other than the declaring option's, the "
             "lag is priced on a lump that option never stated it for. The "
             "carry is therefore an approximation: the per-option lag the "
             "household declared is not distinguished across the sweep"),
    biased_figure=('deployment lag carry cost, and every objective that folds '
                   'the year-0 deployable principal (terminal wealth, net '
                   'benefit, after-tax estate)'),
    direction=Direction.UNKNOWN,
    detail=("contract_decisions.map_mortgage_decisions carries one "
            "deployment_lag_months scalar from the first option that "
            "declares one, the same first-option-wins shape "
            "refinance_amortization_years / refinance_advance_deductible_non_reg "
            "already use. The LTV-exploration path sweeps a continuous cash_out "
            "rather than a specific chosen option, so a single scalar is all one "
            "option's worth of lag can be -- a contract offering refinance "
            "options with genuinely different lags across cash-out levels is "
            "not distinguishable through this scalar. That is real, separate "
            "follow-up work, surfaced here rather than silently absorbed."),
    issue='#137',
    applies=_deployment_lag_multi_option_bleed,
))


register(Approximation(
    id='deployment_lag_carry_is_linear',
    summary=("The deployment-lag carry is priced as simple (non-compounded) "
             "interest over the lag window: lump * (investment_return - "
             "parking_rate) * (months / 12). The true cost compounds over the "
             "window, so this linear estimate understates the carry for any "
             "non-trivial window and spread"),
    biased_figure=('deployment lag carry cost, and every objective that folds '
                   'the year-0 deployable principal (terminal wealth, net '
                   'benefit, after-tax estate)'),
    direction=Direction.UNDERSTATES,
    detail=("deployment_lag.deployment_lag_cost multiplies the lump by the "
            "annual spread and the month fraction -- the interest the idle "
            "window earns/loses is modelled linearly, not compounded. Over a "
            "few months at a few percent the difference is small (and the "
            "window is bounded by the declared lag), but the reported carry is "
            "a slight underestimate of the compounded cost. Direction is "
            "UNDERSTATES for the positive-carry case (parking < investment "
            "return); for a negative carry (parking > investment return) the "
            "deployable principal is capped at the lump (finding #6), so the "
            "linear window does not inflate invested principal either way."),
    issue='#137',
    applies=_deployment_lag_declared,
))


def _couple_with_a_locked_in_account(ctx: FidelityContext) -> bool:
    lira = ctx.cfg.get('lira')
    return (isinstance(lira, dict) and 'balance' in lira and lira['balance'] > 0
            and len(_adult_rrsp_members(ctx.cfg)) == 2)


register(Approximation(
    id='lif_taxed_as_the_first_adults',
    summary=("Withdrawals from a LIF are taxed as the first adult's income, whoever "
             "owns the account"),
    biased_figure='retirement tax and OAS recovery, and every balance that follows from them',
    direction=Direction.UNKNOWN,
    detail=("The household holds one locked-in pot. The engine knows its owner when one "
            "adult owns it, but the tax rules don't use that yet. The forced minimum "
            "(rules_registered_plans._LIF_OWNER) and a planned withdrawal "
            "are taxed on the first adult's brackets. A sale that covers a shortfall "
            "is taxed on the owner's (#691), but without counting that year's forced "
            "minimum in the owner's income. When the other adult owns it, the "
            "error can go either way: it depends on each adult's tax bracket and Old Age "
            "Security recovery."),
    issue='#602',
    applies=_couple_with_a_locked_in_account,
))


def _quebec_age_or_living_alone(ctx: FidelityContext) -> bool:
    """A Quebec adult lives alone, or is 65 or older before the projection ends."""
    from simulation_config import SimulationConfig
    config = SimulationConfig.from_dict(ctx.cfg)
    adults = [m for m in config.family_members if m.get('role') in ('primary', 'spouse')]
    if config.province.lower() not in ('quebec', 'qc') or not adults:
        return False
    last_year = config.start_year + config.projection_years - 1
    return len(adults) == 1 or any(
        last_year - m['birth_year'] >= 65 for m in adults if m.get('birth_year') is not None)


register(Approximation(
    id='quebec_minimum_tax_without_age_credit',
    summary=("Quebec's minimum tax leaves out the credit for age, for living alone and "
             "for retirement income, so in a year when that tax applies it is too low"),
    biased_figure="the Quebec minimum tax of a year with a large capital gain",
    direction=Direction.UNDERSTATES,
    detail=("Form TP-776.42 takes the whole credit off the regular tax, and only half of "
            "it off the minimum. Leaving it out of both makes the extra tax too low by up "
            "to half of the credit. Retired people who realize a large gain are the ones "
            "who pay this tax. In a later year, the amount recovered can be too high for "
            "the same reason (rules_amt._quebec_credits). The program doesn't model "
            "Quebec credits transferred between spouses either, nor the ones for student "
            "loan interest, home buyers, career extension, recent graduates, clergy and, from "
            "2026, assistance received to pay tuition. The credit for buying shares of a "
            "labour-sponsored fund is missing too: it comes off the regular tax in full and "
            "off the minimum not at all, so the extra tax is too low by all of it."),
    issue='#329',
    applies=_quebec_age_or_living_alone,
))


register(Approximation(
    id='minimum_tax_on_a_shared_account',
    summary=("A couple's non-registered investments count as one adult's in the minimum "
             "tax, so a couple who own them together can be charged too much of it"),
    biased_figure='the federal and Quebec minimum taxes of a year with a large capital gain',
    direction=Direction.OVERSTATES,
    detail=("The program keeps one non-registered account for the couple. Its gains, and "
            "those of investments bought with borrowed money, go to the first adult, "
            "or to the second when only they are retired and the sale is a planned "
            "withdrawal (rules_amt._gains). Two owners would each have their own exemption, "
            "so a gain that owes this tax on one return can owe none on two. A sold "
            "property isn't affected: its gain follows the shares declared for it."),
    issue='#602',
    applies=lambda ctx: len(_adult_rrsp_members(ctx.cfg)) == 2,
))


def _year_ontario_limit_stops(ctx: FidelityContext) -> Optional[int]:
    """First projected year in which Ontario's indexed bracket limit reaches 150,000."""
    from simulation_config import SimulationConfig
    from tax_data import TaxDataProvider
    config = SimulationConfig.from_dict(ctx.cfg)
    if config.frozen_brackets:
        return None
    provider = TaxDataProvider()
    provider.indexation_rate = config.inflation
    return provider.first_year_a_limit_is_stopped(
        config.province, config.start_year,
        config.start_year + config.projection_years - 1)


def _describe_ontario_limit_stop(ctx: FidelityContext) -> List[str]:
    year = _year_ontario_limit_stops(ctx)
    return [] if year is None else [f"from {year} on, in this projection"]


register(Approximation(
    id='ontario_bracket_limit_stops',
    summary=("Ontario's second tax bracket limit rises with inflation until it reaches "
             "150,000, and is then assumed to stay there"),
    biased_figure='Ontario income tax in the later years, and every balance that follows from it',
    direction=Direction.UNKNOWN,
    detail=("Ontario indexes its first two bracket limits, but not the 150,000 and 220,000 "
            "ones: the CRA's payroll formulas (T4127) give the same two figures for 2025, "
            "2026 and 2027. No published rule says what happens when an indexed limit "
            "reaches 150,000. The projection stops it there, which leaves the 11.16% "
            "bracket empty (tax_data.TaxDataProvider._project_from_base)."),
    issue='#788',
    applies=lambda ctx: _year_ontario_limit_stops(ctx) is not None,
    findings=_describe_ontario_limit_stop,
))


def _private_loans(ctx: FidelityContext) -> List[Dict]:
    family = ctx.cfg.get('family')
    return family.get('private_loans', []) if isinstance(family, dict) else []


def _describe_private_loans(ctx: FidelityContext) -> List[str]:
    lines = []
    for loan in _private_loans(ctx):
        lender = loan['lender']['id'] if isinstance(loan['lender'], dict) else loan['lender']
        lines.append(f"{loan['id']}: {loan['principal']:,.0f} borrowed by "
                     f"{loan['borrower']} from {lender}")
    return lines


register(Approximation(
    id='private_loan_principal_left_out',
    summary=("The amount of a loan between individuals isn't counted as a debt of the "
             "borrower or as savings of the lender. Only its interest is counted"),
    biased_figure='net worth, and the cash needed in a year when a loan is repaid',
    direction=Direction.UNKNOWN,
    detail=("The interest is paid and received every year when the loan asks for it, and "
            "it's always calculated on the amount declared, even on a loan declared as "
            "`amortizing`. The document can't say when the loan is repaid. Repaying it "
            "therefore takes no cash from the borrower, gives none to the lender and never "
            "lowers the interest. Net worth is too high for a borrower and too low for a "
            "lender."),
    issue='#712',
    applies=lambda ctx: bool(_private_loans(ctx)),
    findings=_describe_private_loans,
))


def _quebec_couple_that_borrows_to_invest(ctx: FidelityContext) -> bool:
    return len(_adult_rrsp_members(ctx.cfg)) >= 2 and _borrows_to_invest_in_quebec(ctx)


def _borrows_to_invest_in_quebec(ctx: FidelityContext) -> bool:
    """A loan from an individual, or money borrowed or available on the home."""
    tax, family = ctx.cfg.get('tax'), ctx.cfg.get('family')
    if not isinstance(tax, dict) or not isinstance(family, dict):
        return False
    if str(tax.get('province')).strip().lower() not in ('qc', 'quebec', 'québec'):
        return False
    if any(loan['use'] == 'investment' for loan in _private_loans(ctx)):
        return True
    home = ctx.cfg.get('property')
    return isinstance(home, dict) and any(
        home.get(key) for key in ('margin_available', 'deductible_mortgage_balance'))


register(Approximation(
    id='quebec_expense_limit_uses_declared_shares',
    summary=("Quebec lets each adult deduct investment interest up to their own investment "
             "income. The couple's taxable account is shared for that as the document "
             "declares it at the start, or half each when it declares none"),
    biased_figure='Quebec tax saved by borrowing to invest',
    direction=Direction.UNKNOWN,
    detail=("The shares stay fixed. Money that one adult adds later doesn't change them. "
            "The interest that exceeds the limit waits for a later year. The yearly tax "
            "on the account's own income doesn't follow these shares: all of it is "
            "taxed at the primary's rate."),
    issue='#602',
    applies=_quebec_couple_that_borrows_to_invest,
))


register(Approximation(
    id='quebec_limit_leaves_out_sales',
    summary=("Quebec lets you deduct investment interest up to your investment income, and "
             "a sale's taxable gain is part of it. The program leaves that gain out"),
    biased_figure='Quebec tax in a year when you sell an investment or a property at a gain',
    direction=Direction.OVERSTATES,
    detail=("The interest keeps waiting. It lowers a later year's tax if you have enough "
            "investment income then, or the tax at death if there is a taxable gain. In a year "
            "when the minimum tax decides what you pay, it can end up saving more than it "
            "should."),
    issue='#834',
    applies=_borrows_to_invest_in_quebec,
))


register(Approximation(
    id='quebec_waiting_interest_starts_at_zero',
    summary=("Investment interest that Quebec didn't let you deduct before the projection "
             "starts can't be declared, so the program counts none"),
    biased_figure='Quebec tax in a year with much investment income, and at death',
    direction=Direction.OVERSTATES,
    detail=("Quebec's return and its minimum tax each keep such an amount for later years. "
            "If you have one, that year's tax is too high here."),
    issue='#834',
    applies=_borrows_to_invest_in_quebec,
))


def _describe_interest_of_a_child(ctx: FidelityContext) -> List[str]:
    from countries.canada.private_loan_interest import interest_is_payable
    couple = {member.get('id') for member in _adult_rrsp_members(ctx.cfg)}
    lines = []
    for loan in _private_loans(ctx):
        interest = loan['rate'] * loan['principal']
        if not interest_is_payable(loan) or interest <= 0:
            continue
        lender, borrower = loan['lender'], loan['borrower']
        year = f"{loan['id']}: {interest:,.0f} a year"
        lent_by_couple = isinstance(lender, str) and lender in couple
        if borrower in couple:
            if isinstance(lender, str) and not lent_by_couple:
                lines.append(f"{year} goes to {lender} and leaves the family's total")
        elif lent_by_couple:
            lines.append(f"{year} comes from {borrower} and adds to the family's total")
        else:
            lines.append(f"{year} is owed by {borrower}, and nothing pays it")
    return lines


register(Approximation(
    id='private_loan_interest_of_a_child',
    summary=("Interest that a child pays or receives never changes the child's own "
             "accounts. Interest paid to a child leaves the family's total, and interest "
             "received from a child adds to it"),
    biased_figure="the family's wealth, and the ranking by max_family_after_tax_networth",
    direction=Direction.UNKNOWN,
    detail=("Only the couple's cash changes. The family's wealth is too low when the couple "
            "pays interest to a child, and too high when a child pays interest to the "
            "couple or to someone outside the household. The same goes for any other "
            "adult in the household who isn't one of the couple."),
    issue='#712',
    applies=lambda ctx: bool(_describe_interest_of_a_child(ctx)),
    findings=_describe_interest_of_a_child,
))
