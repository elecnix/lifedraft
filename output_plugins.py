#!/usr/bin/env python3
"""
Output Plugins — Pluggable result formatters (txt, json, html, md).

DP#8: compose through data — each plugin is a dataclass implementing
a common interface. The optimizer produces result data; the user picks
the output format independently.

DP#25: Output plugins are pure formatters. They consume result dicts
and produce formatted output with no dependency on simulation or optimizer.

Usage:
    from output_plugins import TextReport, JsonReport, HtmlReport, MarkdownReport

    report = HtmlReport(results, base_cfg, title="My Scenarios")
    report.write("results.html")        # Write to file
    print(report.render())              # Write to stdout

    # Or use the factory:
    from output_plugins import OutputFormat, create_report
    fmt = OutputFormat.HTML
    report = create_report(fmt, results, base_cfg)
"""

import json
import re
from dataclasses import dataclass, field
from enum import Enum
from html import escape
from typing import Dict, List, Optional, Any, Tuple

import model_fidelity
from decumulation import ranking_key
from ranking import format_score, ranked_by, score_gap, wins_over
from report_fields import Fields


# Issue #483 (DP#32): the reporting layer reads every displayed value through
# ``report_fields.Fields``, which RAISES when a required field is absent. The
# reasons below are the declared optionals -- the cases where absence really
# is a value (a sparse per-year contributions map, a household that owns no
# property, a category with no candidate at all). Each states WHY, so the
# escape hatch (#483's own defect: ``.get(key, 0)``) cannot be taken by
# accident.
SPARSE_CONTRIBUTIONS_REASON = (
    'the per-year contributions map is sparse by design (DP#32): a year in '
    'which nothing went into this account carries no key for it, and that '
    'absence IS a real $0 contribution -- the account was not funded')
NO_RESP_CASHOUT_REASON = (
    'a result row that carries no resp_cash_out came from a sweep that cashed '
    'no RESP in, so its RESP cash-out is a real $0 -- the LTV/income sweeps tag '
    'the key only on the scenarios that do cash the RESP in')
NO_GRANT_REASON = (
    'the contract declares no contribution-room grant of this kind for this '
    'member, so the header counts 0 room for them -- the model-fidelity '
    'section names the undeclared input, and declaring it turns the figure '
    'into a checked one')
NO_PROPERTY_REASON = (
    'a household that declared no owned property is a renter: there is no '
    'house value, no mortgage and no HELOC margin to report, which is a real '
    'zero rather than an unread field')
ROLE_NOT_DECLARED_REASON = (
    'the household declared no member with this role (a single-adult household '
    'has no spouse), so every figure for that role is a real zero -- the report '
    'must still render the household it was given')
NOT_DECLARED_REASON = (
    'the household declared no value for this account or assumption, so the '
    'report shows the engine default of nothing rather than inventing one')


def html_text(value: Any) -> str:
    """``value`` as it was typed, for HTML text or a quoted attribute."""
    return escape(str(value))


def _script_json(value: Any) -> str:
    """JSON that the page embeds. HTML entities are not decoded there, so ``&``, ``<``
    and ``>`` are written as JSON escapes, and every label reads back as typed."""
    return (json.dumps(value, default=str)
            .replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e"))


#: What Markdown would read as formatting. At the start of a line: a heading, a list
#: item, a quote or a checkbox. At its end: the closing marks of a heading. Anywhere: a
#: backslash before punctuation, a tag, an entity, code, emphasis, the end of a
#: strikethrough (so ``~5%`` stays as it is) and the middle of a link.
_MD_SPECIAL = re.compile(
    r"^(?:#{1,6}(?=\s|$)|[*+-](?=[\s-]|$)|>|\[(?=[ xX]\]))"
    r"|(?<=^\d)[.)](?=\s|$)|(?<=^\d\d)[.)](?=\s|$)|(?<=\s)#+$"
    r"|(?P<lt><)|(?P<amp>&(?=#?\w+;))|\\(?=[!-/:-@\[-`{-~])|`"
    r"|\*(?=\S)|(?<=\S)\*|(?<![^\W_])_|_(?![^\W_])|(?<=[^\s(])~|(?<=\()~(?![^\W_])|\](?=[(\[:])")

#: A field name that our own caveats quote in backticks.
_MD_CODE = re.compile(r"(`[^`<>&\\\r\n]+`)")


def _md_escape(text: str) -> str:
    def written(match: "re.Match[str]") -> str:
        if match['lt']:
            return "&lt;"
        if match['amp']:
            return "&amp;"
        return "".join("\\" + character for character in match[0])
    return _MD_SPECIAL.sub(written, text)


def md_text(value: Any) -> str:
    """``value`` on one line, as it was typed, for Markdown."""
    return _md_escape(_one_line(value).strip())


def _md_caveat(line: str) -> str:
    """A model-fidelity line: like ``md_text``, but a quoted field name stays code."""
    pieces = _MD_CODE.split(_one_line(line).strip())
    last = len(pieces) - 1
    for i in range(0, last + 1, 2):
        # A full stop stands in for the code beside this piece, so that only the first
        # piece starts the line and only the last one ends it.
        before, after = "." * (i > 0), "." * (i < last)
        text = _md_escape(before + pieces[i] + after)
        pieces[i] = text[len(before):len(text) - len(after)]
    return "".join(pieces)


def _one_line(value: Any) -> str:
    return " ".join(str(value).splitlines())


def _runway_by_scenario(results: List[Dict], *,
                        report: str = 'report') -> List[Dict]:
    """One runway row per distinct income scenario, in first-seen order, each
    carrying its best (first in sorted order) result's ``runway`` verdict
    (issue #758). Self-contained -- does not import optimize (DP#25: avoid a
    circular import; optimize imports this module for the CLI reports).

    Returns [] when no result carries an engaged ``runway`` (the run never
    declared a living-cost budget, or carried no income scenarios at all).
    The caller prints the loud NOT-CHECKED notice rather than an empty table.
    """
    seen: Dict[str, Dict] = {}
    for i, r in enumerate(results):
        f = Fields(r, report=report, where=f'results[{i}]')
        # Absence of the verdict is the ENGAGED gate (#758), not a value: the
        # run never declared a living-cost budget. Presence-testing keeps the
        # loud NOT-CHECKED notice honest; reading it would fabricate a verdict.
        if not f.has('runway'):
            continue
        sid = f.opt_text('income_scenario_id', absent='_', reason=(
            'a single-scenario run declares no income-scenario id, so the '
            'one scenario it produced is the unnamed baseline')
        )
        if sid in seen:
            continue
        # The label falls back to the row's OWN strategy name only when the
        # run swept no income scenarios -- read lazily, so a row that carries
        # its label does not need a strategy field at all (issue #483).
        if f.has('income_scenario_label'):
            label = f.text('income_scenario_label')
        else:
            label = f.text('strategy')
        seen[sid] = {'label': label, 'runway': r['runway']}
    return list(seen.values())


def _measured_runways(results: List[Dict], *, report: str) -> List[Dict]:
    """The runway table's rows, or [] when no scenario could be measured: the
    caller then prints the NOT CHECKED notice (issue #625)."""
    rows = _runway_by_scenario(results, report=report)
    if any(row['runway'].get('engaged') for row in rows):
        return rows
    return []


def _unchecked_by_scenario(rows: List[Dict], verdict: str, key: str
                           ) -> List[Tuple[str, bool, str]]:
    """``(label, engaged, reason)`` of each scenario whose checks left something
    out (issue #625), from its first row: the rows of one scenario differ by plan."""
    found: List[Tuple[str, bool, str]] = []
    seen = set()
    for row in rows:
        label = row.get('income_scenario_label', row.get('label', 'this plan'))
        scenario = row.get('income_scenario_id', label)
        facts = row.get(verdict)
        if scenario in seen or facts is None:
            continue
        seen.add(scenario)
        if facts.get(key):
            found.append((label, bool(facts.get('engaged')), facts[key]))
    return found


def _unchecked_reasons(rows: List[Dict], verdict: str, key: str) -> str:
    """Why nothing was checked, for the notice that replaces a table. Scenarios
    that share a reason share one sentence; otherwise each one is named."""
    found = _unchecked_by_scenario(rows, verdict, key)
    if not found:
        return absent_runway()['unengaged_reason']
    if len({reason for _, _, reason in found}) == 1:
        return found[0][2]
    return " ".join(f"{label}: {reason}" for label, _, reason in found)


def _unchecked_notes(rows: List[Dict], verdict: str, key: str) -> List[str]:
    """One line per scenario whose checks left something out, to print under a
    table that shows at least one ruin."""
    return [f"{label}: "
            + ("the costs left out would make the money run out sooner" if engaged
               else "NOT CHECKED")
            + f" -- {reason}"
            for label, engaged, reason in _unchecked_by_scenario(rows, verdict, key)]


def _rigid_spend_caveat(rows: List[Dict], notes: List[str]) -> Optional[str]:
    """How the caveat on rigid spending starts, or None when every runway in the
    table leaves costs out: that is the opposite bias, and its note says so."""
    if any(row['runway'].get('engaged') and not row['runway'].get('unengaged_reason')
           for row in rows):
        return "Runway UNDERSTATES reality" + (
            " where no cost was left out" if notes else "")
    return None


def _html_code(text: str) -> str:
    """Text as it was typed, with the field names it quotes in backticks as code."""
    return re.sub(r"`([^`]*)`", r"<code>\1</code>", html_text(text))


# Issue #758: the runway rendering is ONE spelling (DP#9), in runway.py;
# import it rather than inventing a second. (output_plugins deliberately
# does not import optimize -- circular at module load -- so the shared home
# is the metric module itself, which both layers may import.) The same home
# holds ``absent_runway`` -- the explicit un-engaged runway verdict for a row
# that carries none -- while decumulation owns the shortfall accessors; all
# three feed the console reports at the foot of this module (#232 slice 3).
from decumulation import shortfall_of, summarize_drawdown_shortfall  # noqa: E402
from runway import absent_runway, format_runway as _format_runway_inline  # noqa: E402


# =============================================================================
# Plugin Interface
# =============================================================================

class OutputFormat(Enum):
    TEXT = "txt"
    JSON = "json"
    HTML = "html"
    MARKDOWN = "md"


@dataclass
class OutputReport:
    """Base class for output plugins.

    DP#8: compose through data. Each plugin receives the same input
    (results list, base config, optional params) and produces formatted output.
    """
    results: List[Dict] = field(default_factory=list)
    base_cfg: Dict = field(default_factory=dict)
    title: str = "Refinance Scenario Analysis"
    include_sensitivity: bool = False
    
    def render(self) -> str:
        raise NotImplementedError
    
    def write(self, path: str) -> None:
        with open(path, 'w') as f:
            f.write(self.render())


# =============================================================================
# Helper: extract common data from results
# =============================================================================

def _draw_fraction(result: Fields) -> float:
    """How much of the room left on the line the ranked plan draws in year 0."""
    return result.opt_num('draw_fraction', absent=0.0, reason=(
        'a command that never sweeps the draw leaves the line undrawn, a real 0%'))


def _sort_results(results: List[Dict], *, report: str = 'report') -> List[Dict]:
    """The plans best first, in the order of the screen: by ``ranking_key`` and the
    score of the household's own objective (#822)."""
    # Issue #707: a trajectory that exhausted its assets before the horizon
    # sorts below one that did not -- a bankrupt plan is not comparable on
    # terminal net worth and must not be crowned the winner. The score
    # itself is unchanged (the ledger fact is still reported).
    # Issue #483: the score is a DISPLAYED number, so a row that never carried
    # ``net_benefit`` now stops the report instead of ranking as $0 -- a
    # fabricated zero used to place such a row last and print it as a real
    # result. Issue #822: neither does net benefit stand in for a missing score.
    scored = []
    for i, row in enumerate(results):
        fields = Fields(row, report=report, where=f'results[{i}]')
        fields.num('net_benefit')
        scored.append((ranking_key(row, fields.num('objective_score')), i, row))
    # Stable, like the pre-#483 ``sorted(..., reverse=True)``: equal scores keep
    # their input order (``(score, -i)`` descending == ``i`` ascending).
    scored.sort(key=lambda t: (t[0], -t[1]), reverse=True)
    return [row for _, _, row in scored]


def _sort_as_family_optimize(results: List[Dict], *, report: str) -> List[Dict]:
    """``_sort_results``, with the higher net benefit first when scores are equal, as in the
    main ranking of ``family-optimize`` (#822).

    ``_sort_results`` doesn't do it itself, because ``compare-scenarios`` also uses it, and
    its screen keeps equal scores in the order of the plans it gets."""
    by_net_benefit = sorted(
        enumerate(results), reverse=True,
        key=lambda t: Fields(t[1], report=report, where=f'results[{t[0]}]').num('net_benefit'))
    return _sort_results([row for _, row in by_net_benefit], report=report)


# =============================================================================
# Year-by-year breakdown (issue #248)
#
# DP#8/DP#25: pure presentation. Each result dict already carries a
# `year_by_year` list (one dict per YearResult, produced upstream via
# dataclasses.asdict in optimize.evaluate_strategy_with_simulation). The
# reporting layer only reads and formats it — no financial recomputation.
# =============================================================================

# The display columns surface the three concerns from issue #248:
#   TAXES    — primary MTR, RRSP/SM tax savings, deductible SM interest
#   CASH FLOW — family income, annual savings, contributions, net cash flow
#   MORTGAGE  — payment / interest / principal / balance
# Each entry: (YearResult key, header, kind) where kind is 'money'/'pct'/'int'.
YEAR_COLUMNS = [
    ('year', 'Year', 'int'),
    ('mortgage_payment', 'Mtg Pmt', 'money'),
    ('mortgage_interest', 'Mtg Int', 'money'),
    ('mortgage_principal', 'Mtg Prin', 'money'),
    ('mortgage_balance', 'Mtg Bal', 'money'),
    ('heloc_balance', 'HELOC Bal', 'money'),
    ('sm_qc_deductible', 'Deduct Int', 'money'),
    ('rrsp_tax_savings', 'RRSP TaxSv', 'money'),
    ('readvance_tax_savings', 'SM TaxSv', 'money'),
    ('primary_marginal', 'Prim MTR', 'pct'),
    ('total_family_income', 'Income', 'money'),
    ('annual_savings', 'Savings', 'money'),
    ('foreign_withholding_tax', 'Foreign WHT', 'money'),
    ('total_assets', 'Assets', 'money'),
    ('total_debt', 'Debt', 'money'),
]


# -----------------------------------------------------------------------------
# Rich year-by-year column groups (issue #239 follow-up: full richness).
#
# The flat YEAR_COLUMNS above stay the compact terminal-view set. The groups
# below surface every YearResult field, organized by concern, so the HTML
# report can present the full per-year picture (balances, contributions,
# taxes & readvanceable mortgage strategy, mortgage & cash flow, CRI/LIRA).
#
# Each group is a list of (dotted-key, header, kind). A dotted-key like
# 'contributions.primary_rrsp' reads a nested field via _year_get().
# 'net_worth' is a synthetic computed column.
# -----------------------------------------------------------------------------
YEAR_GROUPS: Dict[str, List[tuple]] = {
    'Balances': [
        ('year', 'Year', 'int'),
        ('total_rrsp', 'Total RRSP', 'money'),
        ('primary_rrsp', 'RRSP (Primary)', 'money'),
        ('spousal_rrsp', 'Spousal RRSP', 'money'),
        ('spouse_rrsp', 'RRSP (Spouse)', 'money'),
        ('total_tfsa', 'Total TFSA', 'money'),
        ('primary_tfsa', 'TFSA (Primary)', 'money'),
        ('spouse_tfsa', 'TFSA (Spouse)', 'money'),
        ('resp_balance', 'RESP', 'money'),
        ('non_reg_balance', 'Non-Reg', 'money'),
        ('non_reg_acb', 'Non-Reg ACB', 'money'),
        ('non_reg_unrealized_gains', 'Unreal. Gains', 'money'),
        ('lira_balance', 'CRI/LIRA', 'money'),
        ('lif_balance', 'LIF', 'money'),
        ('total_assets', 'Total Assets', 'money'),
        ('total_debt', 'Total Debt', 'money'),
        ('net_worth', 'Net Worth', 'money'),
    ],
    'Contributions': [
        ('year', 'Year', 'int'),
        ('contributions.primary_rrsp', 'RRSP (Primary)', 'money'),
        ('contributions.spousal_rrsp', 'Spousal RRSP', 'money'),
        ('contributions.spouse_rrsp', 'RRSP (Spouse)', 'money'),
        ('contributions.primary_tfsa', 'TFSA (Primary)', 'money'),
        ('contributions.spouse_tfsa', 'TFSA (Spouse)', 'money'),
        ('contributions.fhsa', 'FHSA', 'money'),
        ('contributions.resp', 'RESP', 'money'),
        ('contributions.non_reg', 'Non-Reg / SM', 'money'),
        ('annual_savings', 'Annual Savings', 'money'),
    ],
    'Taxes & SM': [
        ('year', 'Year', 'int'),
        ('primary_marginal', 'Prim MTR', 'pct'),
        ('spouse_marginal', 'Spouse MTR', 'pct'),
        ('bracket_gap', 'Bracket Gap', 'pct'),
        ('rrsp_tax_savings', 'RRSP Tax Savings', 'money'),
        ('foreign_withholding_tax', 'Foreign WHT', 'money'),
        ('readvance_tax_savings', 'SM Tax Savings', 'money'),
        ('readvance_interest', 'SM Interest', 'money'),
        ('sm_qc_deductible', 'QC Deduct. Int', 'money'),
        ('sm_qc_carry_forward', 'QC Carry-Fwd', 'money'),
        ('sm_deductible_proportion', 'SM Deduct %', 'pct'),
        ('sm_readvanced', 'SM Readvanced', 'money'),
    ],
    'Mortgage & Cash Flow': [
        ('year', 'Year', 'int'),
        ('mortgage_rate', 'Mtg Rate', 'pct'),
        ('heloc_rate', 'HELOC Rate', 'pct'),
        ('mortgage_payment', 'Mtg Payment', 'money'),
        ('mortgage_interest', 'Mtg Interest', 'money'),
        ('mortgage_principal', 'Mtg Principal', 'money'),
        ('mortgage_balance', 'Mtg Balance', 'money'),
        ('heloc_balance', 'HELOC Balance', 'money'),
        ('primary_income', 'Prim Income', 'money'),
        ('spouse_income', 'Spouse Income', 'money'),
        ('total_family_income', 'Family Income', 'money'),
        ('lif_withdrawal', 'LIF Withdrawal', 'money'),
    ],
}


def _year_get(year: Fields, dotted_key: str) -> float:
    """Read a (possibly dotted) key from a serialized YearResult row.

    'contributions.primary_rrsp' reads year['contributions']['primary_rrsp'];
    'net_worth' is computed as total_assets - total_debt.

    Issue #483: every REQUIRED YearResult field (``dataclasses.asdict`` emits
    them all, so a real row always carries them) is read loudly -- a row
    missing 'total_assets' must stop the report, not draw a $0 column. The one
    genuinely sparse block is 'contributions', declared optional above.
    """
    if dotted_key == 'net_worth':
        return year.num('total_assets') - year.num('total_debt')
    if '.' in dotted_key:
        head, tail = dotted_key.split('.', 1)
        return year.mapping(head).opt_num(
            tail, absent=0.0, reason=SPARSE_CONTRIBUTIONS_REASON)
    return year.num(dotted_key)


def _fmt_year_value(value: float, kind: str) -> str:
    """Format a per-year value for HTML (escaped). kind is money/pct/int."""
    if kind == 'int':
        return f"{int(value)}"
    if kind == 'pct':
        return f"{value:.2%}"
    return f"${value:,.0f}"


def _net_worth(year: Fields) -> float:
    return _year_get(year, 'net_worth')


# Readvanceable mortgage strategy per-year fields (subset of the 'Taxes & SM'
# group). Used to decide whether a scenario uses the readvanceable strategy so
# the server-side fallback surfaces those values immediately, without requiring
# the JS tab to be clicked (issue #239).
_SM_KEYS = (
    'readvance_tax_savings', 'readvance_interest', 'sm_qc_deductible',
    'sm_qc_carry_forward', 'sm_deductible_proportion', 'sm_readvanced',
)


def _is_sm_active(year_by_year: List[Fields]) -> bool:
    """True if any readvanceable mortgage strategy field is non-zero across the series."""
    return any(
        _year_get(yr, key) for yr in year_by_year for key in _SM_KEYS
    )


def _is_wht_active(year_by_year: List[Fields]) -> bool:
    """True if foreign withholding tax was charged in any year (issue #81)."""
    return any(_year_get(yr, 'foreign_withholding_tax') for yr in year_by_year)


#: How many plans the ranked table shows: in all, or for each job choice when
#: the run compares several.
_TOP_PLANS = 15
_TOP_PLANS_PER_JOB_CHOICE = 5


def _top_plans(results: List[Dict]) -> Tuple[str, List[Tuple[int, Dict, Optional[str]]]]:
    """The ranked table's title and rows, as (overall rank, result, job choice).

    With several job choices (``decisions.income``), one cut over the whole
    ranking can leave a job choice out
    (https://github.com/elecnix/lifedraft/issues/679). The table then takes the
    best plans of each, in the overall order and with their overall rank, so a
    gap in the ranks shows that plans were left out. The job choice is None
    when there is only one.
    """
    ranked = list(enumerate(results, start=1))
    if len({r['income_scenario_id'] for r in results if 'income_scenario_id' in r}) < 2:
        shown = ranked[:_TOP_PLANS]
        return f"Top {len(shown)} Scenarios", [(rank, r, None) for rank, r in shown]
    taken: Dict[str, int] = {}
    rows = []
    for rank, r in ranked:
        job_choice = r['income_scenario_id']
        taken[job_choice] = taken.get(job_choice, 0) + 1
        if taken[job_choice] <= _TOP_PLANS_PER_JOB_CHOICE:
            rows.append((rank, r, r['income_scenario_label']))
    return f"{_TOP_PLANS_PER_JOB_CHOICE} Best Plans for Each Job Choice", rows


def _scenario_label(row: Fields) -> str:
    """The scenario's display name.

    Issue #483: a swept row carries a ``label`` tagged from its candidate; a
    headline run (`optimize.main` over ``evaluate_strategy_with_simulation``)
    carries only the strategy that produced it. Pre-fix the second case printed
    ``'?'`` -- a placeholder standing in for a name nobody supplied. The row's
    OWN strategy name is the honest label for that scenario (DP#9: the label
    comes from the row it names), and a row carrying neither field still fails
    loudly.
    """
    if row.has('label'):
        return row.text('label')
    return row.text('strategy')


def _top_result(results: List[Dict], *, report: str = 'report') -> Optional[Fields]:
    """The #1-ranked scenario, as a loud view onto its own row."""
    if not results:
        return None
    top = _sort_results(results, report=report)[0]
    return Fields(top, report=report, where='#1 scenario')


def _top_year_by_year(results: List[Dict], *,
                      report: str = 'report') -> List[Fields]:
    """The year_by_year series for the top-ranked scenario, or [] when the
    run produced no scenarios at all."""
    top = _top_result(results, report=report)
    if top is None:
        return []
    # Issue #483: an absent series is a missing BLOCK -- a score-only run has
    # no per-year data at all (#1058) -- so the section is omitted (loudly, by
    # being absent) rather than drawn from a fabricated empty series. A series
    # that IS present is read field by field, loudly.
    return top.rows('year_by_year') if top.has('year_by_year') else []


def _situation_summary(cfg: Dict, *, report: str = 'report') -> Dict:
    """Extract key situation data from config for report headers.

    Issue #483: a figure the household DECLARED is read loudly. A member with
    no declared ``rrsp``/``tfsa`` grant is not a member with $0 of room -- the
    adapter deliberately maps an absent grant to no key (contract_people.py),
    so a report that showed $0 room would state a fact nobody supplied. The
    two genuinely optional blocks (an owned property, a declared investment
    return) say so out loud instead.
    """
    from member_config import find_member_by_role  # #699 seam (DP#25: data layer)
    base = Fields(cfg, report=report, where='base_cfg')
    member_rows = base.mapping('family').rows('members')

    def _member(role: str) -> Optional[Fields]:
        found = find_member_by_role([m.raw() for m in member_rows], role)
        if found is None:
            return None
        return Fields(found, report=report, where=f'family.members[{role}]')

    primary = _member('primary')
    spouse = _member('spouse')

    def _declared(key: str, role: str, member: Optional[Fields]) -> float:
        """A figure for a member the household declared is read loudly; a role
        the household never declared at all is a real zero."""
        if member is None:
            return Fields({}, report=report,
                          where=f'family.members[{role}] [not declared]'
                          ).opt_num(key, absent=0.0, reason=ROLE_NOT_DECLARED_REASON)
        if key.endswith('_room_accumulated'):
            # Issue #483: an undeclared GRANT is not a declared $0 of room --
            # the contract maps an absent grant to no key on purpose
            # (contract_people.py), and a declared 0 arrives as a real 0. The
            # header counts the undeclared kind as 0 and says so here; the
            # model-fidelity section is what tells the household to declare it.
            return member.opt_num(key, absent=0.0, reason=NO_GRANT_REASON)
        return member.num(key)

    prop = base.opt_mapping('property', reason=NO_PROPERTY_REASON)
    house_value = prop.opt_num('house_value', absent=0.0, reason=NO_PROPERTY_REASON)
    mortgage = prop.opt_num('mortgage_balance', absent=0.0, reason=NO_PROPERTY_REASON)
    margin = prop.opt_num('margin_available', absent=0.0, reason=NO_PROPERTY_REASON)
    max_cashout = max(0, house_value * 0.80 - mortgage)

    primary_rrsp = _declared('rrsp_room_accumulated', 'primary', primary)
    spouse_rrsp = _declared('rrsp_room_accumulated', 'spouse', spouse)
    primary_tfsa = _declared('tfsa_room_accumulated', 'primary', primary)
    spouse_tfsa = _declared('tfsa_room_accumulated', 'spouse', spouse)
    total_registered = primary_rrsp + spouse_rrsp + primary_tfsa + spouse_tfsa
    min_cashout = max(0, total_registered - margin)

    accounts = base.opt_mapping('accounts', reason=NOT_DECLARED_REASON)
    assumptions = base.opt_mapping('assumptions', reason=NOT_DECLARED_REASON)

    return {
        'primary_income': _declared('gross_income', 'primary', primary),
        'spouse_income': _declared('gross_income', 'spouse', spouse),
        'house_value': house_value,
        'mortgage_balance': mortgage,
        'margin_available': margin,
        'ltv_current': mortgage / house_value if house_value else 0,
        'cash_out_80': max_cashout,
        'total_registered_room': total_registered,
        'rrsp_room': primary_rrsp + spouse_rrsp,
        'tfsa_room': primary_tfsa + spouse_tfsa,
        'resp_balance': accounts.opt_num('resp_current_balance', absent=0.0,
                                         reason=NOT_DECLARED_REASON),
        'min_cashout': min_cashout,
        'min_ltv': (mortgage + min_cashout) / house_value if house_value else 0,
        # Issue #483: the engine's own default return when the household
        # declared none. Stated here, in words, rather than inferred.
        'investment_return': assumptions.opt_num(
            'investment_return', absent=0.07, reason=(
                'the household declared no investment return, so the header '
                'shows the engine default the projection itself ran on')),
    }


# =============================================================================
# Per-member savings plan (epic #841 bite 5)
#
# Bites 1 & 2 promoted every family member -- not just the two adults -- to a
# savings SUBJECT: a child's own income funds the child's own registered
# accounts, threaded separately from the household pot. This section REPORTS
# that per-member picture. It is pure presentation (DP#8/DP#25): it reads only
# the mapped contract (`base_cfg`) and recomputes NO simulation math -- so it
# cannot move the golden invariant (an output-layer change that shifts a
# computed number touched the fold and must be backed out).
#
# A member with no registered accounts and no room is a REAL empty (DP#32) --
# the golden household's children are RESP-only and own nothing here, so their
# entry says "no accounts" rather than inventing one or crashing.
# =============================================================================

# The three registered kinds a member can OWN in this engine. RESP is a
# household/subscriber account (not a per-member savings subject), so it is
# surfaced elsewhere (the RESP cash-out section), not here.
_MEMBER_ACCOUNT_KINDS = [
    ('rrsp', 'RRSP'),
    ('tfsa', 'TFSA'),
    ('fhsa', 'FHSA'),
]


def _member_display_label(member: Fields, role: str) -> str:
    """Role-first display name for a member. Adults are shown by ROLE
    (Primary/Spouse) -- the internal member dict carries no name for them --
    and a child by its declared contract label, falling back to the role when
    unnamed. (The label is the household's OWN runtime data; DP#15 governs what
    ships in THIS repo, not what a user's contract prints at runtime.)"""
    if role == 'primary':
        return 'Primary'
    if role == 'spouse':
        return 'Spouse'
    # A member the contract named keeps that name; an unnamed child falls back
    # to its role. Both branches are declared, not inferred from falsiness.
    name = member.opt_text('name', absent='', reason=(
        'a member the household did not name is shown by its role: only a '
        'child may be unnamed, and its role label is the honest display'))
    if name:
        return name
    return role.capitalize() if role else 'Member'


def _per_member_savings_plan(cfg: Dict, *, report: str = 'report') -> List[Dict]:
    """Per-member savings picture (epic #841 bite 5): for EACH family member,
    the registered accounts they own with opening balance + contribution room,
    and -- for a child whose OWN income funds the child's OWN accounts (a
    savings subject, #812) -- the per-year contribution that income funds plus,
    for a child holding FHSA room, the FHSA-first-home plan.

    Pure presentation (DP#8/DP#25): reads only the mapped contract; recomputes
    no simulation math. A member with no accounts and no room is a real empty
    (DP#32) -- reported as such, never invented into accounts.

    Issue #483: an absent ``{kind}_room_accumulated``/``{kind}_balance`` is the
    adapter's spelling of "no grant declared for this kind" (the contract maps
    an absent grant to no key, and a DECLARED 0 to a real 0), so it is read as
    an explicit optional whose consequence is stated here: the kind is omitted
    from the row rather than shown as $0 owned.
    """
    base = Fields(cfg, report=report, where='base_cfg')
    family = base.mapping('family')
    # Adults (members) then children -- both carry the same per-member fields
    # (role, gross_income, {kind}_room_accumulated, {kind}_balance) out of
    # input_contract.py, so one loop reports them uniformly.
    people = (family.rows('members')
              + (family.rows('children') if family.has('children') else []))
    # DP#18/#5: the savings rate is the contract's, zero default (not a
    # household opinion invented by the reporter) -- the SAME source
    # scenario_discovery/child_savings_for_year read.
    savings_rate = base.opt_mapping('savings', reason=(
        'a household that declared no savings rate funds a child\'s accounts at '
        'the contract default of 0%/yr, which is the same source the fold '
        'reads (scenario_discovery.child_savings_for_year)')
    ).opt_num('rate', absent=0.0, reason=(
        'the contract declares a savings block without a rate, so the child '
        'contribution the fold computes is 0%/yr of income'))

    plans: List[Dict] = []
    for m in people:
        # Issue #483: a member whose dict carries no role is not admitted as a
        # child savings subject (the adapter always maps a role for a real
        # contract, so this is absence, not a value) -- and the report says so
        # here rather than inferring one from position.
        role = m.opt_text('role', absent='', reason=(
            'a hand-built/fixture member dict that carries no role is not a '
            'child savings subject; a mapped contract always maps one'))
        accounts = []
        for key, label in _MEMBER_ACCOUNT_KINDS:
            balance = m.opt_num(f'{key}_balance', absent=0.0, reason=(
                f'the contract declares no {key} account for this member, so '
                'there is no balance to show; a declared 0 arrives as a real 0'))
            room = m.opt_num(f'{key}_room_accumulated', absent=0.0, reason=(
                f'the contract declares no {key} contribution-room grant for '
                'this member -- the kind is omitted from the row rather than '
                'reported as $0 of room (contract_people.py keeps a declared 0)'))
            # Only surface an account the member actually owns or has room in;
            # a zero/zero kind is not invented into a row (DP#32).
            if balance or room:
                accounts.append({'kind': label, 'balance': balance, 'room': room})

        is_child = role == 'child'
        # DP#32: null income displays as 0.0, but 0.0 is a real value.
        income = m.opt_num('gross_income', absent=0.0, reason=(
            'a member with no declared income -- a child, or an adult out of '
            'the workforce -- genuinely receives nothing this year'))
        # A child is the savings subject whose OWN income funds the child's OWN
        # accounts (#812). The first-year contribution that income funds is
        # income * savings_rate -- the SAME year-0 spelling child_savings_for_year
        # uses in the fold (income * (1+g)**0 * rate), stated here as the plan,
        # not re-simulated. Adults' contributions are optimized inside the
        # household plan (the year-by-year breakdown), so no per-member figure
        # is fabricated for them here.
        annual_contribution = income * savings_rate if is_child else None
        fhsa_room = m.opt_num('fhsa_room_accumulated', absent=0.0, reason=(
            'a member with no declared FHSA grant has no FHSA room, so no '
            'first-home plan is surfaced for them'))

        plans.append({
            'label': _member_display_label(m, role),
            'role': role,
            'is_child': is_child,
            'income': income,
            'accounts': accounts,
            'annual_contribution': annual_contribution,
            # A child holding FHSA room has, by construction, a first-home
            # savings goal (the FHSA is a first-home down-payment vehicle) --
            # surface the plan to fund that room first (#701/DP#69: for a
            # first-home buyer the FHSA beats TFSA and RRSP: deductible in,
            # tax-free out).
            'fhsa_first_home': is_child and fhsa_room > 0,
            'fhsa_room': fhsa_room,
        })
    return plans


def _equity_grant_line(grant: Dict) -> str:
    """One human-readable line for a declared equity grant (issue #768).

    The grant is RECORD-ONLY -- the engine values it at $0 for every
    solvency / runway / decumulation metric -- so the line states that
    explicitly rather than inventing a value (DP#32: a record with no value
    is a labelled $0, not a silent drop). Pure (DP#3): a function of the
    grant's own static facts.
    """
    strike = grant.get('strike')
    strike_txt = 'strike TBD' if strike is None else f'strike ${strike:,.2f}'
    vesting = grant['vesting']  # schema-required (DP#32: index, don't `or {}`-fallback)
    vest_date = vesting['fully_vested_date']  # required within vesting
    return (f"Equity grant {grant.get('id', '?')}: recorded, valued $0 for "
            f"solvency, vests {vest_date}, {strike_txt}")


def _equity_grants_text_lines(cfg: Dict) -> List[str]:
    """The TXT/HTML equity-grants section: one labelled-$0 line per grant,
    or nothing when the household declared none (DP#16: the block auto-
    includes on trigger data; absent = no grants = no section, not a
    misleading empty header)."""
    return [_equity_grant_line(g) for g in cfg.get('equity_grants', [])]


def _equity_grants_summary(cfg: Dict) -> List[Dict]:
    """The JSON equity-grants section: each grant's static facts plus the
    labelled $0 valuation, so a machine consumer sees the grant was recorded
    and deliberately excluded -- not silently dropped (issue #768 / DP#32)."""
    out = []
    for g in cfg.get('equity_grants', []):
        out.append({
            **dict(g),
            'solvency_value': 0.0,
            'solvency_value_note': (
                'recorded, valued $0 for solvency/runway: a private, '
                'unvested, or strike-undetermined grant is not a liquid asset '
                '(issue #768, DP#32)'),
        })
    return out


def _cash_out_label(cash_out: float) -> str:
    """The display label for a refinance cash-out level (issue #789).

    A PURE function of the cash-out DOLLARS -- the single source of truth --
    so the ``cash_out`` label on a category_bests entry can never diverge
    from the net_benefit it reports (DP#9). The bands mirror the
    LTV-exploration grouping: $0 = no refinance, up to the registered-room
    fill, beyond that the maximum (80% LTV) refinance.
    """
    if cash_out <= 0:
        return "No Refinance"
    if cash_out <= 400_000:
        return "Fill Registered Room"
    return "Maximum Refinance (80%)"


def loan_title(cash_out: float, ltv: float) -> str:
    """What a refinance borrows, for the comparisons that list each loan (#848)."""
    if cash_out == 0:
        return "No refinance"
    return f"Refinance of ${cash_out:,.0f} ({ltv:.0%} loan-to-value)"


NO_CANDIDATE_REASON = (
    'no result in this sweep sits at that refinance band, so there is nothing '
    'to rank there -- the cell is empty because no candidate exists, not '
    'because one scored $0')

RESP_COMPOSITION_DERIVED_REASON = (
    'the contract declares no RESP composition (contributions / CESG / QESI / '
    'earnings), so the split is DERIVED from the balance at the documented '
    '50/10/5/35 assumption -- an estimate stated as one, not a missing field '
    'read as $0')


def _category_bests(results: List[Dict], *,
                    report: str = 'report') -> List[Dict]:
    """The first plan of the ranking in each decision category (#822), with the
    categories in the order of those plans (issue #789: single source of truth).

    Every label on a category_bests entry -- ``cash_out``,
    ``use_readvanceable``, ``deduct_later`` -- is derived from the SAME result
    row whose ``net_benefit``/``year_by_year`` the entry reports (the row's
    own ``cash_out`` dollars, ``readvanceable_mortgage``, ``deduct_later``),
    never a separately-computed grouping key or a default that can diverge from
    the data (DP#9).

    Pre-#789 this read ``r.get('cash_out', 0)`` and
    ``r.get('use_readvanceable', False)``, but result rows carry neither key
    (they carry ``readvanceable_mortgage`` and, post-#789, ``cash_out``
    dollars tagged at the overlay), so every row defaulted to cash_out=0 /
    sm=False and the winner -- always the max-refinance row, because headline
    results run at ltv_max -- was labelled "No Refinance", the inverse of the
    finding.

    Issue #483: the grouping keys and the reported figures are read loudly, so
    a row the sweep could not have produced (no ``cash_out``, no
    ``net_benefit``) stops the report instead of being bucketed as a $0
    "No Refinance" result.
    """
    groups: Dict[Tuple[str, bool, bool], Tuple[Dict, Fields]] = {}
    for i, r in enumerate(_sort_results(results, report=report)):
        row = Fields(r, report=report, where=f'results[{i}]')
        # Skip RESP-cashout variants (they belong to the RESP comparison,
        # not the refinance category bests).
        if row.opt_num('resp_cash_out', absent=0.0,
                       reason=NO_RESP_CASHOUT_REASON) == 0:
            # The row's OWN values -- the scenario object whose net_benefit
            # the entry will report (DP#9). cash_out is dollars (tagged at
            # the overlay, #789); readvanceable_mortgage is the canonical SM
            # flag the engine stamps on every result row.
            key = (_cash_out_label(row.num('cash_out')),
                   row.flag('readvanceable_mortgage'),
                   row.flag('deduct_later'))
            groups.setdefault(key, (r, row))

    categories: List[Dict] = []
    for (co_label, sm, dl), (best, b) in groups.items():
        sm_label = "Yes (Readvanceable)" if sm else "No"
        dl_label = "Yes (Stagger Years)" if dl else "No"
        # **best FIRST: the row's own data (net_benefit, year_by_year, ...)
        # is the source of truth; the derived label fields override afterward
        # so the label can never diverge from the data it decorates.
        categories.append({
            **best,
            'label': f"{co_label} {sm_label} {dl_label}",
            # The label, derived (DP#9) from the SAME row's cash_out dollars:
            'cash_out': co_label,
            'cash_out_amount': b.num('cash_out'),
            'ltv': b.num('ltv'),
            'use_readvanceable': sm,
            'deduct_later': dl,
            'net_benefit': b.num('net_benefit'),
            'liquid_nw': b.num('future_value') - b.num('total_debt'),
        })

    return categories


def _optimal_refi_level(results: List[Dict], *,
                        report: str = 'report') -> List[Dict]:
    """Compare refi levels per strategy combination.

    Issue #789: the SM filter reads the row's canonical
    ``readvanceable_mortgage`` flag (not ``use_readvanceable``, which result
    rows never carried -- pre-#789 that read returned None for every row and
    ``None == sm`` was always False, so ``filtered`` was empty and this whole
    section silently produced no rows, a parallel inversion to the
    ``category_bests`` one).

    Issue #483: every row is read through ``Fields``; a band with no candidate
    is an explicit "no candidate" (NO_CANDIDATE_REASON), not a $0 score.
    """
    rows: List[Dict] = []
    for dl, dl_label in [(True, "Yes (Stagger Years)"), (False, "No")]:
        for sm, sm_label in [(True, "Yes (Readvanceable)"), (False, "No")]:
            filtered: List[Tuple[Dict, Fields]] = []
            for i, r in enumerate(results):
                row = Fields(r, report=report, where=f'results[{i}]')
                if (row.flag('deduct_later') == dl
                        and row.flag('readvanceable_mortgage') == sm
                        and row.opt_num('resp_cash_out', absent=0.0,
                                        reason=NO_RESP_CASHOUT_REASON) == 0):
                    filtered.append((r, row))

            def _best_at(pred) -> Optional[Tuple[Dict, Fields]]:
                candidates = [(r, row) for r, row in filtered
                              if pred(row.num('cash_out'))]
                if not candidates:
                    return None
                return max(candidates, key=lambda t: t[1].num('net_benefit'))

            no_refi = _best_at(lambda cash: cash == 0)
            min_refi = _best_at(lambda cash: 0 < cash < 400000)
            max_refi = _best_at(lambda cash: cash > 400000)

            scores: Dict[str, float] = {}
            if no_refi:
                scores['No Refinance'] = no_refi[1].num('net_benefit')
            if min_refi:
                scores['Fill Registered Room'] = min_refi[1].num('net_benefit')
            if max_refi:
                scores['Maximum Refinance (80%)'] = max_refi[1].num('net_benefit')

            if scores:
                best_level = max(scores, key=scores.get)
                bands = Fields(scores, report=report,
                               where=f'{sm_label} / {dl_label} refinance bands')
                rows.append({
                    'sm_label': sm_label,
                    'dl_label': dl_label,
                    'no_refi': bands.opt_num('No Refinance', absent=0.0,
                                             reason=NO_CANDIDATE_REASON),
                    'min_refi': bands.opt_num('Fill Registered Room', absent=0.0,
                                              reason=NO_CANDIDATE_REASON),
                    'max_refi': bands.opt_num('Maximum Refinance (80%)', absent=0.0,
                                              reason=NO_CANDIDATE_REASON),
                    'best_level': best_level,
                })
    return rows


def _objective_name(results: List[Dict], *,
                    report: str = 'report') -> Optional[str]:
    """The objective the ranked results were scored on (issue #585).

    Several approximations bite only for some objectives -- a pre-tax
    terminal-wealth caveat must not fire for a run ranked on an after-tax
    estate objective. Returns None when the results don't say, which
    model_fidelity treats as "unknown, so report the caveat" (DP#32): absence
    here is a stated sentinel, not a fallback number.

    Issue #483: a row that carries ``objective_name: None`` is the same
    absence; a row whose objective name is a non-string is a defect and
    raises (``text``).
    """
    if not results:
        return None
    top = _sort_results(results, report=report)[0]
    row = Fields(top, report=report, where='#1 scenario')
    return row.text('objective_name') if row.has('objective_name') else None


def _ranking_basis(results: List[Dict], *, report: str) -> Optional[str]:
    """The line beside the ranked table that names its objective. None under net
    benefit, or when the rows don't name one."""
    name = _objective_name(results, report=report)
    return None if name is None else ranked_by(name)


def _model_fidelity_text_lines(cfg: Dict, objective_name: Optional[str] = None) -> List[str]:
    """Shared TXT/HTML-plaintext rendering of the model-fidelity section
    (issue #585 / DP#32): units disclosure + any active approximations."""
    lines = ["MODEL FIDELITY"]
    lines.extend(model_fidelity.render_text(cfg, objective_name))
    return lines


def _amount_and_score(net_benefit: float, score: float, basis: Optional[str],
                      width: int = 0) -> str:
    """A plan's net benefit, and its score when ``basis`` says that it ordered the plans."""
    amount = f"${net_benefit:>{width},.0f}"
    return amount if basis is None else f"{amount} (score {format_score(score)})"


def _resp_difference(row: Dict, choice: str, basis: Optional[str], width: int = 0) -> str:
    """How an RESP choice compares with keeping it, unless one of the plans fails."""
    gap = row[f'{choice}_diff']
    if gap is None:
        if row[f'{choice}_wins'] is None:
            return "not compared, both run short or leave bills unpaid"
        return "not compared, a plan runs short or leaves bills unpaid"
    return f"${gap:>+{width},.0f}" if basis is None else f"{gap:+,.2f}"


def _resp_verdict(row: Dict, choice: str) -> str:
    """What an RESP choice's row concludes. Nothing wins when both plans fail."""
    wins, keep = {'eap': ("✅ EAP wins", "❌ Keep RESP"),
                  'collapse': ("Collapse wins", "Keep RESP")}[choice]
    return {True: wins, False: keep, None: "No winner"}[row[f'{choice}_wins']]


def _resp_tag(row: Dict, choice: str) -> str:
    """The verdict as an HTML tag: green when the choice wins, neutral when nothing does."""
    color = {True: 'yes', False: 'no', None: 'neutral'}[row[f'{choice}_wins']]
    return f'<span class="tag tag-{color}">{_resp_verdict(row, choice)}</span>'


def _resp_choice(plan: Fields) -> str:
    """What a plan does with the RESP. One that cashes it in must say how (#848)."""
    if plan.has('resp_action') or plan.opt_num(
            'resp_cash_out', absent=0.0, reason=NO_RESP_CASHOUT_REASON) != 0:
        return plan.text('resp_action')
    return 'keep'


def _resp_balance(cfg: Dict, *, report: str) -> float:
    """What the household's RESP holds, 0 without one."""
    accounts = Fields(cfg, report=report, where='base_cfg').opt_mapping(
        'accounts', reason=NOT_DECLARED_REASON)
    return accounts.opt_num('resp_current_balance', absent=0.0, reason=NOT_DECLARED_REASON)


def has_resp_comparison(results: List[Dict], cfg: Dict, *, report: str) -> bool:
    """Whether the screen and the reports compare the RESP choices: there is money in
    the RESP, and at least one plan cashes it in (#848)."""
    if _resp_balance(cfg, report=report) <= 0:
        return False
    choices = {_resp_choice(Fields(r, report=report, where=f'results[{i}]'))
               for i, r in enumerate(results)}
    return bool({'eap', 'collapse'} & choices)


def _resp_cashout_comparison(results: List[Dict], cfg: Dict, *,
                             report: str = 'report') -> List[Dict]:
    """Compare RESP keep vs EAP vs collapse for each loan that was run, each by its
    first plan in the ranking. Empty when every plan keeps the RESP (#848).

    Issue #822: a choice wins when its plan ranks above the one that keeps the RESP.
    ``*_diff`` is how much more it scores, and None when either plan runs short or
    leaves bills unpaid. ``*_wins`` is None when both do.

    Issue #483: the balance and every scenario figure are read loudly; the
    composition split, which the contract may not declare, is an explicit
    derived estimate (RESP_COMPOSITION_DERIVED_REASON) rather than a silent
    default.
    """
    rows: List[Dict] = []
    if not has_resp_comparison(results, cfg, report=report):
        return rows

    # Tax info for reporting
    resp_balance = _resp_balance(cfg, report=report)
    accounts = Fields(cfg, report=report, where='base_cfg').opt_mapping(
        'accounts', reason=NOT_DECLARED_REASON)
    composition = accounts.opt_mapping('resp_composition', reason=(
        RESP_COMPOSITION_DERIVED_REASON))
    contributions = composition.opt_num(
        'total_contributions', absent=resp_balance * 0.50,
        reason=RESP_COMPOSITION_DERIVED_REASON)
    cesg = composition.opt_num('total_cesg_received',
                               absent=resp_balance * 0.10,
                               reason=RESP_COMPOSITION_DERIVED_REASON)
    qesi = composition.opt_num('total_qesi_received',
                               absent=resp_balance * 0.05,
                               reason=RESP_COMPOSITION_DERIVED_REASON)
    earnings = composition.opt_num('investment_earnings',
                                   absent=resp_balance * 0.35,
                                   reason=RESP_COMPOSITION_DERIVED_REASON)

    grant_clawback = cesg + qesi

    # One loud view per row, built once and reused for every loan.
    ranked = _sort_results(results, report=report)
    viewed = [Fields(r, report=report, where=f'results[{i}]')
              for i, r in enumerate(ranked)]
    choices = [_resp_choice(f) for f in viewed]
    for cash_out, ltv in sorted({f.num('cash_out'): f.num('ltv') for f in viewed}.items()):
        first: Dict[str, Tuple[Dict, Fields]] = {}
        for r, f, choice in zip(ranked, viewed, choices):
            if f.num('cash_out') == cash_out:
                first.setdefault(choice, (r, f))

        if 'keep' in first:
            best_keep, kept = first['keep']
            row = {
                'refi_level': loan_title(cash_out, ltv),
                'resp_balance': resp_balance,
                'keep_net_benefit': kept.num('net_benefit'),
                'keep_score': kept.num('objective_score'),
                'contributions': contributions,
                'grant_clawback': grant_clawback,
                'earnings': earnings,
            }
            for choice in ('eap', 'collapse'):
                if choice in first:
                    best, fields = first[choice]
                    row[f'{choice}_net_benefit'] = fields.num('net_benefit')
                    row[f'{choice}_score'] = fields.num('objective_score')
                    row[f'{choice}_diff'] = score_gap(best, best_keep)
                    row[f'{choice}_wins'] = wins_over(best, best_keep)
            if 'eap' in first:
                row['eap_tax'] = earnings * 0.15  # student MTR
            rows.append(row)

    return rows


# =============================================================================
# Text Report
# =============================================================================

class TextReport(OutputReport):
    """Plain-text formatted report for terminal output."""

    #: The name this renderer stamps into a missing-field error, so a reader
    #: knows WHICH report refused to print a $0 (issue #483).
    REPORT_NAME = 'text report'

    def render(self) -> str:
        report = self.REPORT_NAME
        lines = []
        results = _sort_results(self.results, report=report)
        info = _situation_summary(self.base_cfg, report=report)

        lines.append(f"\n{'=' * 120}")
        lines.append(f"  📊 {self.title}")
        lines.append(f"{'=' * 120}")

        # Situation
        lines.append(f"\n  📋 Situation: Primary ${info['primary_income']:,.0f}, Spouse ${info['spouse_income']:,.0f}")
        lines.append(f"     House ${info['house_value']:,.0f} | Mortgage ${info['mortgage_balance']:,.0f} | Margin ${info['margin_available']:,.0f}")
        lines.append(f"     Registered room: ${info['total_registered_room']:,.0f} | Min LTV: {info['min_ltv']:.1%}")

        # Model fidelity (issue #585 / DP#32): units + any active approximations.
        lines.append(f"\n  🔍 " + "\n     ".join(
            _model_fidelity_text_lines(self.base_cfg,
                                       _objective_name(results, report=report))))

        # Issue #768: equity grants are recorded, valued $0 for solvency --
        # surfaced so the household knows they were not silently dropped.
        equity_lines = _equity_grants_text_lines(self.base_cfg)
        if equity_lines:
            lines.append(f"\n  📝 Equity grants (valued $0 for solvency):")
            for el in equity_lines:
                lines.append(f"     {el}")

        # Category bests
        cats = _category_bests(results, report=report)
        basis = _ranking_basis(results, report=report)
        lines.append(f"\n  🏆 Best per category:")
        if basis is not None:
            lines.append(f"  {basis}")
        for c in cats[:8]:
            amount = _amount_and_score(c['net_benefit'], c['objective_score'], basis, 12)
            lines.append(f"     {c['label']:<35s}: {amount}")

        # Optimal refi level
        levels = _optimal_refi_level(results, report=report)
        lines.append(f"\n  🎯 Optimal refinance level:")
        for l in levels:
            best = l['best_level']
            lines.append(f"     {l['sm_label']} {l['dl_label']}: No Refinance ${l['no_refi']:>10,.0f} | Fill Room ${l['min_refi']:>10,.0f} | Max (${l['max_refi']:>10,.0f}) → {best}")

        # Top results
        title, top_plans = _top_plans(results)
        lines.append(f"\n  📈 {title[0]}{title[1:].lower()}:")
        if basis is not None:
            lines.append(f"  {basis}")
        several_jobs = any(job is not None for _, _, job in top_plans)
        job_header = f"{'Job choice':<28} " if several_jobs else ""
        hdr = f"  {'#':<3} {job_header}{'Scenario':<45} {'Loan-to-Value':>14} {'Net Benefit':>13} {'Liquid NW':>12} {'Assets':>11} {'Debt':>11}"
        if basis is not None:
            hdr += f" {'Score':>16}"
        lines.append(hdr)
        lines.append(f"  {'-' * (110 + len(job_header))}")
        for rank, r, job in top_plans:
            job_cell = '' if job is None else f"{job[:28]:<28} "
            # Issue #483: every figure below is a declared engine output, so it
            # is read loudly -- an absent net_benefit used to print as $0 and
            # rank the scenario as a real (bad) result.
            row = Fields(r, report=report, where=f'results[{rank - 1}]')
            label = _scenario_label(row)[:44]
            ltv = row.num('ltv')
            nb = row.num('net_benefit')
            assets = row.num('future_value')
            debt = row.num('total_debt')
            lqw = assets - debt
            score = ('' if basis is None
                     else f" {format_score(row.num('objective_score')):>16}")
            # Issue #707: a bankrupt scenario's net benefit is NOT an
            # achievable retirement -- mark it inline so a top-to-bottom
            # reader cannot draw a conclusion from the bare number.
            # Explicit absence test (DP#32): not `r.get(k) or {}`.
            shortfall = (row.mapping('drawdown_shortfall')
                         if row.has('drawdown_shortfall')
                         else Fields({}, report=report,
                                     where=f'{row.where}.drawdown_shortfall '
                                           '[not summarised]'))
            if shortfall.has('exhausted') and shortfall.flag('exhausted'):
                yr = shortfall.opt_num('first_shortfall_year', absent=0.0, reason=(
                    'the shortfall verdict reports the FIRST year the plan ran '
                    'out; a row flagged exhausted without one is a defect, and '
                    'this placeholder makes it visible as yr 0 rather than a '
                    'silent "None"'))
                lines.append(f"  {rank:<3} {job_cell}{label:<45} {ltv:>5.1%}  ${nb:>11,.0f}  ${lqw:>10,.0f}  ${assets:>9,.0f}  ${debt:>9,.0f}{score}  ⛔ EXHAUSTED yr {yr:.0f}")
            else:
                lines.append(f"  {rank:<3} {job_cell}{label:<45} {ltv:>5.1%}  ${nb:>11,.0f}  ${lqw:>10,.0f}  ${assets:>9,.0f}  ${debt:>9,.0f}{score}")

        # Year-by-year breakdown for the #1 scenario (issue #248).
        # Always shown when the data is present (DP#8: compose through data).
        yby = _top_year_by_year(results, report=report)
        if yby:
            top = _top_result(results, report=report)
            lines.append(f"\n  📅 Year-by-year breakdown — #1 scenario: {_scenario_label(top)}")
            # Subset of columns that fit a fixed-width terminal table.
            cols = [
                ('year', 'Year', 'int', 5),
                ('mortgage_payment', 'Mtg Pmt', 'money', 11),
                ('mortgage_interest', 'Interest', 'money', 11),
                ('mortgage_principal', 'Principal', 'money', 11),
                ('mortgage_balance', 'Mtg Bal', 'money', 12),
                ('sm_qc_deductible', 'Deduct Int', 'money', 11),
                ('rrsp_tax_savings', 'RRSP TaxSv', 'money', 11),
                ('primary_marginal', 'Prim MTR', 'pct', 9),
                ('total_family_income', 'Income', 'money', 11),
                ('annual_savings', 'Savings', 'money', 11),
            ]
            hdr = "  " + "".join(f"{h:>{w}}" for _, h, _, w in cols) + f"{'Net Worth':>13}"
            lines.append(hdr)
            lines.append(f"  {'-' * (len(hdr) - 2)}")
            for yr in yby:
                cells = []
                for key, _, kind, w in cols:
                    v = _year_get(yr, key)
                    if kind == 'int':
                        cells.append(f"{int(v):>{w-1}} ")
                    elif kind == 'pct':
                        cells.append(f"{v:>{w-1}.1%} ")
                    else:
                        cells.append(f"${v:>{w-2},.0f} ")
                cells.append(f"${_net_worth(yr):>11,.0f} ")
                lines.append("  " + "".join(cells))

        # RESP
        resp = _resp_cashout_comparison(results, self.base_cfg, report=report)
        if resp:
            lines.append(f"\n  📚 RESP Cash-Out Analysis:")
            if basis is not None:
                lines.append(f"  {basis}")
            for r in resp:
                row = Fields(r, report=report, where=f"RESP row {r['refi_level']}")

                def amount(choice: str) -> str:
                    return _amount_and_score(row.num(f'{choice}_net_benefit'),
                                             row.num(f'{choice}_score'), basis, 10)

                lines.append(f"     {r['refi_level']}:")
                lines.append(f"       Keep RESP:        {amount('keep')}")
                if row.has('eap_net_benefit'):
                    lines.append(f"       RESP → EAP:       {amount('eap')}  Δ {_resp_difference(r, 'eap', basis, 10)} — {_resp_verdict(r, 'eap')}")
                if row.has('collapse_net_benefit'):
                    lines.append(f"       RESP ↘ Collapse:   {amount('collapse')}  Δ {_resp_difference(r, 'collapse', basis, 10)} — {_resp_verdict(r, 'collapse')}")
                # Tax breakdown
                lines.append(f"       (Contributions ${row.num('contributions'):,.0f} tax-free, grants ${row.num('grant_clawback'):,.0f} clawed back)")

        # Issue #758: runway (months-to-ruin after an income shock), per
        # income scenario. The number a household wants before signing a
        # mortgage; surfaced beside the ranking, not buried in it.
        runway_rows = _measured_runways(results, report=report)
        if runway_rows:
            lines.append(f"\n  🛟 Runway — months to insolvency after the income shock (issue #758):")
            lines.append(f"     Headline is a LABELLED interpolation inside an honest bracket")
            lines.append(f"     (year-granular engine; ~N mo is a point estimate, [lo-hi] the range).")
            lines.append(f"     {'Scenario':<32} {'Runway':<26} {'Stress begins':>14}")
            lines.append(f"     {'-' * 76}")
            for row in runway_rows:
                verdict = Fields(row['runway'], report=report,
                                 where=f"runway[{row['label']}]")
                runway_txt = _format_runway_inline(row['runway'])
                # The stress date is null when the engagement never dated a
                # shock -- a stated absence, not a 0th month.
                stress = (verdict.num('stress_begins_months')
                          if verdict.has('stress_begins_months') else None)
                stress_txt = f"~{stress:.0f} mo" if stress is not None else "-"
                lines.append(f"     {row['label'][:31]:<32} {runway_txt:<26} {stress_txt:>14}")
            notes = _unchecked_notes(results, 'runway', 'unengaged_reason')
            lines += [f"     {note}" for note in notes]
            caveat = _rigid_spend_caveat(runway_rows, notes)
            if caveat:
                lines.append(f"     {caveat}: all spend treated as rigid (no")
                lines.append(f"     discretionary split in the contract yet) and contributions counted")
                lines.append(f"     as committed -- see the model-fidelity section.")
        elif any('runway' in r for r in results):
            lines.append(f"\n  🛟 Runway (issue #758): NOT CHECKED -- "
                         f"{_unchecked_reasons(results, 'runway', 'unengaged_reason')}")

        # Per-member savings plan (epic #841 bite 5): each family member's OWN
        # accounts, balances, room, and -- for a child savings subject -- the
        # per-year contribution its income funds and any FHSA-first-home plan.
        plan = _per_member_savings_plan(self.base_cfg, report=report)
        if plan:
            lines.append(f"\n  👪 Per-member savings plan (epic #841):")
            for p in plan:
                header = f"     {p['label']}"
                if p['income']:
                    header += f" — income ${p['income']:,.0f}"
                if p['annual_contribution']:
                    header += f", contributes ${p['annual_contribution']:,.0f}/yr"
                lines.append(header)
                if p['accounts']:
                    for a in p['accounts']:
                        lines.append(
                            f"        {a['kind']:<5} balance ${a['balance']:>12,.0f}"
                            f" | room ${a['room']:>12,.0f}")
                else:
                    lines.append(f"        — no registered accounts —")
                if p['fhsa_first_home']:
                    lines.append(
                        f"        🏠 FHSA-first plan: fund the ${p['fhsa_room']:,.0f}"
                        f" FHSA room first (first-home down payment: deductible"
                        f" in, tax-free out)")

        lines.append("")
        return "\n".join(lines)


# =============================================================================
# JSON Report
# =============================================================================

@dataclass
class JsonReport(OutputReport):
    """Machine-readable JSON output with all data and computed summaries.
    
    DP#24: JSON output round-trips — the JSON can be loaded by another
    tool or re-imported for comparison.
    
    DP#9 (issue #722): the report API has an EXPLICIT interface — no
    ``**kwargs`` catch-all that hides the real parameters and lets typos
    pass silently. ``indent`` is the one option JSON output actually
    supports (the JSON pretty-printing width, default 2); it is a named
    dataclass field now, so an unknown keyword raises ``TypeError``
    loudly instead of being swallowed by ``kwargs.get``.
    """
    # Added after the base OutputReport fields (results/base_cfg/title/
    # include_sensitivity, all defaulted), so the dataclass-generated
    # __init__ keeps them in order: (results, base_cfg, title,
    # include_sensitivity, indent). All callers pass results/base_cfg
    # positionally and the rest by keyword or default — unchanged.
    indent: int = 2

    #: The name this renderer stamps into a missing-field error (issue #483).
    REPORT_NAME = 'JSON report'

    def render(self) -> str:
        report = self.REPORT_NAME
        results = _sort_results(self.results, report=report)
        info = _situation_summary(self.base_cfg, report=report)

        output = {
            'title': self.title,
            'situation': info,
            # Issue #585 / DP#32: units disclosure + any approximation that
            # biases a headline figure for THIS config, machine-readable.
            'model_fidelity': model_fidelity.to_dict(
                self.base_cfg, _objective_name(results, report=report)),
            'category_bests': _category_bests(results, report=report),
            'optimal_refi_level': _optimal_refi_level(results, report=report),
            'resp_cashout': _resp_cashout_comparison(results, self.base_cfg,
                                                     report=report),
            # Issue #768: equity grants -- recorded, valued $0 for solvency,
            # surfaced so a machine consumer sees they were not silently
            # dropped (DP#32). Empty list when the household declared none.
            'equity_grants': _equity_grants_summary(self.base_cfg),
            # Issue #758: runway (months-to-ruin) per income scenario, at top
            # level so consumers don't have to re-derive it from `scenarios`.
            # Each scenario dict ALSO carries its own `runway` (serialized
            # RunwayResult); this is the convenience curve view.
            'runway': _runway_by_scenario(results, report=report),
            # Issue #758: the shock-date sweep curve (opt-in --runway-sweep),
            # recorded onto assumptions.runway_sweep by optimize.main. Empty
            # when the flag was not set or no shock was authored.
            'runway_sweep': (self.base_cfg.get('assumptions', {})
                            if self.base_cfg.get('assumptions') is not None
                            else {}).get('runway_sweep', []),
            # Issue #473: the chosen tax-efficient asset-location placement +
            # its after-tax benefit and per-asset-class tax-drag comparison,
            # recorded onto assumptions.asset_location by optimize.main. Empty
            # when the household declared no foreign registered sleeve to place.
            'asset_location': (self.base_cfg.get('assumptions', {})
                              if self.base_cfg.get('assumptions') is not None
                              else {}).get('asset_location', {}),
            # Each scenario dict already carries its own `year_by_year` array
            # (serialized from YearResult via dataclasses.asdict upstream).
            'scenarios': results,
            # Convenience: the #1 scenario's per-year series surfaced at top level
            # so consumers don't have to re-sort (issue #248).
            'year_by_year': [row.raw() for row in _top_year_by_year(results, report=report)],
            'total_scenarios': len(results),
        }
        
        return json.dumps(output, indent=self.indent, default=str)


# =============================================================================
# HTML Report
# =============================================================================

class HtmlReport(OutputReport):
    """Standalone HTML report with embedded CSS (no external dependencies)."""

    #: The name this renderer stamps into a missing-field error (issue #483).
    REPORT_NAME = 'HTML report'

    def render(self) -> str:
        report = self.REPORT_NAME
        results = _sort_results(self.results, report=report)
        info = _situation_summary(self.base_cfg, report=report)
        cats = _category_bests(results, report=report)
        levels = _optimal_refi_level(results, report=report)
        resp = _resp_cashout_comparison(results, self.base_cfg, report=report)
        title, top_plans = _top_plans(results)
        job_header = ('<th>Job choice</th>'
                      if any(job is not None for _, _, job in top_plans) else '')
        basis = _ranking_basis(results, report=report)
        basis_line = '' if basis is None else f'\n    <p>{html_text(basis)}</p>'
        score_header = '' if basis is None else '<th>Score</th>'

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{html_text(self.title)}</title>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #f5f7fa; color: #1a1a2e; padding: 24px; }}
  .container {{ max-width: 1200px; margin: 0 auto; }}
  h1 {{ font-size: 1.8em; margin-bottom: 16px; color: #16213e; }}
  h2 {{ font-size: 1.3em; margin: 28px 0 12px; color: #0f3460; border-bottom: 2px solid #e94560; padding-bottom: 4px; }}
  .card {{ background: white; border-radius: 12px; padding: 20px; margin-bottom: 20px; box-shadow: 0 2px 8px rgba(0,0,0,0.08); }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; }}
  .stat {{ background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: white; padding: 16px; border-radius: 8px; }}
  .stat-label {{ font-size: 0.8em; opacity: 0.9; }}
  .stat-value {{ font-size: 1.4em; font-weight: 700; margin-top: 4px; }}
  .stat-good {{ background: linear-gradient(135deg, #11998e 0%, #38ef7d 100%); }}
  .stat-warn {{ background: linear-gradient(135deg, #f093fb 0%, #f5576c 100%); }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.9em; }}
  th {{ background: #16213e; color: white; padding: 10px 12px; text-align: right; }}
  th:first-child {{ text-align: left; }}
  th:nth-child(2) {{ text-align: left; }}
  td {{ padding: 8px 12px; border-bottom: 1px solid #e8e8e8; text-align: right; }}
  td:first-child {{ text-align: center; color: #999; }}
  td:nth-child(2) {{ text-align: left; font-weight: 500; }}
  tr:hover {{ background: #f0f4ff; }}
  .rank-1 td {{ background: #fff3cd; font-weight: 600; }}
  .tag {{ display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 0.75em; font-weight: 600; }}
  .tag-yes {{ background: #d4edda; color: #155724; }}
  .tag-no {{ background: #f8d7da; color: #721c24; }}
  .tag-refi {{ background: #cce5ff; color: #004085; }}
  .bar {{ height: 24px; border-radius: 4px; background: linear-gradient(90deg, #667eea, #764ba2); transition: width 0.3s; }}
  .bar-container {{ background: #e9ecef; border-radius: 4px; margin: 4px 0; }}
  .bar-label {{ font-size: 0.8em; margin-bottom: 2px; }}
  .footer {{ text-align: center; color: #999; font-size: 0.8em; margin-top: 40px; padding: 20px; }}
  .yby-tab {{ border: 1px solid #ccd; background: #f5f7fa; color: #0f3460; padding: 6px 14px; border-radius: 6px; cursor: pointer; font-size: 0.9em; font-weight: 600; }}
  .yby-tab:hover {{ background: #e8ecff; }}
  .yby-tab.active {{ background: #0f3460; color: #fff; border-color: #0f3460; }}
  #yby-scenario {{ padding: 4px 8px; border-radius: 6px; border: 1px solid #ccd; font-size: 0.9em; }}
</style>
</head>
<body>
<div class="container">
  <h1>🏠 {html_text(self.title)}</h1>

  <div class="card">
    <h2>📋 Situation Summary</h2>
    <div class="grid">
      <div class="stat">
        <div class="stat-label">Primary Income</div>
        <div class="stat-value">${info['primary_income']:,.0f}/yr</div>
      </div>
      <div class="stat">
        <div class="stat-label">Spouse Income</div>
        <div class="stat-value">${info['spouse_income']:,.0f}/yr</div>
      </div>
      <div class="stat">
        <div class="stat-label">House Value</div>
        <div class="stat-value">${info['house_value']:,.0f}</div>
      </div>
      <div class="stat">
        <div class="stat-label">Current Mortgage</div>
        <div class="stat-value">${info['mortgage_balance']:,.0f}</div>
      </div>
      <div class="stat">
        <div class="stat-label">Current Loan-to-Value</div>
        <div class="stat-value">{info['ltv_current']:.1%}</div>
      </div>
      <div class="stat">
        <div class="stat-label">Margin Available</div>
        <div class="stat-value">${info['margin_available']:,.0f}</div>
      </div>
      <div class="stat">
        <div class="stat-label">Refinance Cash-Out (80%)</div>
        <div class="stat-value">${info['cash_out_80']:,.0f}</div>
      </div>
      <div class="stat stat-good">
        <div class="stat-label">Registered Room</div>
        <div class="stat-value">${info['total_registered_room']:,.0f}</div>
      </div>
      <div class="stat stat-warn">
        <div class="stat-label">Min Loan-to-Value to Fill</div>
        <div class="stat-value">{info['min_ltv']:.1%}</div>
      </div>
      <div class="stat">
        <div class="stat-label">RESP Balance</div>
        <div class="stat-value">${info['resp_balance']:,.0f}</div>
      </div>
    </div>
  </div>

  {self._render_model_fidelity(_objective_name(results, report=report))}

  {self._render_equity_grants()}

  <div class="card">
    <h2>🏆 Best Per Category</h2>{basis_line}
    <div>
      {self._render_category_bars(cats, basis)}
    </div>
  </div>

  <div class="card">
    <h2>🎯 Optimal Refinance Level</h2>
    <table>
      <thead>
        <tr><th>Readvanceable Mortgage</th><th>Staggered Deduction</th><th>No Refinance</th><th>Fill Registered Room</th><th>Maximum Refinance (80%)</th><th>Best</th></tr>
      </thead>
      <tbody>
        {self._render_level_rows(levels)}
      </tbody>
    </table>
    <p style="margin-top: 10px; font-size: 0.85em; color: #666;">
      <strong>Readvanceable Mortgage:</strong> Uses HELOC line of credit for investments (readvanceable mortgage investment-loan strategy)<br>
      <strong>Staggered Deduction:</strong> Spreads RRSP deduction over multiple years for tax optimization
    </p>
  </div>

  {self._render_execution_plan(results[0] if results else {}, report=report)}

  <div class="card">
    <h2>📈 {title}</h2>{basis_line}
    <table>
      <thead>
        <tr><th>#</th>{job_header}<th>Scenario</th><th>Loan-to-Value</th><th>Net Benefit</th><th>Liquid NW</th><th>Assets</th><th>Debt</th>{score_header}<th>Decumulation</th></tr>
      </thead>
      <tbody>
        {self._render_result_rows(top_plans, show_score=basis is not None)}
      </tbody>
    </table>
  </div>

  {self._render_year_by_year_card(results, report=report)}

  {self._render_resp_card(resp, basis, report=report)}

  {self._render_runway_card(results, report=report)}

  <div class="footer">
    Generated by lifedraft scenario enumerator<br>
    {len(results)} scenarios evaluated
  </div>
</div>
</body>
</html>"""

    def _render_model_fidelity(self, objective_name: Optional[str] = None) -> str:
        """Model-fidelity card (issue #585 / DP#32): units + active approximations.

        Rendered unconditionally — the units line always appears; the
        approximations list is empty-but-present when none are active for
        this config, so absence of caveats is visible, not silent.
        """
        units = model_fidelity.describe_units(self.base_cfg)
        basis = (f"real (base year {units['base_year']})"
                 if units['dollar_basis'] == 'real' else 'nominal')
        active = model_fidelity.active_approximations(self.base_cfg, objective_name)
        # #685: a caveat whose content depends on the run's OWN numbers (which
        # liability, which two rates) supplies them via `findings`. The TXT and
        # JSON surfaces already render them; this one must too, or the HTML
        # report gestures at a contradiction it declines to name.
        ctx = model_fidelity.FidelityContext(cfg=self.base_cfg,
                                             objective_name=objective_name)
        if active:
            rows = "".join(
                f'<tr><td style="text-align:left">{html_text(a.summary)}'
                + "".join(f'<br><small>&bull; {_html_code(f)}</small>' for f in a.findings_for(ctx))
                + f'</td>'
                f'<td style="text-align:left">{html_text(a.biased_figure)}</td>'
                f'<td><span class="tag tag-{"no" if a.direction.value != "unknown" else "refi"}">'
                f'{a.direction.value}</span></td>'
                f'<td style="text-align:left">{html_text(a.issue)}</td></tr>'
                for a in active
            )
            table = (f'<table><thead><tr><th style="text-align:left">Approximation</th>'
                     f'<th style="text-align:left">Biases</th><th>Direction</th>'
                     f'<th style="text-align:left">Issue</th></tr></thead><tbody>{rows}</tbody></table>')
        else:
            table = '<p style="color:#666;">No registered approximations are active for this configuration.</p>'
        return f'''<div class="card">
    <h2>🔍 Model Fidelity</h2>
    <p style="margin-bottom: 10px;"><strong>As of {html_text(units['as_of'])}</strong> | {html_text(units['currency'])} | {html_text(basis)} dollars</p>
    {table}
  </div>'''

    def _render_equity_grants(self) -> str:
        """Issue #768: surface declared equity grants as recorded-$0 cards,
        so the household sees they were not silently dropped (DP#32)."""
        grants = self.base_cfg.get('equity_grants', [])
        if not grants:
            return ''
        items = ''.join(
            f'<li>{html_text(_equity_grant_line(g))}</li>' for g in grants
        )
        return (f'<div class="card"><h2>📝 Equity Grants</h2>'
                f'<p style="margin-bottom:10px;">Recorded, valued $0 for '
                f'solvency/runway (a private, unvested, or strike-undetermined '
                f'grant is not a liquid asset — issue #768, DP#32).</p>'
                f'<ul>{items}</ul></div>')

    def _render_category_bars(self, cats: List[Dict], basis: Optional[str] = None) -> str:
        if not cats:
            return ""
        max_val = max(c['net_benefit'] for c in cats)
        rows = []
        for c in cats[:8]:
            pct = (c['net_benefit'] / max_val * 100) if max_val else 0
            amount = _amount_and_score(c['net_benefit'], c['objective_score'], basis)
            rows.append(
                f'<div class="bar-label">{html_text(c["label"])}: {amount}</div>'
                f'<div class="bar-container"><div class="bar" style="width:{pct:.0f}%"></div></div>'
            )
        return "\n".join(rows)

    def _render_level_rows(self, levels: List[Dict]) -> str:
        rows = []
        for l in levels:
            values = [l['no_refi'], l['min_refi'], l['max_refi']]
            max_v = max(values)
            cells = []
            for v in values:
                if v == max_v:
                    cells.append(f'<td><strong>${v:,.0f}</strong></td>')
                else:
                    cells.append(f'<td>${v:,.0f}</td>')
            best_tag = f'<span class="tag tag-refi">{l["best_level"]}</span>'
            rows.append(
                f'<tr>'
                f'<td>{l["sm_label"]}</td>'
                f'<td>{l["dl_label"]}</td>'
                f'{"".join(cells)}'
                f'<td>{best_tag}</td>'
                f'</tr>'
            )
        return "\n".join(rows)

    def _render_execution_plan(self, best_result: Dict, *,
                               report: str = 'HTML report') -> str:
        """Render year-by-year execution plan for the best scenario.

        Uses role-based account labels from AllocationResult. Jurisdiction-specific
        details (grant names, tax treatments) are rendered by strategy plugins.

        Issue #483: every figure is read through the loud accessors. This section
        still RE-DERIVES its sources-and-uses view from the contract instead of
        reading the result's own per-year series, and it re-runs the projection
        for the cash-flow table -- that remaining work is #226's, not this
        issue's; what #483 fixes is that nothing here can print a silent $0 for
        a value the contract never supplied.
        """
        if not best_result:
            return ""

        from strategy import FamilyState, StrategyEngine

        result = Fields(best_result, report=report, where='#1 scenario')

        # Try to get strategy from result (may have precomputed allocations).
        # The row does not carry the allocation profile that produced it, so the
        # plan shows the engine's 'balanced' profile -- a display-only stand-in,
        # and the reason #226 must replace this section with the result's own
        # year-by-year series.
        strategy_id = result.opt_text('strategy_id', absent='balanced', reason=(
            'a swept result row does not record the allocation profile it was '
            'built from, so the plan shows the engine balanced profile'))

        # Calculate total investable funds from config and results
        cash_out = result.num('cash_out')
        base = Fields(self.base_cfg, report=report, where='base_cfg')
        prop = base.opt_mapping('property', reason=NO_PROPERTY_REASON)
        # Issue #726: the plan invests what it draws from the line, not all of
        # the line. The refinance uses the same room first.
        room = max(0.0, prop.opt_num('margin_available', absent=0.0,
                                     reason=NO_PROPERTY_REASON) - cash_out)
        line_draw = _draw_fraction(result) * room
        total_cash = cash_out + line_draw

        # Get property details for sources & uses
        house_value = prop.opt_num('house_value', absent=0.0,
                                   reason=NO_PROPERTY_REASON)
        mortgage_balance = prop.opt_num('mortgage_balance', absent=0.0,
                                        reason=NO_PROPERTY_REASON)

        # Get member data generically
        family = base.mapping('family')
        member_rows = family.rows('members')
        # A household that declared no children has none (DP#16: the block
        # auto-includes on trigger data); counting is a presence question, so
        # it is asked as one.
        child_rows = family.rows('children') if family.has('children') else []
        primary = member_rows[0] if member_rows else Fields(
            {}, report=report, where='family.members[<primary>] [not declared]')
        spouse = member_rows[1] if len(member_rows) > 1 else Fields(
            {}, report=report, where='family.members[<spouse>] [not declared]')

        # Annual savings from the contract's declared rate (DP#13: no hardcoded
        # default). Issue #483: the pre-fix 20% was a reporter's opinion, not the
        # fold's -- the fold funds 0% when no rate is declared, and the plan now
        # shows the same figure the projection used.
        primary_income = primary.opt_num('gross_income', absent=0.0, reason=(
            'a member whose contract maps no active employment income (a child, '
            'or an adult out of the workforce) earns nothing this year'))
        spouse_income = spouse.opt_num('gross_income', absent=0.0, reason=(
            'a member whose contract maps no active employment income (a child, '
            'or an adult out of the workforce) earns nothing this year'))
        savings_block = base.opt_mapping('savings', reason=(
            'the contract declares no savings rate, so the fold funds nothing '
            'and the plan states the same 0%/yr'))
        annual_savings = (primary_income + spouse_income) * savings_block.opt_num(
            'rate', absent=0.0, reason=(
                'the contract declares no savings rate, so the fold funds '
                'nothing and the plan states the same 0%/yr'))

        # Try jurisdiction-aware strategy lookup
        try:
            # Canada strategies are registered via DP#16 auto-inclusion
            from countries.canada.strategies import STRATEGIES
            strategy = STRATEGIES.get(strategy_id, STRATEGIES['balanced'])
        except (ImportError, KeyError):
            # Fallback: create minimal strategy from result
            from strategy import AllocationStrategy, StrategyType
            strategy = AllocationStrategy(
                name=strategy_id.replace('_', ' ').title(),
                strategy_type=StrategyType.CUSTOM,
                rrsp_pct=0.30, spousal_rrsp_pct=0.10, tfsa_pct=0.30,
                resp_pct=0.07, non_reg_pct=0.23,
            )

        # Compute actual year 1 allocation using fill_room. An undeclared grant
        # is no room to fill, stated once here (contract_people.py keeps a
        # DECLARED 0 as a real 0, which reads identically in the plan).
        no_room_reason = ('the contract declares no contribution-room grant for '
                          'this member and kind, so the plan shows no room to fill')
        state = FamilyState(
            primary_rrsp_room=primary.opt_num('rrsp_room_accumulated', absent=0.0,
                                              reason=no_room_reason),
            spouse_rrsp_room=spouse.opt_num('rrsp_room_accumulated', absent=0.0,
                                            reason=no_room_reason),
            primary_tfsa_room=primary.opt_num('tfsa_room_accumulated', absent=0.0,
                                              reason=no_room_reason),
            spouse_tfsa_room=spouse.opt_num('tfsa_room_accumulated', absent=0.0,
                                            reason=no_room_reason),
            bracket_gap=primary_income - spouse_income,
            resp_eligible_children=len(child_rows),
        )

        engine = StrategyEngine(strategy)
        # Issue #792: honour a declared deductible-vs-registered advance
        # split in the sources-&-uses display, the same way the simulation
        # does (None = today's registered-first internal optimization). Read
        # off the property dict input_contract mapped the contract lever into.
        declared_non_reg = self.base_cfg.get('property', {}).get(
            'refinance_advance_deductible_non_reg')
        initial_alloc = engine.fill_room(
            total_cash, state,
            deductible_non_reg_first=declared_non_reg,
        )

        return self._render_plan_template(
            strategy=strategy,
            primary_name=primary.opt_text('name', absent='Primary', reason=(
                'an adult member carries no display name -- the plan labels '
                'them by role')),
            spouse_name=spouse.opt_text('name', absent='Spouse', reason=(
                'an adult member carries no display name -- the plan labels '
                'them by role')),
            primary_rrsp_room=primary.opt_num('rrsp_room_accumulated', absent=0.0,
                                              reason=no_room_reason),
            spouse_rrsp_room=spouse.opt_num('rrsp_room_accumulated', absent=0.0,
                                            reason=no_room_reason),
            primary_tfsa_room=primary.opt_num('tfsa_room_accumulated', absent=0.0,
                                              reason=no_room_reason),
            spouse_tfsa_room=spouse.opt_num('tfsa_room_accumulated', absent=0.0,
                                            reason=no_room_reason),
            total_cash=total_cash,
            annual_savings=annual_savings,
            initial_alloc=initial_alloc,
            use_sm=result.flag('readvanceable_mortgage'),
            deduct_later=result.flag('deduct_later'),
            yearly_cashflow=self._compute_yearly_cashflow(best_result, strategy,
                                                         report=report),
            house_value=house_value,
            mortgage_balance=mortgage_balance,
            refinance_cash=cash_out,
            line_draw=line_draw,
            report=report,
        )

    def _render_plan_template(self, strategy, primary_name: str, spouse_name: str,
                            primary_rrsp_room: float, spouse_rrsp_room: float,
                            primary_tfsa_room: float, spouse_tfsa_room: float,
                            total_cash: float, annual_savings: float,
                            initial_alloc, use_sm: bool, deduct_later: bool,
                            yearly_cashflow: List[Dict] = None,
                            house_value: float = 0, mortgage_balance: float = 0,
                            refinance_cash: float = 0, line_draw: float = 0,
                            *, report: str = 'HTML report') -> str:
        """Generic plan renderer - jurisdictions can override for specific labels."""
        sm_label = "Enabled (readvanceable mortgage)" if use_sm else "Disabled"
        dl_label = "Spaced over years" if deduct_later else "Immediate claim"

        # Sources & Uses section
        sources_uses = f"""
    <h3 style="margin-top: 25px; color: #0f3460;">💰 Sources & Uses of Funds</h3>
    <table>
      <thead><tr><th>Source</th><th>Amount</th><th>Description</th></tr></thead>
      <tbody>
        <tr><td>Refinance Cash-Out (80% LTV)</td><td>${refinance_cash:,.0f}</td><td>Withdraw from increased mortgage principal</td></tr>
        <tr><td>Drawn From the Home-Equity Line</td><td>${line_draw:,.0f}</td><td>What this plan borrows from the line in year 1</td></tr>
        <tr style="border-top: 2px solid #ddd;"><td><strong>Total Available</strong></td><td><strong>${refinance_cash + line_draw:,.0f}</strong></td><td>Ready to invest</td></tr>
      </tbody>
    </table>"""

        # Embed lump_sum allocation info for room calculation in cashflow table
        # (Year 1 cashflow includes annual savings, but room calculation should consider
        #  how much lump_sum uses vs available room)
        if yearly_cashflow:
            for i, cf in enumerate(yearly_cashflow):
                yearly_cashflow[i] = {
                    **cf,
                    'lump_sum_primary_rrsp': initial_alloc.primary_rrsp if i == 0 else 0,
                    'lump_sum_spouse_rrsp': initial_alloc.spouse_rrsp if i == 0 else 0,
                    'lump_sum_primary_tfsa': initial_alloc.primary_tfsa if i == 0 else 0,
                    'lump_sum_spouse_tfsa': initial_alloc.spouse_tfsa if i == 0 else 0,
                }

        cashflow_table = self._render_yearly_cashflow_table(yearly_cashflow, {
            'primary_rrsp_room': primary_rrsp_room,
            'spouse_rrsp_room': spouse_rrsp_room,
            'primary_tfsa_room': primary_tfsa_room,
            'spouse_tfsa_room': spouse_tfsa_room,
        }, report=report) if yearly_cashflow else ''

        return f"""
  <div class="card">
    <h2>📅 Execution Plan — Year-by-Year Guide</h2>
    <p><strong>Scenario:</strong> {html_text(strategy.name)} | Readvanceable Mortgage: {sm_label} | RRSP Deduction: {dl_label}</p>

    {sources_uses}

    <h3 style="margin-top: 25px; color: #0f3460;">Year 1 — Initial Allocation (Lump-Sum)</h3>
    <table>
      <thead><tr><th>Account</th><th>Amount</th><th>Room Used</th><th>Action</th></tr></thead>
      <tbody>
        <tr><td>RRSP (Primary)</td><td>${initial_alloc.primary_rrsp:,.0f}</td><td>{primary_rrsp_room:,.0f} available (used {initial_alloc.primary_rrsp/max(1,primary_rrsp_room)*100:.1f}%)</td><td>Contribute + deduct immediately</td></tr>
        <tr><td>RRSP (Spousal)</td><td>${initial_alloc.spousal_rrsp:,.0f}</td><td>Shares primary RRSP room</td><td>For spousal income splitting</td></tr>
        <tr><td>RRSP (Spouse)</td><td>${initial_alloc.spouse_rrsp:,.0f}</td><td>{spouse_rrsp_room:,.0f} available (used {initial_alloc.spouse_rrsp/max(1,spouse_rrsp_room)*100:.1f}%)</td><td>At spouse's lower MTR</td></tr>
        <tr><td>TFSA (Primary)</td><td>${initial_alloc.primary_tfsa:,.0f}</td><td>{primary_tfsa_room:,.0f} available (used {initial_alloc.primary_tfsa/max(1,primary_tfsa_room)*100:.1f}%)</td><td>Grow tax-free</td></tr>
        <tr><td>TFSA (Spouse)</td><td>${initial_alloc.spouse_tfsa:,.0f}</td><td>{spouse_tfsa_room:,.0f} available (used {initial_alloc.spouse_tfsa/max(1,spouse_tfsa_room)*100:.1f}%)</td><td>Grow tax-free</td></tr>
        <tr><td>RESP</td><td>${initial_alloc.resp:,.0f}</td><td>For matching</td><td>Grants apply</td></tr>
        <tr><td>Non-Reg/SM</td><td>${initial_alloc.non_reg:,.0f}</td><td>No room limit</td><td>HELOC investment</td></tr>
        <tr style="border-top: 2px solid #ddd;"><td><strong>Total</strong></td><td><strong>${initial_alloc.total_allocated:,.0f}</strong></td><td>-</td><td>-</td></tr>
      </tbody>
  </table>

  {cashflow_table}
  </div>
        """


    def _render_yearly_cashflow_table(self, yearly_cashflow: List[Dict],
                                     member_rooms: Dict, *,
                                     report: str = 'HTML report') -> str:
        """Render detailed yearly cash flow table with per-account breakdown.

        Available room shows what can be contributed to each account in that year:
        - Year 1: Initial accumulated room from config (carry-forward room)
        - Years 2+: New annual room generated (18% of earned income for RRSP, $7k/$6k for TFSA)
          plus any unused carry-forward room from previous years

        Issue #483: every cell is read through the loud accessors. The caller
        supplies the per-year ``lump_sum_*`` split the room arithmetic needs
        (``_render_plan_template`` overwrites it from the year-1 allocation,
        the single source of that fact); pre-fix those keys were absent and the
        arithmetic and the RESP column silently used $0.
        """
        if not yearly_cashflow:
            return ""

        cashflow = [Fields(row, report=report,
                           where=f'yearly_cashflow[{i}]')
                    for i, row in enumerate(yearly_cashflow)]
        rooms = Fields(member_rooms, report=report, where='member_rooms')
        
        # Mapping between yearly_cashflow keys and running total keys
        key_map = {
            'primary_rrsp': 'rrsp_primary',
            'spousal_rrsp': 'rrsp_spousal',
            'spouse_rrsp': 'rrsp_spouse',
            'primary_tfsa': 'tfsa_primary',
            'spouse_tfsa': 'tfsa_spouse',
            'resp': 'resp',
            'non_reg': 'non_reg',
        }
        
        # Initial room from config (accumulated carried-forward room)
        initial_primary_rrsp = rooms.num('primary_rrsp_room')
        initial_spouse_rrsp = rooms.num('spouse_rrsp_room')
        initial_primary_tfsa = rooms.num('primary_tfsa_room')
        initial_spouse_tfsa = rooms.num('spouse_tfsa_room')

        # Annual room addition (based on Year 2 contributions - these represent
        # annual room). A one-year projection has no second year to read an
        # annual-room rate from, which is a real 0 rather than a missing field.
        second_year = (Fields(yearly_cashflow[1], report=report,
                              where='yearly_cashflow[1]')
                       if len(cashflow) > 1 else Fields(
                           {}, report=report,
                           where='yearly_cashflow[1] [projection is one year]'))
        annual_rrsp_primary = second_year.opt_num('rrsp_primary', absent=0.0, reason=(
            'a one-year projection has no second year, so no annual room is '
            'derived from it'))
        annual_rrsp_spouse = second_year.opt_num('rrsp_spouse', absent=0.0, reason=(
            'a one-year projection has no second year, so no annual room is '
            'derived from it'))
        annual_tfsa = second_year.opt_num('tfsa_primary', absent=0.0, reason=(
            'a one-year projection has no second year, so no annual room is '
            'derived from it'))
        
        # Track remaining room after each year (carry-forward)
        remaining_rrsp_primary = initial_primary_rrsp
        remaining_rrsp_spouse = initial_spouse_rrsp
        remaining_tfsa_primary = initial_primary_tfsa
        remaining_tfsa_spouse = initial_spouse_tfsa
        
        # Running totals track cumulative contributions (end-of-year totals)
        running = {k: 0 for k in key_map}
        
        year_tables = ""
        for idx, yr in enumerate(cashflow[:10]):
            # Every column this table shows, read once, loudly (issue #483).
            v = {key: yr.num(key) for key in (
                'year', 'rrsp_primary', 'rrsp_spousal', 'rrsp_spouse',
                'tfsa_primary', 'tfsa_spouse', 'resp', 'non_reg',
                'rrsp_tax_savings', 'readvance_interest')}
            # Update running totals (cumulative contributions)
            for rt_key, cf_key in key_map.items():
                running[rt_key] += v[cf_key]

            # Calculate available room for this year

            if idx == 0:
                # Year 1: show initial accumulated room (carry-forward)
                primary_rrsp_avail = initial_primary_rrsp
                spouse_rrsp_avail = initial_spouse_rrsp
                primary_tfsa_avail = initial_primary_tfsa
                spouse_tfsa_avail = initial_spouse_tfsa
            else:
                # Years 2+: remaining room after Year 1 lump_sum + annual room
                # additions. Year 1's lump-sums are embedded in cashflow[0] by
                # the producer (issue #483: they are no longer optional).
                year1 = cashflow[0]
                year1_lump_sum_primary = year1.num('lump_sum_primary_rrsp')
                year1_lump_sum_spouse = year1.num('lump_sum_spouse_rrsp')
                year1_lump_sum_tfsa_primary = year1.num('lump_sum_primary_tfsa')
                year1_lump_sum_tfsa_spouse = year1.num('lump_sum_spouse_tfsa')
                
                primary_rrsp_avail = max(0, initial_primary_rrsp - year1_lump_sum_primary) + annual_rrsp_primary
                spouse_rrsp_avail = max(0, initial_spouse_rrsp - year1_lump_sum_spouse) + annual_rrsp_spouse
                primary_tfsa_avail = max(0, initial_primary_tfsa - year1_lump_sum_tfsa_primary) + annual_tfsa
                spouse_tfsa_avail = max(0, initial_spouse_tfsa - year1_lump_sum_tfsa_spouse) + annual_tfsa
            
            year_tables += f"""
    <div style="margin-bottom: 20px; border: 1px solid #ddd; padding: 15px; border-radius: 8px; background: #fafafa;">
      <h4 style="margin-top: 0; color: #0f3460;">Year {int(v['year'])}</h4>
      <table style="width: 100%; margin-top: 5px;">
        <thead>
          <tr><th>Account</th><th>Year Contribution</th><th>End Balance</th><th>Available Room</th><th>Action</th></tr>
        </thead>
        <tbody>
          <tr><td>RRSP (Primary)</td><td>${v['rrsp_primary']:,.0f}</td><td>${running['primary_rrsp']:,.0f}</td><td>${primary_rrsp_avail:,.0f}</td><td>Contribute + deduct now</td></tr>
          <tr><td>RRSP (Spousal)</td><td>${v['rrsp_spousal']:,.0f}</td><td>${running['spousal_rrsp']:,.0f}</td><td>Shares primary room</td><td>For spousal income splitting</td></tr>
          <tr><td>RRSP (Spouse)</td><td>${v['rrsp_spouse']:,.0f}</td><td>${running['spouse_rrsp']:,.0f}</td><td>${spouse_rrsp_avail:,.0f}</td><td>At spouse's lower MTR</td></tr>
          <tr><td>TFSA (Primary)</td><td>${v['tfsa_primary']:,.0f}</td><td>${running['primary_tfsa']:,.0f}</td><td>${primary_tfsa_avail:,.0f}</td><td>Grow tax-free</td></tr>
          <tr><td>TFSA (Spouse)</td><td>${v['tfsa_spouse']:,.0f}</td><td>${running['spouse_tfsa']:,.0f}</td><td>${spouse_tfsa_avail:,.0f}</td><td>Grow tax-free</td></tr>
          <tr><td>RESP</td><td>${v['resp']:,.0f}</td><td>${running['resp']:,.0f}</td><td>Grants available</td><td>CESG/QESI grants apply</td></tr>
          <tr><td>Non-Reg/SM</td><td>${v['non_reg']:,.0f}</td><td>${running['non_reg']:,.0f}</td><td>No limit</td><td>HELOC investment</td></tr>
        </tbody>
      </table>
      <p style="margin: 8px 0 0 0; font-size: 0.9em; color: #666;">
        <strong>Tax Impact:</strong> RRSP tax savings ${v['rrsp_tax_savings']:,.0f} | 
        SM interest ${v['readvance_interest']:,.0f} | 
        Refund applied to HELOC paydown
      </p>
    </div>"""
            
            # Update remaining room AFTER this year's contributions
            remaining_rrsp_primary -= v['rrsp_primary']
            remaining_rrsp_spouse -= v['rrsp_spouse']
            remaining_tfsa_primary -= v['tfsa_primary']
            remaining_tfsa_spouse -= v['tfsa_spouse']

        return f"""
    <h3 style="margin-top: 30px; color: #0f3460;">Years 1-10 — Annual Cash Flow Details</h3>
    <p style="color: #666; margin-bottom: 15px;">Per-account contributions with end balances. Year 1 uses accumulated room; Years 2+ add annual room (18% of earned income).</p>
    {year_tables}"""

    def _compute_yearly_cashflow(self, best_result: Dict, strategy, *,
                                 report: str = 'HTML report') -> List[Dict]:
        """Compute year-by-year cash flow details for the best scenario.

        Runs a mini-simulation to get actual yearly contribution amounts.
        (Replacing this re-simulation with the result's own ``year_by_year``
        series is issue #226's; #483 only makes its reads loud.)
        """
        from scenario_overlay import (
            build_overlay_config,
            ScenarioOverlay,
            refinance_amortization_fallback,
        )
        from simulation_config import SimulationConfig
        from countries.canada.rate_model import build_rate_path

        # Build overlay from best result
        # DP#18: Only set income if explicitly provided; None means no change from base
        # Issue #655: best_result['ltv'] is a swept exploration level, not a
        # specific declared refinance option -- same DP#13 placeholder
        # fallback as optimize.py's _scenario_overlay.
        result = Fields(best_result, report=report, where='#1 scenario')
        overlay = ScenarioOverlay(
            label="Cash Flow Analysis",
            cash_out=result.num('cash_out'),
            # Absent income on the row means "no change from the base" (#655):
            # an explicit optional, never a 0 income.
            primary_income=result.opt_num('primary_income', absent=None, reason=(
                'a swept row that never set a primary income means the base '
                'income applies, not a $0 earner')),
            spouse_income=result.opt_num('spouse_income', absent=None, reason=(
                'a swept row that never set a spouse income means the base '
                'income applies, not a $0 earner')),
            # The same DP#13 placeholder optimize.py's overlay carries (#655):
            # a swept LTV level is not a declared rate.
            draw_fraction=_draw_fraction(result),
            mortgage_rate=result.opt_num('mortgage_rate', absent=0.05, reason=(
                'a swept refinance level is not a declared mortgage rate, so '
                'the mini-projection runs at the same 5% placeholder the '
                'overlay itself uses (#655, DP#13)')),
            use_readvanceable=result.flag('readvanceable_mortgage'),
            deduct_later=result.flag('deduct_later'),
            refinance_amortization_years=refinance_amortization_fallback(self.base_cfg),
        )

        cfg = build_overlay_config(self.base_cfg, overlay)
        temp_config = SimulationConfig.from_dict(cfg)

        rate_path = build_rate_path(
            name="cashflow",
            initial_rate=overlay.mortgage_rate,
            term_years=temp_config.projection_years,
            rate_type='variable',
            renewal_rates=[overlay.mortgage_rate],
        )

        try:
            from simulation import FamilySimulation
            from countries.canada.adapter import CanadaAdapter
        except ImportError:
            return []

        adapter = CanadaAdapter(temp_config)
        sim = FamilySimulation(
            config=temp_config,
            adapter=adapter,
            strategy=strategy,
            rate_path=rate_path,
            use_readvanceable=overlay.use_readvanceable,
            deduct_later=overlay.deduct_later,
            line_draw=temp_config.line_draw(overlay.draw_fraction),
        )

        year_results = sim.run()

        # Extract yearly cash flow (issue #483). The contributions map is sparse
        # -- a year that funded nothing carries no key for that account -- which
        # is a real $0 and is declared once here. Every column the table reads is
        # emitted, including the year-1 lump-sum split it needs for its room
        # arithmetic: pre-fix those keys never existed, so the table computed
        # available room from silent zeros.
        contribution_keys = {
            'rrsp_primary': 'primary_rrsp',
            'rrsp_spousal': 'spousal_rrsp',
            'rrsp_spouse': 'spouse_rrsp',
            'tfsa_primary': 'primary_tfsa',
            'tfsa_spouse': 'spouse_tfsa',
            'non_reg': 'non_reg',
            'resp': 'resp',
        }
        cashflow = []
        for yr in year_results:
            contributions = Fields(
                yr.contributions, report=report,
                where=f'year {yr.year} contributions')
            row = {
                'year': yr.year,
                'annual_contribution': (sum(yr.contributions.values())
                                        if yr.contributions else 0.0),
                'readvance_interest': yr.readvance_interest,
                'rrsp_tax_savings': yr.rrsp_tax_savings,
            }
            for column, contribution_key in contribution_keys.items():
                row[column] = contributions.opt_num(
                    contribution_key, absent=0.0, reason=SPARSE_CONTRIBUTIONS_REASON)
            cashflow.append(row)

        return cashflow


    def _render_result_rows(self, top_plans: List[Tuple[int, Dict, Optional[str]]], *,
                            show_score: bool) -> str:
        report = self.REPORT_NAME
        rows = []
        for rank, r, job in top_plans:
            # Issue #483: a figure the reader sees is read loudly -- pre-fix an
            # absent net_benefit printed as a real $0 and ranked the scenario
            # as an achievable (bad) retirement.
            row = Fields(r, report=report, where=f'results[{rank - 1}]')
            label = _scenario_label(row)[:55]
            job_cell = '' if job is None else f'<td>{html_text(job)}</td>'
            ltv = row.num('ltv')
            nb = row.num('net_benefit')
            assets = row.num('future_value')
            debt = row.num('total_debt')
            lqw = assets - debt
            score_cell = (f"<td>{format_score(row.num('objective_score'))}</td>"
                          if show_score else '')
            row_class = 'rank-1' if rank == 1 else ''
            # Issue #707: a bankrupt scenario is marked inline, in its own
            # cell, so the HTML reader cannot take the net benefit figure as
            # an achievable retirement. Explicit absence test (DP#32).
            shortfall = (row.mapping('drawdown_shortfall')
                         if row.has('drawdown_shortfall')
                         else Fields({}, report=report,
                                     where=f'{row.where}.drawdown_shortfall '
                                           '[not summarised]'))
            exhausted_cell = ''
            if shortfall.has('exhausted') and shortfall.flag('exhausted'):
                yr = shortfall.opt_num('first_shortfall_year', absent=0.0, reason=(
                    'the shortfall verdict names the FIRST year the plan ran '
                    'out; a row flagged exhausted without one is a defect, and '
                    'the placeholder makes it visible as yr 0 instead of a '
                    'silent "None"'))
                exhausted_cell = (f'<td style="color:#b00;font-weight:bold;">'
                                  f'⛔ EXHAUSTED yr {yr:.0f}</td>')
            else:
                exhausted_cell = '<td></td>'
            rows.append(
                f'<tr class="{row_class}">'
                f'<td>{rank}</td>'
                f'{job_cell}'
                f'<td>{html_text(label)}</td>'
                f'<td>{ltv:.1%}</td>'
                f'<td>${nb:,.0f}</td>'
                f'<td>${lqw:,.0f}</td>'
                f'<td>${assets:,.0f}</td>'
                f'<td>${debt:,.0f}</td>'
                f'{score_cell}'
                f'{exhausted_cell}'
                f'</tr>'
            )
        return "\n".join(rows)

    def _render_year_by_year_card(self, results: List[Dict], *,
                                  report: str = 'HTML report') -> str:
        """Render the rich per-year breakdown for the top scenarios (issue #239).

        Surfaces every YearResult field, grouped by concern (Balances,
        Contributions, Taxes & SM, Mortgage & Cash Flow), for the top scenarios
        that carry a ``year_by_year`` series. Standalone: embedded JSON data +
        vanilla JS tab/selector logic, no external dependencies.

        A server-side fallback table (Balances group, #1 scenario) is rendered
        so the report is readable without JS and stays test-friendly.
        """
        ranked = _sort_results(results, report=report)
        scenarios = []
        for i, r in enumerate(ranked, start=1):
            row = Fields(r, report=report, where=f'results[{i - 1}]')
            if not row.has('year_by_year') or not row.raw()['year_by_year']:
                continue
            yby = row.raw()['year_by_year']
            if not yby:
                continue
            # DP#32 (#606): an explicit label='' is a value (the caller chose
            # no label), not absence -- only a genuinely missing key falls
            # back to the strategy name (#483: the row's own name, not '?').
            label = _scenario_label(row)
            scenarios.append({
                'rank': i,
                'label': label,
                'net_benefit': row.num('net_benefit'),
                'year_by_year': yby,
                # The loud view of the same series (issue #483): every column
                # this report will show -- server-side table AND the embedded
                # JS payload -- is read through it before the report renders,
                # so a series the reader would see as $0 stops the build.
                'year_fields': [Fields(y, report=report,
                                       where=f"results[{i - 1}].year_by_year[{j}]")
                                for j, y in enumerate(yby)],
            })
        if not scenarios:
            return ""

        # The full per-year data of every top scenario.
        payload = _script_json(scenarios)
        # JS-side column groups (injected as an f-string field so the JSON
        # braces are not re-interpreted by the f-string parser).
        groups_js = "var groups = " + _script_json(
            {name: [[k, h, kind] for (k, h, kind) in cols]
             for name, cols in YEAR_GROUPS.items()}) + ";"

        # Server-side fallback: Balances group for the #1 scenario (works without
        # JS; also keeps the report testable with string/<tr> assertions).
        top = scenarios[0]
        # Issue #483: validate EVERY column of every embedded series, because
        # the JS tabs display all four groups and a missing field there would
        # reach the reader as a $0 cell just as the server-side table would.
        for scenario in scenarios:
            for year in scenario['year_fields']:
                for group_cols in YEAR_GROUPS.values():
                    for key, _header, _kind in group_cols:
                        _year_get(year, key)
        top_years = top['year_fields']
        bal_cols = YEAR_GROUPS['Balances']
        header_cells = "".join(f"<th>{h}</th>" for _, h, _ in bal_cols)
        body_rows = []
        for yr in top_years:
            cells = []
            for key, _, kind in bal_cols:
                cells.append(f"<td>{_fmt_year_value(_year_get(yr, key), kind)}</td>")
            body_rows.append("<tr>" + "".join(cells) + "</tr>")

        # Server-side readvanceable-strategy fallback: when the #1 scenario actually
        # uses the readvanceable mortgage strategy, render its 'Taxes & SM' values directly so
        # they are visible on first glance (no JS / no tab click required). The
        # JS tabs above still offer the full interactive exploration. (issue #239)
        sm_section = ""
        if _is_sm_active(top_years):
            sm_cols = YEAR_GROUPS['Taxes & SM']
            sm_header = "".join(f"<th>{h}</th>" for _, h, _ in sm_cols)
            sm_rows = []
            for yr in top_years:
                cells = "".join(
                    f"<td>{_fmt_year_value(_year_get(yr, key), kind)}</td>"
                    for key, _, kind in sm_cols
                )
                sm_rows.append("<tr>" + cells + "</tr>")
            sm_section = f"""
    <h3 style="margin-top:18px;">💸 Readvanceable Mortgage — Taxes &amp; Deductibility (#1 scenario)</h3>
    <div style="overflow-x:auto;">
    <table id="yby-sm-table">
      <thead><tr>{sm_header}</tr></thead>
      <tbody>{"".join(sm_rows)}</tbody>
    </table>
    </div>"""

        tabs = list(YEAR_GROUPS.keys())
        tab_buttons = "".join(
            '<button type="button" class="yby-tab" data-group="' + t + '" '
            "onclick=\"ybySelectGroup(this, '" + t + "')\">" + t + '</button>'
            for t in tabs
        )
        scenario_options = "".join(
            '<option value="' + str(s['rank']) + '">#' + str(s['rank']) + ' '
            + html_text(s['label']) + ' ($' + f"{s['net_benefit']:,.0f}" + ')</option>'
            for s in scenarios
        )

        return f"""
  <div class="card" id="yby-card">
    <h2>📅 Year-by-Year Breakdown</h2>
    <div style="display:flex; flex-wrap:wrap; gap:12px; align-items:center; margin-bottom:12px;">
      <label style="font-size:0.9em; color:#666;">Scenario:
        <select id="yby-scenario" onchange="ybySelectScenario()" style="margin-left:6px;">
          {scenario_options}
        </select>
      </label>
      <span style="font-size:0.85em; color:#999;" id="yby-label">{html_text(top['label'])}</span>
    </div>
    <div class="yby-tabs" style="display:flex; flex-wrap:wrap; gap:6px; margin-bottom:12px;">
      {tab_buttons}
    </div>
    <div style="overflow-x:auto;">
    <table id="yby-table">
      <thead><tr id="yby-head">{header_cells}</tr></thead>
      <tbody id="yby-body">
        {"".join(body_rows)}
      </tbody>
    </table>
    </div>
    {sm_section}
    <p style="margin-top:10px; font-size:0.85em; color:#666;">
      Balances, contributions, taxes &amp; readvanceable mortgage strategy, and mortgage / cash flow per
      projection year. Switch tabs to explore each concern; pick a scenario to compare.
    </p>
    <script type="application/json" id="yby-data">{payload}</script>
    <script>
      (function() {{
        var data = JSON.parse(document.getElementById('yby-data').textContent);
        {groups_js}
        var curScenario = data[0].rank;
        var curGroup = 'Balances';
        function money(v) {{ return '$' + Number(v || 0).toLocaleString('en-US', {{maximumFractionDigits:0}}); }};
        function pct(v) {{ return (Number(v || 0) * 100).toFixed(2) + '%'; }};
        function fmt(v, kind) {{
          if (kind === 'int') return String(parseInt(v || 0, 10));
          if (kind === 'pct') return pct(v);
          return money(v);
        }}
        function get(yr, key) {{
          if (key === 'net_worth') return (yr.total_assets || 0) - (yr.total_debt || 0);
          if (key.indexOf('.') > -1) {{
            var parts = key.split('.');
            var nested = yr[parts[0]] || {{}};
            return nested[parts[1]] || 0;
          }}
          return yr[key] || 0;
        }}
        function render() {{
          var sc = data.find(function(s) {{ return s.rank === curScenario; }}) || data[0];
          var cols = groups[curGroup];
          var head = cols.map(function(c) {{ return '<th>' + c[1] + '</th>'; }}).join('');
          var rows = sc.year_by_year.map(function(yr) {{
            var cells = cols.map(function(c) {{ return '<td>' + fmt(get(yr, c[0]), c[2]) + '</td>'; }}).join('');
            return '<tr>' + cells + '</tr>';
          }}).join('');
          document.getElementById('yby-head').innerHTML = head;
          document.getElementById('yby-body').innerHTML = rows;
          document.getElementById('yby-label').textContent = sc.label;
        }}
        window.ybySelectGroup = function(btn, group) {{
          curGroup = group;
          var tabs = document.querySelectorAll('.yby-tab');
          for (var i = 0; i < tabs.length; i++) tabs[i].classList.remove('active');
          btn.classList.add('active');
          render();
        }};
        window.ybySelectScenario = function() {{
          curScenario = parseInt(document.getElementById('yby-scenario').value, 10);
          render();
        }};
        var firstTab = document.querySelector('.yby-tab');
        if (firstTab) firstTab.classList.add('active');
      }})();
    </script>
  </div>"""

    def _render_resp_card(self, resp: List[Dict], basis: Optional[str] = None, *,
                          report: str = 'HTML report') -> str:
        if not resp:
            return ""
        rows = []
        for r in resp:
            row = Fields(r, report=report, where=f"RESP row {r['refi_level']}")

            def amount(choice: str) -> str:
                return _amount_and_score(row.num(f'{choice}_net_benefit'),
                                         row.num(f'{choice}_score'), basis)

            # Keep RESP row
            rows.append(f'<tr><td>{r["refi_level"]}</td><td>Keep RESP</td><td>{amount("keep")}</td><td>—</td><td><span class="tag tag-neutral">Baseline</span></td></tr>')
            if row.has('eap_net_benefit'):
                rows.append(f'<tr><td>{r["refi_level"]}</td><td>RESP → EAP</td><td>{amount("eap")}</td><td>{_resp_difference(r, "eap", basis)}</td><td>{_resp_tag(r, "eap")}</td></tr>')
            if row.has('collapse_net_benefit'):
                rows.append(f'<tr><td>{r["refi_level"]}</td><td>RESP ↘ Collapse</td><td>{amount("collapse")}</td><td>{_resp_difference(r, "collapse", basis)}</td><td>{_resp_tag(r, "collapse")}</td></tr>')
        head = Fields(resp[0], report=report, where='RESP row 0')
        balance = head.num('resp_balance')
        contrib = head.num('contributions')
        clawback = head.num('grant_clawback')
        earnings = head.num('earnings')
        return f"""
  <div class="card">
    <h2>📚 RESP Cash-Out Analysis</h2>{'' if basis is None else f'<p>{html_text(basis)}</p>'}
    <p>RESP Balance: <strong>${balance:,.2f}</strong> | Contributions: <strong>${contrib:,.2f}</strong> | Grants (clawed back): <strong>${clawback:,.2f}</strong> | Earnings: <strong>${earnings:,.2f}</strong></p>
    <table>
      <thead><tr><th>Refi Level</th><th>Strategy</th><th>Net Benefit</th><th>Δ vs Keep</th><th>Verdict</th></tr></thead>
      <tbody>{"".join(rows)}</tbody>
    </table>
  </div>"""

    def _render_runway_card(self, results: List[Dict], *,
                            report: str = 'HTML report') -> str:
        """Issue #758: a runway (months-to-ruin) card per income scenario.
        The number a household wants before signing a mortgage, surfaced
        as a first-class card beside the ranking. The headline is a labelled
        interpolation inside an honest bracket; both travel to the reader."""
        rows_html = []
        runway_rows = _measured_runways(results, report=report)
        if not runway_rows:
            if any('runway' in r for r in results):
                return f"""
  <div class="card">
    <h2>🛟 Runway (issue #758)</h2>
    <p style="color:#a00;">NOT CHECKED — {_html_code(_unchecked_reasons(results, 'runway', 'unengaged_reason'))} This is NOT a
    finding of safety: the household has not been checked, not cleared.</p>
  </div>"""
            return ""
        for row in runway_rows:
            rw = row['runway']
            verdict = Fields(rw, report=report, where=f"runway[{row['label']}]")
            runway_txt = _format_runway_inline(rw)
            # A null stress date is a stated absence (no shock dated), not month 0.
            stress = (verdict.num('stress_begins_months')
                      if verdict.has('stress_begins_months') else None)
            stress_txt = f"~{stress:.0f} mo" if stress is not None else "—"
            caveats = []
            if verdict.flag('relies_on_credit_facility'):
                caveats.append("leans on an unsecured credit line (lender can cut it)")
            if verdict.flag('drew_registered'):
                caveats.append("drew RRSP — taxed at the low job-loss-year rate")
            caveat_txt = "; ".join(caveats) if caveats else "—"
            rows_html.append(
                f"<tr><td>{html_text(row['label'])}</td><td><strong>{runway_txt}</strong></td>"
                f"<td>{stress_txt}</td><td>{caveat_txt}</td></tr>")
        notes = _unchecked_notes(results, 'runway', 'unengaged_reason')
        bias = [_html_code(note) for note in notes]
        caveat = _rigid_spend_caveat(runway_rows, notes)
        if caveat:
            bias.append(
                f"{caveat}: all spend is treated as rigid (no "
                "discretionary/non-discretionary split exists in the contract yet) and "
                "contributions are counted as committed — a household in real distress "
                "stops both, so the true runway is longer. See the model-fidelity section.")
        return f"""
  <div class="card">
    <h2>🛟 Runway — months to insolvency after the income shock (issue #758)</h2>
    <p>The headline is a <em>labelled interpolation</em> inside an honest bracket
    (the engine steps in years; ~N mo is a point estimate, [lo–hi] the structural
    range). <code>&gt;=N mo (survives)</code> = the cushion outlasts the horizon.</p>
    <table>
      <thead><tr><th>Scenario</th><th>Runway</th><th>Stress begins</th><th>Caveats</th></tr></thead>
      <tbody>{"".join(rows_html)}</tbody>
    </table>
    <p style="color:#666;font-size:0.9em;">{"<br>".join(bias)}</p>
  </div>"""


# =============================================================================
# Markdown Report (issue #814)
# =============================================================================

def _md_table(headers: List[str], rows: List[List[str]]) -> str:
    """Render a GitHub-flavored Markdown table from string cells.

    Pure presentation (DP#8/DP#25): the caller has already formatted each
    cell; this only lays out the pipe/`---` grid. A GFM table with no body
    rows is still a valid (empty) table, so the caller decides whether to
    emit the section at all.
    """
    lines = ["| " + " | ".join(headers) + " |",
             "| " + " | ".join("---" for _ in headers) + " |"]
    for r in rows:
        lines.append("| " + " | ".join(str(c).replace("|", "\\|") for c in r) + " |")
    return "\n".join(lines)


def _md_fidelity_lines(cfg: Dict, objective_name: Optional[str]) -> List[str]:
    """The model-fidelity body as clean GFM, reusing the SAME shared text
    spelling the TXT report renders (DP#9: one source of truth). The leading
    'MODEL FIDELITY' banner is dropped (the section already has an `##`
    heading); the text report's `  - ` / `      * ` indentation is mapped to
    nested Markdown list items so the caveats read as a list, not a wall."""
    out: List[str] = []
    for line in _model_fidelity_text_lines(cfg, objective_name)[1:]:
        if line.startswith("      * "):
            out.append(f"  - {_md_caveat(line[8:])}")
        elif line.startswith("  - "):
            out.append(f"- {_md_caveat(line[4:])}")
        else:
            out.append(_md_caveat(line))
    return out


class MarkdownReport(OutputReport):
    """GitHub-flavored Markdown report — the format to paste a decision
    summary into notes, a PR, or chat (issue #814).

    A THIN renderer (DP#8/DP#25): it recomputes nothing. Every section reads
    the SAME derived data the text/HTML siblings read (`_situation_summary`,
    `_category_bests`, `_optimal_refi_level`, `_resp_cashout_comparison`,
    `_runway_by_scenario`, the shared model-fidelity/equity-grant spellings),
    formatting it as headings and tables rather than forking the logic.
    """

    #: The name this renderer stamps into a missing-field error (issue #483).
    REPORT_NAME = 'Markdown report'

    def render(self) -> str:
        report = self.REPORT_NAME
        results = _sort_results(self.results, report=report)
        info = _situation_summary(self.base_cfg, report=report)

        parts: List[str] = [f"# {md_text(self.title)}", ""]

        # Situation summary
        parts.append("## Situation Summary")
        parts.append("")
        parts.append(_md_table(
            ["Metric", "Value"],
            [
                ["Primary Income", f"${info['primary_income']:,.0f}/yr"],
                ["Spouse Income", f"${info['spouse_income']:,.0f}/yr"],
                ["House Value", f"${info['house_value']:,.0f}"],
                ["Current Mortgage", f"${info['mortgage_balance']:,.0f}"],
                ["Current Loan-to-Value", f"{info['ltv_current']:.1%}"],
                ["Margin Available", f"${info['margin_available']:,.0f}"],
                ["Refinance Cash-Out (80%)", f"${info['cash_out_80']:,.0f}"],
                ["Registered Room", f"${info['total_registered_room']:,.0f}"],
                ["Min Loan-to-Value to Fill", f"{info['min_ltv']:.1%}"],
                ["RESP Balance", f"${info['resp_balance']:,.0f}"],
            ],
        ))
        parts.append("")

        # Model fidelity (issue #585 / DP#32): units + any active approximations.
        parts.append("## Model Fidelity")
        parts.append("")
        parts.extend(_md_fidelity_lines(self.base_cfg,
                                        _objective_name(results, report=report)))
        parts.append("")

        # Equity grants (issue #768): recorded, valued $0 for solvency.
        equity_lines = _equity_grants_text_lines(self.base_cfg)
        if equity_lines:
            parts.append("## Equity Grants")
            parts.append("")
            parts.append("Recorded, valued $0 for solvency/runway (a private, "
                         "unvested, or strike-undetermined grant is not a liquid "
                         "asset — issue #768, DP#32).")
            parts.append("")
            for el in equity_lines:
                parts.append(f"- {md_text(el)}")
            parts.append("")

        # Best per category
        cats = _category_bests(results, report=report)
        basis = _ranking_basis(results, report=report)
        basis_lines = [] if basis is None else [md_text(basis), ""]
        parts.append("## Best Per Category")
        parts.append("")
        parts += basis_lines
        parts.append(_md_table(
            ["Category", "Net Benefit"],
            [[md_text(c['label']),
              _amount_and_score(c['net_benefit'], c['objective_score'], basis)]
             for c in cats[:8]],
        ))
        parts.append("")

        # Optimal refinance level
        levels = _optimal_refi_level(results, report=report)
        parts.append("## Optimal Refinance Level")
        parts.append("")
        parts.append(_md_table(
            ["Readvanceable Mortgage", "Staggered Deduction", "No Refinance",
             "Fill Registered Room", "Maximum Refinance (80%)", "Best"],
            [[l['sm_label'], l['dl_label'], f"${l['no_refi']:,.0f}",
              f"${l['min_refi']:,.0f}", f"${l['max_refi']:,.0f}", l['best_level']]
             for l in levels],
        ))
        parts.append("")

        # Top N scenarios
        title, top_plans = _top_plans(results)
        parts.append(f"## {title}")
        parts.append("")
        basis = _ranking_basis(results, report=report)
        if basis is not None:
            parts.extend([md_text(basis), ""])
        job_header = (["Job choice"]
                      if any(job is not None for _, _, job in top_plans) else [])
        scenario_rows = []
        for rank, r, job in top_plans:
            # Issue #483: every cell is read loudly -- a bare absent
            # net_benefit used to print as a real $0 row.
            row = Fields(r, report=report, where=f'results[{rank - 1}]')
            label = _scenario_label(row)
            ltv = row.num('ltv')
            nb = row.num('net_benefit')
            assets = row.num('future_value')
            debt = row.num('total_debt')
            lqw = assets - debt
            # Issue #707: a bankrupt scenario's net benefit is NOT an achievable
            # retirement — mark it inline (explicit absence test, DP#32) so a
            # reader cannot read the bare number as a conclusion.
            shortfall = (row.mapping('drawdown_shortfall')
                         if row.has('drawdown_shortfall')
                         else Fields({}, report=report,
                                     where=f'{row.where}.drawdown_shortfall '
                                           '[not summarised]'))
            decum = ""
            if shortfall.has('exhausted') and shortfall.flag('exhausted'):
                first_year = shortfall.opt_num('first_shortfall_year', absent=0.0, reason=(
                    'the shortfall verdict names the FIRST year the plan ran out; '
                    'a row flagged exhausted without one is a defect, and the '
                    'placeholder makes it visible as yr 0 instead of "None"'))
                decum = f"⛔ EXHAUSTED yr {first_year:.0f}"
            scenario_rows.append([
                rank, *([] if job is None else [md_text(job)]), md_text(label),
                f"{ltv:.1%}", f"${nb:,.0f}", f"${lqw:,.0f}",
                f"${assets:,.0f}", f"${debt:,.0f}",
                *([] if basis is None else [format_score(row.num('objective_score'))]),
                decum,
            ])
        parts.append(_md_table(
            ["#", *job_header, "Scenario", "Loan-to-Value", "Net Benefit",
             "Liquid NW", "Assets", "Debt",
             *([] if basis is None else ["Score"]), "Decumulation"],
            scenario_rows,
        ))
        parts.append("")

        # Year-by-year breakdown for the #1 scenario (issue #248). Balances
        # group mirrors the HTML server-side fallback; the Taxes & SM group is
        # added only when the top scenario actually uses the readvanceable
        # strategy (so a non-SM run shows no empty SM table).
        yby = _top_year_by_year(results, report=report)
        if yby:
            top_label = _scenario_label(_top_result(results, report=report))
            parts.append(f"## Year-by-Year Breakdown — #1 Scenario: {md_text(top_label)}")
            parts.append("")
            for group in ('Balances', 'Taxes & SM'):
                cols = YEAR_GROUPS[group]
                if group == 'Taxes & SM' and not (
                        _is_sm_active(yby) or _is_wht_active(yby)):
                    continue
                parts.append(f"### {group}")
                parts.append("")
                parts.append(_md_table(
                    [h for _, h, _ in cols],
                    [[_fmt_year_value(_year_get(yr, key), kind)
                      for key, _, kind in cols] for yr in yby],
                ))
                parts.append("")

        # Issue #488: the best deduction schedule for declared contributions.
        schedule_lines = _deduction_schedule_lines(results)
        if schedule_lines:
            parts.append("## Best RRSP Deduction Schedule")
            parts.append("")
            parts.append("```")
            parts.extend(_one_line(line) for line in schedule_lines)
            parts.append("```")
            parts.append("")

        # RESP cash-out analysis
        resp = _resp_cashout_comparison(results, self.base_cfg, report=report)
        if resp:
            parts.append("## RESP Cash-Out Analysis")
            parts.append("")
            head = Fields(resp[0], report=report, where='RESP row 0')
            balance = head.num('resp_balance')
            contrib = head.num('contributions')
            clawback = head.num('grant_clawback')
            earnings = head.num('earnings')
            parts.append(
                f"RESP Balance: **${balance:,.2f}** | Contributions: "
                f"**${contrib:,.2f}** | Grants (clawed back): **${clawback:,.2f}** "
                f"| Earnings: **${earnings:,.2f}**")
            parts.append("")
            parts += basis_lines
            resp_rows = []
            for r in resp:
                row = Fields(r, report=report, where=f"RESP row {r['refi_level']}")

                def amount(choice: str) -> str:
                    return _amount_and_score(row.num(f'{choice}_net_benefit'),
                                             row.num(f'{choice}_score'), basis)

                resp_rows.append([r['refi_level'], "Keep RESP", amount('keep'), "—", "Baseline"])
                if row.has('eap_net_benefit'):
                    resp_rows.append([r['refi_level'], "RESP → EAP", amount('eap'),
                                      _resp_difference(r, 'eap', basis), _resp_verdict(r, 'eap')])
                if row.has('collapse_net_benefit'):
                    resp_rows.append([r['refi_level'], "RESP ↘ Collapse", amount('collapse'),
                                      _resp_difference(r, 'collapse', basis), _resp_verdict(r, 'collapse')])
            parts.append(_md_table(
                ["Refi Level", "Strategy", "Net Benefit", "Δ vs Keep", "Verdict"],
                resp_rows,
            ))
            parts.append("")

        # Runway (issue #758): months-to-insolvency after the income shock.
        runway_rows = _measured_runways(results, report=report)
        if runway_rows:
            parts.append("## Runway — Months to Insolvency After the Income Shock")
            parts.append("")
            parts.append(
                "The headline is a *labelled interpolation* inside an honest "
                "bracket (the engine steps in years; ~N mo is a point estimate, "
                "[lo–hi] the range). `>=N mo (survives)` = the cushion outlasts "
                "the horizon.")
            parts.append("")
            rw_rows = []
            for row in runway_rows:
                rw = row['runway']
                verdict = Fields(rw, report=report, where=f"runway[{row['label']}]")
                runway_txt = _format_runway_inline(rw)
                # A null stress date is a stated absence (no shock dated), not month 0.
                stress = (verdict.num('stress_begins_months')
                          if verdict.has('stress_begins_months') else None)
                stress_txt = f"~{stress:.0f} mo" if stress is not None else "—"
                caveats = []
                if verdict.flag('relies_on_credit_facility'):
                    caveats.append("leans on an unsecured credit line (lender can cut it)")
                if verdict.flag('drew_registered'):
                    caveats.append("drew RRSP — taxed at the low job-loss-year rate")
                caveat_txt = "; ".join(caveats) if caveats else "—"
                rw_rows.append([md_text(row['label']), runway_txt, stress_txt, caveat_txt])
            parts.append(_md_table(
                ["Scenario", "Runway", "Stress begins", "Caveats"], rw_rows))
            parts.append("")
            notes = _unchecked_notes(results, 'runway', 'unengaged_reason')
            parts += [f"- {_md_caveat(note)}" for note in notes]
            caveat = _rigid_spend_caveat(runway_rows, notes)
            if caveat:
                parts += [""] * bool(notes) + [
                    f"{caveat}: all spend is treated as rigid and "
                    "contributions are counted as committed — a household in real "
                    "distress stops both, so the true runway is longer. See the "
                    "model-fidelity section."]
            parts.append("")
        elif any('runway' in r for r in results):
            parts.append("## Runway")
            parts.append("")
            reasons = _md_caveat(_unchecked_reasons(results, 'runway', 'unengaged_reason'))
            parts.append(
                f"NOT CHECKED — {reasons} This is NOT a "
                "finding of safety: the household has not been checked, not cleared.")
            parts.append("")

        # Per-member savings plan (epic #841 bite 5): each family member's OWN
        # accounts, balances, room, and (for a child savings subject) the
        # per-year contribution its income funds plus any FHSA-first-home plan.
        plan = _per_member_savings_plan(self.base_cfg, report=report)
        if plan:
            parts.append("## Per-Member Savings Plan")
            parts.append("")
            for p in plan:
                heading = f"### {md_text(p['label'])}"
                suffix = []
                if p['income']:
                    suffix.append(f"income ${p['income']:,.0f}")
                if p['annual_contribution']:
                    suffix.append(f"contributes ${p['annual_contribution']:,.0f}/yr")
                if suffix:
                    heading += " — " + ", ".join(suffix)
                parts.append(heading)
                parts.append("")
                if p['accounts']:
                    parts.append(_md_table(
                        ["Account", "Balance", "Contribution Room"],
                        [[a['kind'], f"${a['balance']:,.0f}", f"${a['room']:,.0f}"]
                         for a in p['accounts']],
                    ))
                else:
                    parts.append("_No registered accounts modelled._")
                parts.append("")
                if p['fhsa_first_home']:
                    parts.append(
                        f"🏠 **FHSA-first plan:** fund the ${p['fhsa_room']:,.0f} "
                        f"FHSA room first — for a first-home buyer the FHSA beats "
                        f"the TFSA and RRSP (deductible in, tax-free out).")
                    parts.append("")

        parts.append(f"_Generated by lifedraft scenario enumerator — "
                     f"{len(results)} scenarios evaluated._")
        parts.append("")
        return "\n".join(parts)


# =============================================================================
# CSV: tidy long-format year-by-year export (issue #248)
# =============================================================================

def write_year_by_year_csv(results: List[Dict], path: str,
                           all_scenarios: bool = False) -> int:
    """Write a tidy long-format CSV: one row per (scenario, year).

    Columns: scenario_rank, scenario_label, plus every YearResult field
    (from the serialized `year_by_year` dicts). DP#8/DP#25: pure
    serialization of data the simulation already produced — no recompute.

    By default only the #1 scenario is exported (matching the txt/html
    "top scenario" behaviour). Pass all_scenarios=True to emit every
    scenario that carries a year_by_year series.

    Returns the number of data rows written.
    """
    import csv

    ranked = _sort_results(results, report='year-by-year CSV export')
    if not all_scenarios:
        ranked = ranked[:1]

    # Determine the field set from the first available year_by_year row. Issue
    # #483: presence-tested, never `or []` -- a row that carries NO series (a
    # score-only run, #1058) contributes no columns, which is different from a
    # series that exists and is empty.
    field_keys: List[str] = []
    for r in ranked:
        series = r['year_by_year'] if 'year_by_year' in r else []
        if series:
            field_keys = list(series[0].keys())
            break

    rows_written = 0
    with open(path, 'w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['scenario_rank', 'scenario_label'] + field_keys)
        for rank, r in enumerate(ranked, start=1):
            # A row the sweep never labelled writes an empty name cell -- the
            # column is the scenario's name, and an empty one is visible.
            label = r['label'] if 'label' in r else ''
            for yr in (r['year_by_year'] if 'year_by_year' in r else []):
                row = [rank, label]
                for k in field_keys:
                    # A key this year row does not carry writes an empty cell:
                    # the column exists because another row has it. Not a
                    # fabricated zero -- an empty CSV cell (DP#32).
                    v = yr[k] if k in yr else ''
                    # Flatten dict fields (e.g. contributions) to a compact string.
                    if isinstance(v, dict):
                        v = ';'.join(f"{kk}={vv}" for kk, vv in v.items())
                    row.append(v)
                writer.writerow(row)
                rows_written += 1
    return rows_written


# =============================================================================
# Factory
# =============================================================================

def create_report(fmt: OutputFormat, results: List[Dict], base_cfg: Dict,
                  title: str = "Refinance Scenario Analysis",
                  include_sensitivity: bool = False,
                  indent: int = 2) -> OutputReport:
    """Create an output report from a format enum.
    
    DP#8: compose through data. The format is data; the factory produces
    the right plugin.
    
    DP#9 (issue #722): explicit, named parameters only -- no ``**kwargs``
    catch-all. ``indent`` is the JSON pretty-printing width (default 2);
    it is forwarded to :class:`JsonReport` and ignored by the text/html
    plugins, which have no such option. An unknown keyword now raises
    ``TypeError`` instead of being silently swallowed.
    """
    common = dict(results=results, base_cfg=base_cfg, title=title,
                  include_sensitivity=include_sensitivity)
    if fmt == OutputFormat.TEXT:
        return TextReport(**common)
    elif fmt == OutputFormat.JSON:
        return JsonReport(**common, indent=indent)
    elif fmt == OutputFormat.HTML:
        return HtmlReport(**common)
    elif fmt == OutputFormat.MARKDOWN:
        return MarkdownReport(**common)
    else:
        raise ValueError(f"Unknown output format: {fmt}")


def write_report(fmt: OutputFormat, results: List[Dict], base_cfg: Dict,
                 path: str, title: str = "Refinance Scenario Analysis",
                 include_sensitivity: bool = False,
                 indent: int = 2):
    """Convenience: create and write a report in one call.

    DP#9 (issue #722): explicit, named parameters -- no ``**kwargs``
    catch-all; an unknown keyword raises ``TypeError``.
    """
    report = create_report(fmt, results, base_cfg, title,
                           include_sensitivity=include_sensitivity,
                           indent=indent)
    report.write(path)

# =============================================================================
# Console reports for the exploration dimensions (issue #232, slice 3)
#
# Moved out of optimize.py: these render the ranked rows the module's one
# exploration seam returns (``explore(dimension, cfg)``). DP#25: the
# reporting layer consumes result dicts
# and never imports optimize; the caller -- optimize.py's CLI entry -- renders.
# =============================================================================


def _print_refinance_basis(results: List[Dict]) -> None:
    """State WHERE the refinance candidates below came from (#845/#846).

    The reader must never have to infer whether this table swept their declared
    ``decisions.mortgage.refinance_options`` or a ladder this tool made up. Read
    off the same rows whose net_benefit is printed, so the basis cannot disagree
    with the numbers (DP#9).
    """
    annotated = any(r.get('refinance_annotated') for r in results)
    # Issue #483: an undeclared refinance option is a REAL 0 declarations (#853
    # only annotates the rows of a contract that declared some), read as such.
    declared_counts = {
        Fields(r, report='refinance basis report', where=f'results[{i}]')
        .opt_num('refinance_declared_count', absent=0.0, reason=(
            'a row without the #853 annotation comes from a contract that '
            'declared no refinance options, so it declared 0 of them'))
        for i, r in enumerate(results)}
    declared_count = int(max(declared_counts)) if declared_counts else 0

    if annotated and declared_count > 0:
        # Issue #853 / DP#33: the declaration is a LENS on the full sweep, not a
        # blindfold that hides it. The whole LTV ladder was explored; the
        # household's own options are MARKED in situ (★) rather than replacing
        # the curve, so a rung they did not declare can still win and be seen.
        marked = sorted({r.get('refinance_declared_label')
                         for r in results if r.get('refinance_declared')})
        print(f"\n  ✅ BASIS: the FULL LTV sweep, with your {declared_count} declared refinance")
        print(f"      option(s) (decisions.mortgage.refinance_options) marked ★ in situ (#853).")
        print(f"      The whole curve is ranked, NOT just your options — a rung you did not declare")
        print(f"      can still win, and you will see it. ★ = your declared option:")
        for label in marked:
            print(f"        ★ {label}")
        return

    if declared_count > 0:
        # A caller forced an explicit ladder while the household HAD declared
        # options. Overriding is allowed; doing it quietly is not -- that is
        # exactly how #845's two contradictory authoritative answers happened.
        print(f"\n  ⚠️  BASIS: a generic LTV ladder authored by this tool — it OVERRIDES the")
        print(f"      {declared_count} refinance option(s) you declared at "
              f"decisions.mortgage.refinance_options.")
        print(f"      The rows below are NOT your declared options and must not be read as a")
        print(f"      ranking of them (#845).")
        return

    print(f"\n  ℹ️  BASIS: a generic LTV ladder authored by this tool — you declared no")
    print(f"      decisions.mortgage.refinance_options, so there is nothing to rank against it.")
    print(f"      Declare them to have this table sweep YOUR options instead (#846).")


def structure_deductibility_caveat_lines() -> List[str]:
    """What this ranking now prices, and the one limitation that remains (#850).

    #845 makes advance-vs-line rankable at equal leverage; #850 now prices the
    s.20(1)(c) asymmetry that motivates the choice — a ``borrowing_purpose``
    trace deducts interest on the invested portion of both the advance and the
    drawn line, and the advance's deductible balance amortizes away with the
    principal (the erosion #849 names) while the line's does not. Only the
    portion of the lump that lands in a NON-registered account is traced as
    deductible; a dollar borrowed to fill RRSP/TFSA room is not (correct).

    Remaining limitation (issue on ``apply_sm_interest``): the Quebec deduction
    cap is applied but valued at the combined fed+QC rate, and the FEDERAL
    deduction has no such cap. That understates the deductible benefit on the
    LINE specifically (the capped leg), i.e. it works against the line. The
    ranking has been shown robust to it: removing the cap from the line's
    federal leg entirely still leaves the advance ahead. Stated here rather
    than left implied (DP#32). Extracted as a tested helper so ``main()`` gains
    no statements.
    """
    return [
        "",
        "  ℹ️  DEDUCTIBILITY IS PRICED (issue #850): interest on the invested portion of both the",
        "      advance and the drawn line is deducted; the advance's deductible balance amortizes",
        "      away with principal, the line's does not (the s.20(1)(c) asymmetry #849 asks about).",
        "      Only the NON-registered portion of the lump is deductible (filling RRSP/TFSA is not).",
        "  ⚠️  One known limit: apply_sm_interest values the Quebec cap at the combined fed+QC rate",
        "      and the federal deduction has no cap — this UNDERSTATES the line's benefit, not the",
        "      advance's. The ranking is robust to it (advance still leads with the cap removed).",
    ]


def _print_structure_deductibility_caveat() -> None:
    """Print :func:`structure_deductibility_caveat_lines` (issue #850)."""
    for line in structure_deductibility_caveat_lines():
        print(line)


def _print_refinance_refusals(results: List[Dict]) -> None:
    """Name every declared refinance option the engine REFUSED to score, and why
    (issue #891, DP#32/#681).

    Mirror of ``_print_structure_refusals``: a declared option whose cash-out
    breaches the 80% charge limit is ABSENT from the tables above (it was never
    simulable), and an absence read as a poor ranking would be exactly the
    silent-drop #681 forbids. So it is named here with its reason IN WORDS.
    """
    refused = [r for r in results if r.get('refinance_refused')]
    if not refused:
        return
    print(f"\n  ⚠️  NOT SCORED — {len(refused)} declared refinance option(s) the engine REFUSED:")
    for r in refused:
        refused = Fields(r, report='refinance refusals report',
                         where=f"refused option {r.get('refinance_label')}")
        print(f"      • '{r.get('refinance_label')}' (cash-out ${refused.num('cashout'):,.0f})")
        print(f"        {r.get('refinance_refusal')}")
    print(f"      These options are ABSENT from the tables above — do not read their absence as a")
    print(f"      poor ranking; the charge cannot support them at all (#891/#664).")


def _print_ltv_exploration(results: List[Dict]) -> None:
    """Print formatted LTV exploration results."""
    print(f"\n{'=' * 120}")
    print(f"  📊 LTV EXPLORATION — Strategies at each LTV level")
    print(f"{'=' * 120}")

    # Issue #891: a refused over-limit declared option is a marker row carrying
    # no net_benefit -- keep it out of the ranking tables (it was never scored)
    # and name it in a loud NOT SCORED notice below, exactly as the structure
    # cross does. Feasible rows alone drive every table.
    refusals = [r for r in results if r.get('refinance_refused')]
    results = [r for r in results if not r.get('refinance_refused')]

    _print_refinance_basis(results)

    # Best strategy at each LTV: the first one in the order of the main ranking (#822)
    report = 'LTV exploration report'
    basis = _ranking_basis(results, report=report)
    print(f"\n  Best strategy per LTV level:")
    if basis is not None:
        print(f"  {basis}")
    score_header = '' if basis is None else f"  {'Score':>16}"
    print(f"  {'LTV':>5s}  {'Cash-out':>10s}  {'Strategy':<40s}  {'Net Benefit':>12s}  {'Total Debt':>12s}  {'TFSA':>10s}  {'RRSP':>10s}{score_header}")
    print(f"  {'-' * 100}")
    
    viewed = [Fields(r, report=report, where=f'results[{i}]')
              for i, r in enumerate(results)]
    ltvs = sorted({f.num('ltv') for f in viewed})
    for ltv in ltvs:
        ltv_rows = [r for r, f in zip(results, viewed) if f.num('ltv') == ltv]
        bf = Fields(_sort_as_family_optimize(ltv_rows, report=report)[0],
                    report=report, where=f'the best plan at {ltv:.0%}')
        cash = bf.num('cashout')
        strategy_name = bf.text('strategy')
        if bf.flag('deduct_later'):
            strategy_name += ' 📋'
        net = bf.num('net_benefit')
        debt = bf.num('total_debt')
        tfsa = bf.num('TFSA')
        rrsp = bf.num('RRSP')
        score = '' if basis is None else f"  {format_score(bf.num('objective_score')):>16}"
        # Issue #853 / DP#33: mark the rungs the household declared with ★ so the
        # declaration is a visible lens on the full curve, not a hidden filter.
        marker = ''
        declared_labels = sorted({r.get('refinance_declared_label')
                                  for r in ltv_rows if r.get('refinance_declared')})
        if declared_labels:
            marker = '  ★ ' + ', '.join(declared_labels)
        print(f"  {ltv:>4.0%}  ${cash:>9,.0f}  {strategy_name:<40s}  ${net:>10,.0f}  ${debt:>10,.0f}  ${tfsa:>9,.0f}  ${rrsp:>9,.0f}{score}{marker}")
    
    # Strategy comparison across LTVs
    print(f"\n  Strategy comparison (averaged across LTVs):")
    print(f"  {'Strategy':<40s}  {'Avg Net':>10s}  {'Max Net':>10s}")
    print(f"  {'-' * 65}")
    
    strategies = sorted({f.text('strategy') for f in viewed})
    strat_data = []
    for s in strategies:
        nets = [f.num('net_benefit') for f in viewed if f.text('strategy') == s]
        avg_net = sum(nets) / len(nets) if nets else 0.0
        max_net = max(nets) if nets else 0.0
        strat_data.append((s, avg_net, max_net))
    
    strat_data.sort(key=lambda x: x[1], reverse=True)
    for s, avg, mx in strat_data:
        label = s
        if any(r.get('deduct_later') for r in results if r.get('strategy') == s):
            label += ' 📋'
        print(f"  {label:<40s}  ${avg/1000:>8,.0f}k  ${mx/1000:>8,.0f}k")

    # Issue #891: name any declared option refused for breaching the charge
    # limit, from the SAME rows the sweep returned (DP#9) -- never a silent drop.
    _print_refinance_refusals(refusals)

    print()


def winners_by_income_scenario(results: List[Dict]) -> List[Dict]:
    """Pure logic half of the income-scenario report (issue #665): for each
    income scenario present in ``results`` (in first-seen/declaration order),
    find the winning strategy, the first one in the order of the reports (#822),
    and record whether it differs from the FIRST scenario's winner (the
    household's base/current-income case).

    Split out from ``_print_income_scenario_report`` so "does the
    recommendation change across income scenarios" is a directly testable
    fact, not something only observable by parsing printed text.

    Issue #679: each row also carries the winner's ``solvency`` summary and a
    ``ruined`` flag. This is the whole point of the feature -- a scenario the
    household CANNOT SURVIVE must not be representable in this list as merely
    a smaller number. ``ruined`` being a first-class key here (not a
    formatting decision inside the printer) is what makes
    "a ruined scenario never reports an unqualified terminal net benefit" a
    testable assertion.

    Returns one dict per scenario:
        {id, label, strategy, deduct_later, net_benefit, objective_score,
         changed_from_base, ruined, solvency}
    ``changed_from_base`` is always False for the first scenario itself.
    """
    scenario_ids = list(dict.fromkeys(r['income_scenario_id'] for r in results))
    ranked = _sort_results(results, report='income-scenario report')
    winners = []
    base_strategy = None
    for sid in scenario_ids:
        best = next(r for r in ranked if r['income_scenario_id'] == sid)
        best_fields = Fields(best, report='income-scenario report',
                             where=f'income scenario {sid}')
        strategy = best_fields.text('strategy')
        if base_strategy is None:
            base_strategy = strategy
        # DP#32: an explicit default, never `or {}` -- a row that carries no
        # solvency summary at all (an older/synthetic result) is ABSENT, and
        # absence must not be silently laundered into "solvent".
        solvency = best.get('solvency', {})
        winners.append({
            'id': sid,
            'label': best['income_scenario_label'],
            'strategy': strategy,
            'deduct_later': best_fields.flag('deduct_later'),
            'net_benefit': best_fields.num('net_benefit'),
            'objective_score': best_fields.num('objective_score'),
            'changed_from_base': strategy != base_strategy,
            'ruined': bool(solvency.get('ruined', False)),
            'solvency': solvency,
            # Issue #707: decumulation shortfall beside the solvency verdict.
            # Explicit absence test (DP#32): a row carrying no summary is
            # given an all-False one, never via `.get(k) or DEFAULT`.
            'drawdown_shortfall': (
                best['drawdown_shortfall'] if 'drawdown_shortfall' in best
                else summarize_drawdown_shortfall([])),
            'exhausted': bool(
                (best.get('drawdown_shortfall')
                 if best.get('drawdown_shortfall') is not None else {})
                .get('exhausted', False)),
            # Issue #758: runway (months-to-ruin) beside the solvency verdict.
            # Explicit absence test (DP#32): a synthetic row carrying no
            # runway is given an un-engaged one, never a falsy-coerced number.
            'runway': best['runway'] if 'runway' in best else absent_runway(),
        })
    return winners


def _print_income_scenario_report(results: List[Dict]) -> None:
    """Print the winning strategy under EACH declared income scenario, and
    flag explicitly whether the recommendation changes vs. the first
    (current-income) scenario -- issue #665: "a strategy that is optimal at
    full income and ruinous on EI is the entire point of the feature," and
    the tool must say so, not just rank silently.

    Only prints when the contract declares MORE than one income scenario --
    a household that never authored decisions.income[] gets the single
    auto-discovered "current income" scenario and this section is skipped
    (nothing to compare).

    Issue #679: a RUINED scenario's terminal figure is NOT printed as a
    dollar amount here, and neither is its score, which can be that amount
    (#822). It is replaced by ``RUIN (year N)``, because the
    entire defect this fixes is that the tool answered "what happens if I
    lose my job?" with a large, reassuring number that is only reachable on
    the assumption the job loss did not destroy the household. A household
    reading `$4.4M` concludes job loss is survivable and merely expensive.
    The ledger figure is still reported -- immediately below, explicitly
    labelled NOT ACHIEVABLE -- because suppressing it entirely would hide
    what the engine computed; the requirement is that it can never be
    mistaken for an achievable outcome (DP#32: fail loudly).
    """
    winners = winners_by_income_scenario(results)
    if len(winners) <= 1:
        return

    print(f"\n{'=' * 120}")
    print(f"  ⚖️  RECOMMENDATION BY INCOME SCENARIO (decisions.income[] -- issue #665)")
    print(f"{'=' * 120}")
    basis = _ranking_basis(results, report='income-scenario report')
    if basis is not None:
        print(f"  {basis}")
    score_header = '' if basis is None else f" {'Score':>16}"
    no_score = '' if basis is None else f" {'—':>16}"
    print(f"\n  {'Scenario':<28} {'Winning strategy':<40} {'Net Benefit':>14}{score_header}")
    print(f"  {'-' * 90}")

    base_label = winners[0]['label']
    base_strategy = winners[0]['strategy']
    for w in winners:
        strategy_name = w['strategy'] + (' 📋' if w['deduct_later'] else '')
        score = '' if basis is None else f" {format_score(w['objective_score']):>16}"
        if w['ruined']:
            ruin_year = w['solvency'].get('first_ruin_year')
            verdict = f"RUIN (yr {ruin_year})" if ruin_year else "RUIN"
            print(f"  {w['label']:<28} {strategy_name:<40} {verdict:>14}{no_score}")
            print(f"    ⛔ INSOLVENT: this household cannot fund its own obligations under "
                  f"'{w['label']}'.")
            print(f"       The ledger figure (${w['net_benefit']:,.0f}) is NOT ACHIEVABLE -- it "
                  f"assumes the shortfall never happened.")
            print(f"       See the SOLVENCY section below for the runway, the year it runs out, "
                  f"and what it was forced to sell.")
        elif not w['solvency'].get('engaged'):
            # Issue #733: a scenario whose cash-flow identity was never
            # checked (no `household_budget.annual_living_costs` declared,
            # the normal case for every existing contract, #679) must not
            # render here as an ordinary, achievable figure -- that IS the
            # defect #679 exists to kill, just reached through the row that
            # falls back to the bare number instead of through 'ruined'.
            # Marked INLINE, in the cell itself (not only 74 lines below in
            # the SOLVENCY footer, where a household reading top-to-bottom
            # never reaches it before drawing a conclusion).
            verdict = f"${w['net_benefit']:,.0f} (UNCHECKED)"
            print(f"  {w['label']:<28} {strategy_name:<40} {verdict:>22}{score}")
        else:
            print(f"  {w['label']:<28} {strategy_name:<40} ${w['net_benefit']:>12,.0f}{score}")
        if w['changed_from_base']:
            print(f"    ⚠ Recommendation CHANGES under '{w['label']}': "
                  f"{w['strategy']} (vs. '{base_label}' recommends {base_strategy})")

    print()
    _print_solvency_report(winners)
    # Issue #758: the months-to-ruin metric, right beside the solvency verdict.
    _print_runway_report(winners)


def winners_by_structure_scenario(results: List[Dict]) -> List[Dict]:
    """Pure logic half of the structure-ranking report (issue #687): the
    winning strategy for each (structure, income scenario) pair present in
    ``results``, the first one in the order of the main ranking (#822), so
    "do these structures rank differently, and does the ranking change under
    job loss" is a directly testable fact, not something only observable by
    parsing printed text (mirrors ``winners_by_income_scenario``'s split, DP#8).

    Returns one dict per (refinance option, structure, income scenario) triple
    (#845 -- two structures are only comparable at the SAME charge), in
    first-seen/declaration order:
        {structure_basis_id, structure_basis_label, structure_basis_cash_out,
         structure_basis_ltv, structure_id, structure_label,
         income_scenario_id, income_scenario_label, strategy, deduct_later,
         net_benefit, objective_score, ruined, solvency}
    """
    # Issue #845: the refinance option is part of the key. Two structures are
    # only comparable at the SAME charge, so collapsing 'advance at cash-out $0'
    # and 'advance at cash-out $480,000' into one winner would silently pick the
    # better LEVERAGE and report it as the better STRUCTURE -- the exact
    # confusion #845 exists to end. A row that carries no basis tag is the
    # pre-#845 single basis (``structure_basis_id``), so a caller that never
    # crossed anything gets byte-identical grouping.
    pairs = list(dict.fromkeys(
        (structure_basis_id(r), r['structure_id'], r['income_scenario_id'])
        for r in results))
    ranked = _sort_as_family_optimize(results, report='structure ranking')
    winners = []
    for bid, sid, iid in pairs:
        rows = [r for r in ranked
                if structure_basis_id(r) == bid
                and r['structure_id'] == sid and r['income_scenario_id'] == iid]
        best = rows[0]
        best_fields = Fields(best, report='structure ranking',
                             where=f'structure {sid} / scenario {iid}')
        # DP#32: an explicit default, never `or {}` -- see
        # winners_by_income_scenario's identical comment.
        solvency = best.get('solvency', {})
        winners.append({
            # Issue #845: the basis travels onto the winner too -- a winner
            # without the charge it won at is exactly what #845 filed.
            'structure_basis_id': bid,
            'structure_basis_label': rows[0].get('structure_basis_label'),
            'structure_basis_cash_out': rows[0].get('structure_basis_cash_out'),
            'structure_basis_ltv': rows[0].get('structure_basis_ltv'),
            'structure_id': sid,
            'structure_label': rows[0]['structure_label'],
            'income_scenario_id': iid,
            'income_scenario_label': rows[0]['income_scenario_label'],
            'strategy': best_fields.text('strategy'),
            'deduct_later': best_fields.flag('deduct_later'),
            # issue #735: which draw fraction won for THIS structure -- the
            # question "keep this structure's line undrawn, or draw it?" is
            # answered per-structure, not assumed away. A row that predates
            # #735 swept no draw, which is a real 0% (issue #483).
            'draw_fraction': best_fields.opt_num('draw_fraction', absent=0.0, reason=(
                'a structure row from before #735 swept no draw fraction, so '
                'nothing of its line was drawn -- a real 0%, not a missing one')),
            # issue #1075: the 3-tranche sweep point that won for THIS
            # structure -- the optimal {house, investment, line} split, read
            # off the row that produced it (None for a share-form structure)
            # -- and the cash-back verdict the split was scored under.
            'tranche_amounts': best.get('structure_tranche_amounts'),
            # issue #726: what that split really borrows, and from where.
            'structure_advance': best.get('structure_advance'),
            'structure_line_draw': best.get('structure_line_draw'),
            'structure_debt_moved': best.get('structure_debt_moved'),
            'structure_deductible': best.get('structure_deductible'),
            'cash_back_amount': best.get('structure_cash_back_amount'),
            'cash_back_threshold': best.get('structure_cash_back_threshold'),
            'cash_back_credited': best.get('structure_cash_back_credited'),
            'net_benefit': best_fields.num('net_benefit'),
            'objective_score': best_fields.num('objective_score'),
            'ruined': bool(solvency.get('ruined', False)),
            'solvency': solvency,
            # Issue #707: decumulation shortfall beside the solvency verdict.
            # Explicit absence test (DP#32): a row carrying no summary is
            # given an all-False one, never via `.get(k) or DEFAULT`.
            'drawdown_shortfall': (
                best['drawdown_shortfall'] if 'drawdown_shortfall' in best
                else summarize_drawdown_shortfall([])),
            'exhausted': bool(
                (best.get('drawdown_shortfall')
                 if best.get('drawdown_shortfall') is not None else {})
                .get('exhausted', False)),
            # Issue #758: runway (months-to-ruin) beside the solvency verdict,
            # so every mortgage-structure option in the ranking shows BOTH
            # numbers at once -- a structure that wins on terminal net worth
            # but halves your runway is not obviously the better structure.
            'runway': best['runway'] if 'runway' in best else absent_runway(),
        })
    return winners


def structure_ranking_by_income_scenario(winners: List[Dict]) -> Dict[str, List[Dict]]:
    """Group ``winners_by_structure_scenario``'s rows by income scenario,
    each group in the order of the main ranking (#687, #822) -- so "do
    the structures rank differently" and "does the ranking change under
    job loss" are both directly answerable from this, not just printable.

    Returns ``{income_scenario_id: [row, ...]}``, rows sorted best-first,
    in first-seen income-scenario order (dict insertion order, Python
    3.7+).

    Issue #845: give this the winners of ONE refinance option. Structures are
    only comparable at the SAME charge, and this groups by income scenario
    ALONE -- feeding it a whole cross would rank 'advance at cash-out $0'
    against 'advance at $480,000' in one table and report the better LEVERAGE
    as the better STRUCTURE. ``_print_structure_report`` splits by
    ``structure_basis_id`` before calling this, which is why it can.
    """
    by_income: Dict[str, List[Dict]] = {}
    for w in winners:
        by_income.setdefault(w['income_scenario_id'], []).append(w)
    return {iid: _sort_as_family_optimize(rows, report='structure ranking')
            for iid, rows in by_income.items()}


def structure_basis_id(row: Dict) -> str:
    """The refinance option ONE structure-ranking row was scored at (#845).

    DP#32: an explicit fallback for a row that predates the basis tags (the
    fabricated rows the pure-logic tests build, and any caller still passing
    the old shape) -- 'current_charge' is exactly what
    ``structure_refinance_bases`` calls the no-declaration basis, so the two
    producers agree on the name (DP#9).
    """
    basis_id = row.get('structure_basis_id')
    return 'current_charge' if basis_id is None else basis_id


def _print_structure_refusals(cells: Optional[List[Dict]]) -> None:
    """Name every (refinance option x structure) cell the engine REFUSED to
    score, and why (#845, DP#32/#681).

    A cell missing from the tables above is otherwise indistinguishable from
    one that was never asked for. #681's rule -- an infeasible scenario is
    recorded with the reason IN WORDS, never collapsed to silence -- applies to
    this new cross too.
    """
    if not cells:
        return
    refused = [c for c in cells if c['refusal'] is not None]
    if not refused:
        return
    print(f"\n  ⚠️  NOT SCORED — {len(refused)} (refinance option x structure) cell(s) the engine refused:")
    for c in refused:
        print(f"      • '{c['structure']['label']}' at '{c['basis']['label']}'")
        print(f"        {c['refusal']}")
    print(f"      These cells are ABSENT from the tables above — do not read their absence as a")
    print(f"      poor ranking (#845).")


def _print_structure_report(results: List[Dict], cells: Optional[List[Dict]] = None) -> None:
    """Issue #845: print ONE structure ranking PER refinance option the cross
    scored, each stating its own basis, then name every refused cell.

    Delegates each option's table to ``_print_structure_report_for_basis``
    below; a household that declared no refinance option has exactly one basis
    and sees exactly the report it saw before this fix.
    """
    for basis_id in dict.fromkeys(structure_basis_id(r) for r in results):
        _print_structure_report_for_basis(
            [r for r in results if structure_basis_id(r) == basis_id])
    _print_structure_refusals(cells)


def _print_structure_report_for_basis(results: List[Dict]) -> None:
    """Issue #687: print the mortgage-STRUCTURE ranking -- all-mortgage vs.
    readvanceable vs. mortgage+revolving-line -- PER declared income scenario
    (DP#5/DP#22: the optimizer ranks, the household chooses).

    Only prints when the contract actually declares
    ``decisions.mortgage.structure_options`` with more than one candidate
    (``scenario_discovery`` returns a single auto-discovered 'declared'
    identity option otherwise) -- a household that never asked this
    question sees nothing extra, same gating discipline as
    ``_print_income_scenario_report``.

    Issue #1075 exception: a single tranches-declared structure still prints
    -- its ranking has one row per income scenario, but the OPTIMAL
    3-TRANCHE SPLIT block below is the deliverable (the optimizer GENERATED
    the amounts), so a tranche sweep must not be silenced by the
    one-candidate gate.

    Issue #733's fix applies here too (DP#32): a row whose scenario was
    never solvency-checked is marked ``(UNCHECKED)`` inline, and a ruined
    row prints ``RUIN (yr N)``, never a bare achievable-looking figure --
    a NEW ranking surface must not reintroduce the defect #733 just closed
    on the income-scenario table.
    """
    winners = winners_by_structure_scenario(results)
    structure_ids = list(dict.fromkeys(w['structure_id'] for w in winners))
    has_tranche_rows = any(w.get('tranche_amounts') for w in winners)
    if len(structure_ids) <= 1 and not has_tranche_rows:
        return

    ranking = structure_ranking_by_income_scenario(winners)
    income_ids = list(dict.fromkeys(w['income_scenario_id'] for w in winners))

    print(f"\n{'=' * 120}")
    print(f"  🏗️  MORTGAGE STRUCTURE RANKING (decisions.mortgage.structure_options -- issue #687)")
    print(f"{'=' * 120}")
    _print_structure_deductibility_caveat()

    # Issue #845: state the leverage this ranking was computed at, BEFORE the
    # table -- the structural choice (line vs no line) is irreversible on notary
    # day, and a reader must not mistake this ranking's basis for the LTV
    # sweep's. The two tables answer different questions at different leverage.
    basis_ltvs = {r.get('structure_basis_ltv') for r in results
                  if r.get('structure_basis_ltv') is not None}
    # DP#32: explicit absence-testing. A cash-out of exactly 0 is a REAL basis
    # (the household's current charge, or a declared no-cash-out option), not
    # an unset one -- `or 0` would make the two indistinguishable.
    basis_cash_outs = {r.get('structure_basis_cash_out') for r in results
                       if r.get('structure_basis_cash_out') is not None}
    basis_cash_out = max(basis_cash_outs) if basis_cash_outs else 0.0
    basis_labels = [r.get('structure_basis_label') for r in results
                    if r.get('structure_basis_label') is not None]
    if basis_ltvs and basis_cash_out <= 0:
        basis_ltv = max(basis_ltvs)
        print(f"\n  📍 BASIS: computed at CASH-OUT $0 — your current leverage "
              f"(LTV {basis_ltv:.1%}). NO cash-out sweep.")
        if basis_labels:
            print(f"      Refinance option: '{basis_labels[0]}' "
                  f"(decisions.mortgage.refinance_options).")
        if has_tranche_rows:
            print(f"      A split in tranches can borrow more than you owe today. The winning split's")
            print(f"      borrowing is printed below. If the LTV EXPLORATION above")
        else:
            print(f"      These structures are ranked as SPLITS of the charge you already carry, so the")
            print(f"      comparison isolates structure from leverage. If the LTV EXPLORATION above")
        print(f"      recommends a different LTV, these structures were NOT ranked at that leverage")
        print(f"      — do not read the two tables as one plan (#845).")
    elif basis_ltvs:
        # Issue #845/#849: a REAL cash-out basis. The reader must not mistake
        # this for the LTV sweep's table (which ranks STRATEGIES across
        # leverage) -- this one ranks STRUCTURES at ONE fixed charge.
        basis_ltv = max(basis_ltvs)
        print(f"\n  ✅ BASIS: your declared refinance option "
              f"'{basis_labels[0] if basis_labels else '?'}' — "
              f"CASH-OUT ${basis_cash_out:,.0f} (LTV {basis_ltv:.1%}).")
        print(f"      Every structure below is scored at the charge this option leaves you (#845).")
        print(f"      This is NOT the LTV-sweep basis: that table ranks STRATEGIES across cash-out")
        print(f"      levels; this one ranks STRUCTURES at ONE fixed charge.")
        if has_tranche_rows:
            print(f"      A split in tranches can borrow more than this option, up to that charge, so the")
            print(f"      plans below can owe different amounts. The winning split's borrowing is printed below.")
        if any(r.get('structure_tranche_amounts') is None for r in results):
            print(f"      ⚖️  ADVANCE vs LINE (#849): at this fixed charge, the structure's")
            print(f"          revolving_share IS the tap — 0% takes the whole ${basis_cash_out:,.0f} surplus as an")
            print(f"          amortizing mortgage advance; a share large enough to hold it draws the whole")
            print(f"          surplus from the revolving line instead; in between splits it, line first.")

    # DP#32 / model_fidelity (#585): issue #735 FIXED the approximation this
    # block used to warn about (a revolving line used to be drawn in full,
    # unconditionally, at year 0 -- `lump_sum = margin_available +
    # cash_out`). Now each structure that carves out a line is evaluated at
    # SEVERAL draw fractions (0%/25%/50%/100% of that structure's own
    # margin_available -- scenario_discovery._discover_draw_fraction_options)
    # and the winning row below already reflects the best one FOUND, so a
    # structure carrying an undrawn line is no longer scored as though it
    # had been spent. Still disclosed here (DP#32: the reader should not
    # have to infer this from a column header) -- the DRAWN FRACTION each
    # winning row actually assumed is what makes the row's real leverage
    # legible, not something to take on faith.
    # DP#32: explicit absence-testing, never `x or 0` -- a structure with a
    # declared share of exactly 0.0 is a REAL declaration (structure A), not
    # an unset one, and the two must stay distinguishable.
    shares = [r.get('structure_revolving_share') for r in results]
    # Issue #1075: a tranches-declared structure's drawn/undrawn question is
    # answered by ITS OWN line amount and the cash-out sourcing -- the #735
    # draw-fraction ladder is pinned to [0.0] for it (see
    # explore('mortgage_structure', ...)), so the share-form disclosures
    # below would describe a sweep that did not happen (DP#32). Print the
    # tranche-specific disclosure instead.
    has_tranche_rows = any(r.get('structure_tranche_amounts') for r in results)
    if has_tranche_rows:
        if basis_cash_out > 0:
            print(f"\n  ℹ️  HOW THE REVOLVING SEGMENT IS MODELLED at this cash-out (#1075):")
            print(f"      You owe at least your old debt plus the ${basis_cash_out:,.0f} cash-out. The line lends what")
            print(f"      the house and investment tranches don't cover, and the rest of its room stays UNDRAWN")
            print(f"      standby liquidity. The line is NOT also swept at #735 draw fractions.")
        else:
            print(f"\n  ℹ️  HOW THE REVOLVING SEGMENT IS MODELLED (#1075):")
            print(f"      The line AMOUNT is the swept variable -- each sweep point carries its own")
            print(f"      line, and the winning row's split is printed below. The #735 draw-")
            print(f"      fraction ladder is pinned to undrawn: at cash-out $0 the line only takes over")
            print(f"      the debt that a smaller mortgage leaves uncovered. The rest is standby")
            print(f"      liquidity, and drawing it is a separate decision this ranking does not")
            print(f"      make for the tranched form.")
    elif any(s is not None and s > 0 for s in shares) and basis_cash_out > 0:
        # Issue #845/#849: on a cash-out basis the draw is NOT swept -- it is
        # IMPLIED by the sourcing split (explore('mortgage_structure', ...)
        # pins draw_fraction to 0.0; apply_sourcing_overlay already booked
        # min(cash_out, revolving) as the line's part of it). Printing
        # #735's "evaluated at several draw fractions" here would describe a
        # sweep that did not happen (DP#32).
        print(f"\n  ℹ️  HOW THE REVOLVING SEGMENT IS MODELLED at this cash-out (#845/#849):")
        print(f"      The line's draw is NOT swept here — it is IMPLIED by the sourcing split. Each")
        print(f"      structure draws min(cash-out, its revolving segment) of the "
              f"${basis_cash_out:,.0f} surplus")
        print(f"      from the line and takes the remainder as a mortgage advance; any room left over")
        print(f"      stays UNDRAWN standby liquidity. Total borrowed is identical across structures,")
        print(f"      so what the ranking below measures is the SOURCE, not the amount.")
    elif any(s is not None and s > 0 for s in shares):
        print(f"\n  ℹ️  HOW THE REVOLVING SEGMENT IS MODELLED (issue #735):")
        print(f"      A structure that carves out a line is evaluated at SEVERAL draw fractions "
              f"of that line")
        print(f"      (0%/25%/50%/100% of ITS OWN margin_available) -- the winning row below is "
              f"the best one")
        print(f"      found, and shows its own drawn fraction inline. A 0% row means the line "
              f"won UNDRAWN:")
        print(f"      standby liquidity, not leverage.")

    base_income_id = income_ids[0]
    base_winning_structure = ranking[base_income_id][0]['structure_id']
    base_winning_label = ranking[base_income_id][0]['structure_label']
    base_income_label = ranking[base_income_id][0]['income_scenario_label']

    # issue #735: which structure_ids actually carry a revolving segment at
    # all -- only those get a "(draw N%)" annotation; a line-free structure
    # (e.g. structure A) would otherwise show a meaningless "draw 0%" on
    # every one of its own rows.
    #
    # Issue #845: NOT on a cash-out basis. There the draw_fraction is pinned to
    # 0.0 because the draw is IMPLIED by the sourcing split -- so a literal
    # "(draw 0%)" would tell the reader the line won UNDRAWN, when
    # apply_sourcing_overlay in fact drew min(cash_out, revolving) of it. The
    # exact opposite of the truth, in the column meant to make the row's real
    # leverage legible. The disclosure block above says what happened instead.
    structures_with_a_line = set() if basis_cash_out > 0 else {
        r['structure_id'] for r in results
        # Issue #1075: a tranches-declared row's "(draw N%)" annotation would
        # be the #735 sweep's marker, but the fraction is pinned to [0.0] for
        # the tranched form -- its line status is carried by its own amounts,
        # not by a fraction it never swept.
        if (r.get('structure_revolving_share') not in (None, 0.0)
            or r.get('structure_readvanceable'))
        and not r.get('structure_tranche_amounts')
    }

    basis = _ranking_basis(results, report='structure ranking')
    if basis is not None:
        print(f"\n  {basis}")
    score_header = '' if basis is None else f" {'Score':>16}"
    no_score = '' if basis is None else f" {'—':>16}"

    for iid in income_ids:
        rows = ranking[iid]
        label = rows[0]['income_scenario_label']
        print(f"\n  Under '{label}':")
        # Issue #758: runway sits BESIDE net benefit for every structure --
        # a structure that wins on terminal net worth but halves your runway
        # is not obviously the better structure, and the household must see
        # both numbers at once (the comparison that matters before a notary).
        print(f"  {'#':<3} {'Structure':<48} {'Strategy':<20} {'Net Benefit':>14} {'Runway':>22}{score_header}")
        print(f"  {'-' * 110}")
        for i, w in enumerate(rows):
            strategy_name = w['strategy'] + (' 📋' if w['deduct_later'] else '')
            if w['structure_id'] in structures_with_a_line:
                strategy_name += f" (draw {w['draw_fraction']:.0%})"
            runway_txt = _format_runway_inline(w.get('runway', {}))
            score = '' if basis is None else f" {format_score(w['objective_score']):>16}"
            if w['ruined']:
                ruin_year = w['solvency'].get('first_ruin_year')
                verdict = f"RUIN (yr {ruin_year})" if ruin_year else "RUIN"
                print(f"  {i+1:<3} {w['structure_label']:<48} {strategy_name:<20} {verdict:>14} {runway_txt:>22}{no_score}")
            elif not w['solvency'].get('engaged'):
                verdict = f"${w['net_benefit']:,.0f} (UNCHECKED)"
                print(f"  {i+1:<3} {w['structure_label']:<48} {strategy_name:<20} {verdict:>20} {runway_txt:>22}{score}")
            else:
                print(f"  {i+1:<3} {w['structure_label']:<48} {strategy_name:<20} ${w['net_benefit']:>13,.0f} {runway_txt:>22}{score}")
        # Issue #625: why a row is UNCHECKED, or why its ruin is only a limit.
        # A reason can quote its own structure's shortfall, so it names it.
        reasons: Dict[str, List[str]] = {}
        for w in rows:
            reason = w['solvency'].get('unchecked_reason')
            if reason:
                labels = reasons.setdefault(reason, [])
                if w['structure_label'] not in labels:
                    labels.append(w['structure_label'])
        for reason, labels in reasons.items():
            print(f"    Some costs were not checked for {', '.join(labels)} -- {reason}")

        winning_structure = rows[0]['structure_id']
        if iid != base_income_id and winning_structure != base_winning_structure:
            print(f"    ⚠ Best STRUCTURE changes under '{label}': "
                  f"'{rows[0]['structure_label']}' wins here (vs. '{base_winning_label}' "
                  f"under '{base_income_label}')")

    # Issue #1075: the OPTIMAL 3-tranche split -- the whole point of a
    # tranches-declared structure is that the optimizer GENERATES the amounts
    # (house / deductible investment / line) rather than the household fixing
    # them. Read off the winning rows' OWN ``tranche_amounts`` (DP#9: the
    # printed split is the very split the printed net benefit was scored at),
    # and what the split really borrows, from the mortgage and from the line, is
    # stated beside it (#726).
    tranche_rows = [w for w in winners if w.get('tranche_amounts')]
    if tranche_rows:
        print(f"\n  🧱  OPTIMAL 3-TRANCHE SPLIT (structure_options.tranches -- issue #1075):")
        for w in tranche_rows:
            a = w['tranche_amounts']
            total = a['house'] + a['investment'] + a['line']
            print(f"      • '{w['structure_label']}' under '{w['income_scenario_label']}':")
            print(f"          house ${a['house']:,.0f}  +  investment ${a['investment']:,.0f}"
                  f"  +  line ${a['line']:,.0f}  =  ${total:,.0f} charge")
            print(f"          interest is deductible on ${w['structure_deductible']:,.0f} of the investment tranche")
            amount = f"net benefit ${w['net_benefit']:,.0f}"
            if w['ruined']:   # the table above shows no amount for it either (#822)
                ruin_year = w['solvency'].get('first_ruin_year')
                amount = (f"RUIN (yr {ruin_year}): " if ruin_year else "RUIN: ") + (
                    f"its {amount} is NOT ACHIEVABLE")
            print(f"          {amount} (strategy {w['strategy']})")
            # Issue #1075 (optimizer half): state the cash-back verdict the
            # winning split was scored under -- credited (house >= the
            # threshold) or FORGONE (house below it, the trade-off this
            # sweep exists to price). Only a CONDITIONAL cash-back prints
            # anything (``cash_back_amount`` is carried only when the
            # declared origination inflow is conditional): a household with
            # no such declaration sees the exact pre-#1075 report.
            if w.get('cash_back_amount') is not None:
                thresh = w.get('cash_back_threshold')
                if w.get('cash_back_credited'):
                    verdict = (f"cash-back ${w['cash_back_amount']:,.0f} CREDITED "
                               f"(house ${a['house']:,.0f} >= the "
                               f"${thresh:,.0f} threshold)")
                else:
                    verdict = (f"cash-back ${w['cash_back_amount']:,.0f} FORGONE "
                               f"(house ${a['house']:,.0f} below the "
                               f"${thresh:,.0f} threshold)")
                print(f"          {verdict}")
            advance, line_draw = w['structure_advance'], w['structure_line_draw']
            if advance + line_draw > 0:
                print(f"          cash-out sourcing (#849): ${advance:,.0f} as a mortgage advance,"
                      f" ${line_draw:,.0f} drawn from the line")
            if w['structure_debt_moved'] >= 1:
                print(f"          ${w['structure_debt_moved']:,.0f} of old debt moves from the mortgage to the line"
                      f" (not deductible)")
            if abs(advance + line_draw - basis_cash_out) >= 1:
                print(f"          this split really borrows ${advance + line_draw:,.0f}, and "
                      f"the refinance option ${basis_cash_out:,.0f} (#726)")
    print()


# Human labels for the waterfall's source names (liquidation_waterfall's
# LiquidationSource.name). DP#2-adjacent: presentation text, not a rule.
_LIQUIDATION_SOURCE_LABELS = {
    'emergency_reserve': 'Emergency reserve (cash sleeve)',
    'revolving_credit': 'Revolving credit facility',
    'non_reg': 'Non-registered (taxable sale)',
    'tfsa': 'TFSA',
    'registered': 'RRSP/RRIF (fully taxable)',
}


def winners_by_property_funding(results: List[Dict]) -> List[Dict]:
    """Pure logic half of the funding ranking report (issue #1011): for each
    funding candidate present in ``results`` (in first-seen/declaration
    order), find the winning strategy and record it.

    Split out from ``_print_property_funding_report`` so "which funding does
    the objective prefer" is a directly testable fact, not something only
    observable by parsing printed text -- the same split
    ``winners_by_structure_scenario`` makes for #687.

    Returns one dict per funding candidate:
        {id, label, strategy, net_benefit, objective_score}
    The winner is the first plan in the order of the main ranking (#822), so what
    a plan leaves unpaid counts first, and ``decisions.objective`` reorders the
    funding ranking exactly as it reorders the headline (DP#22).
    """
    ranked = _sort_as_family_optimize(results, report='property-funding ranking')
    seen = list(dict.fromkeys(r['property_funding_id'] for r in ranked))
    winners = []
    for fid in seen:
        rows = [r for r in ranked if r['property_funding_id'] == fid]
        best_fields = Fields(rows[0], report='property-funding ranking',
                             where=f'funding {fid}')
        winners.append({
            'id': fid,
            'label': rows[0]['property_funding_label'],
            'strategy': best_fields.text('strategy'),
            'net_benefit': best_fields.num('net_benefit'),
            'objective_score': best_fields.num('objective_score'),
        })
    return winners


def _print_property_funding_report(results: List[Dict]) -> None:
    """Issue #1011: print the property-purchase FUNDING ranking -- one row per
    declared funding candidate, ranked by the active objective, naming the
    winning strategy each funding produces. Ordered by the objective, but plans
    that run short come after the others, and plans with known unpaid bills come
    last, the smallest total first (DP#22: the optimizer ranks, the user reads
    the winner)."""
    winners = winners_by_property_funding(results)
    if not winners:
        return
    obj_name = _objective_name_for_results(results) or 'max_net_benefit'
    print(f"\n  🏠  PROPERTY FUNDING RANKING (purchase.funding_options -- issue #1011)")
    print(f"      objective: {obj_name}")
    scored = _ranking_basis(results, report='property-funding ranking') is not None
    score_header = f" {'Score':>16}" if scored else ''
    print(f"\n  {'#':<3} {'Funding':<36} {'Strategy':<30} {'Net':>9}{score_header}")
    print(f"  {'-'*82}")
    for i, w in enumerate(winners):
        score = f" {format_score(w['objective_score']):>16}" if scored else ''
        print(f"  {i+1:<3} {w['label']:<36} {w['strategy']:<30} "
              f"${w['net_benefit']/1000:>7.0f}k{score}")
    print(f"\n  Ordered by the objective, but plans that run short come after the others, and plans")
    print(f"  with known unpaid bills come last, the smallest total first. Each funding method is")
    print(f"  a real re-optimisation, not a restated input (DP#22).")


def winners_by_borrow_to_invest(results: List[Dict]) -> List[Dict]:
    """Pure logic half of the borrow-to-invest ranking report (issue #1036):
    for each amount rung present in ``results`` (in SCORE order -- best first,
    because ``explore('borrow_to_invest', ...)`` sorts by objective before
    ``dict.fromkeys``; the no-draw baseline is NOT necessarily row 1, it is the
    frame of reference ranked on its merits, DP#33), find the winning strategy
    and record it. Split out from ``_print_borrow_to_invest_report`` so 'which
    draw amount does the objective prefer' is a directly testable fact, not
    something only observable by parsing printed text (mirrors
    ``winners_by_property_funding``).

    Returns one dict per amount rung:
        {id, label, amount, strategy, net_benefit, objective_score}
    The winner is the first plan in the order of the main ranking (#822), so what
    a plan leaves unpaid counts first, and ``decisions.objective`` reorders the
    borrow-to-invest ranking exactly as it reorders the headline (DP#22).
    """
    ranked = _sort_as_family_optimize(results, report='borrow-to-invest ranking')
    seen = list(dict.fromkeys(r['borrow_to_invest_id'] for r in ranked))
    winners = []
    for bid in seen:
        rows = [r for r in ranked if r['borrow_to_invest_id'] == bid]
        best_fields = Fields(rows[0], report='borrow-to-invest ranking',
                             where=f'draw {bid}')
        winners.append({
            'id': bid,
            'label': rows[0]['borrow_to_invest_label'],
            'amount': rows[0]['borrow_to_invest_amount'],
            'strategy': best_fields.text('strategy'),
            'net_benefit': best_fields.num('net_benefit'),
            'objective_score': best_fields.num('objective_score'),
        })
    return winners


def _print_borrow_to_invest_report(results: List[Dict]) -> None:
    """Issue #1036: print the borrow-to-invest ranking -- one row per amount
    rung in SCORE order (best first; the no-draw baseline is ranked on its
    merits, not pinned to row 1, DP#33), naming the winning strategy each
    rung produces. Ordered by the objective, but plans that run short come after
    the others, and plans with known unpaid bills come last, the smallest total
    first (DP#22: the optimizer ranks, the user reads the winner).

    D9: the numeric column shown is the RESOLVED objective's score
    (``objective_score`` -- the value that drove the order), not ``net_benefit``.
    Under ``min_after_tax_estate`` the score is the negated after-tax estate
    and ``net_benefit`` decreases monotonically down the ranking, so showing
    ``net_benefit`` would contradict the order; showing the score makes the
    table self-consistent. Under ``max_net_benefit`` the two are equal."""
    winners = winners_by_borrow_to_invest(results)
    if not winners:
        return
    obj_name = _objective_name_for_results(results) or 'max_net_benefit'
    print(f"\n  🏦  BORROW-TO-INVEST RANKING (decisions.borrow_to_invest -- issue #1036)")
    print(f"      objective: {obj_name}")
    print(f"\n  {'#':<3} {'Draw':<36} {'Amount':>10} {'Strategy':<28} {'Score':>12}")
    print(f"  {'-'*92}")
    for i, w in enumerate(winners):
        amt = f"${w['amount']/1000:.0f}k" if w['amount'] else '—'
        print(f"  {i+1:<3} {w['label']:<36} {amt:>10} {w['strategy']:<28} "
              f"{w['objective_score']:>12,.0f}")
    print(f"\n  Ordered by the objective, but plans that run short come after the others, and plans")
    print(f"  with known unpaid bills come last, the smallest total first. The no-draw baseline (—) is the")
    print(f"  frame of reference every draw is read against (DP#33); each draw")
    print(f"  amount is a real re-optimisation, not a restated input (DP#22).")


def _deduction_schedule_lines(results: List[Dict]) -> List[str]:
    """Issue #488: the best RRSP deduction schedule of the #1 scenario, as the
    text lines every surface prints (one spelling, DP#9). ``[]`` when the
    household declared no one-off RRSP contribution (the row carries no
    ``deduction_schedule`` key)."""
    from deduction_schedule import render_deduction_schedule
    ranked = _sort_results(results)
    if not ranked or 'deduction_schedule' not in ranked[0]:
        return []
    label = ranked[0].get('label', ranked[0].get('strategy', '?'))
    lines = render_deduction_schedule(ranked[0]['deduction_schedule'])
    return [lines[0], f"  (#1 scenario: {label})"] + lines[1:]


def _print_deduction_schedule_report(results: List[Dict]) -> None:
    """Issue #488: print the best deduction schedule on the CLI."""
    lines = _deduction_schedule_lines(results)
    if lines:
        print()
        for line in lines:
            print(line)


def _print_decumulation_shortfall_report(results: List[Dict], cfg: Dict) -> None:
    """Issue #707's console deliverable: a plan that runs out of money before
    the horizon is surfaced as a FIRST-CLASS output, not a confident terminal
    number.

    "The money runs out in year N, $G short of the net spending target" --
    that is the answer to "can I retire on this?", and the terminal
    net-benefit figure is not. Mirrors ``_print_solvency_report`` (#679):
    the two shortfalls are distinct (solvency = the cash-flow identity
    against declared ``household_budget.annual_living_costs``; this = the
    retirement drawdown against ``retirement.spending_target``), and a run
    may hit either, both, or neither.

    The caveat text itself is the single registered ``decumulation_shortfall``
    Approximation in model_fidelity.py -- this function renders THAT
    definition (so the console and the TXT/JSON/HTML reports say the same
    thing, one spelling, DP#9), then adds a per-scenario table the reports
    already carry as data.

    Skipped with a loud DP#32 notice when no scenario ever engaged the
    drawdown (no member retired within the horizon, or no spending_target):
    "0 shortfall years" for a run that never checked is the most dangerous
    thing this section could print.
    """
    engaged = [r for r in results
               if shortfall_of(r) is not None
               and shortfall_of(r).get('engaged')]
    if not engaged:
        print(f"  ℹ️  DECUMULATION NOT CHECKED -- no member retires within the "
              f"horizon or no retirement.spending_target was declared, so the "
              f"drawdown shortfall (issue #707) could not be evaluated. This is "
              f"NOT a finding of safety: the household has not been checked, not "
              f"cleared.")
        print()
        return

    exhausted = [r for r in engaged if r['drawdown_shortfall'].get('exhausted')]
    # Render the registered caveat's own summary + findings (one spelling).
    active = {a.id: a for a in model_fidelity.active_approximations(
        cfg, _objective_name_for_results(results))}
    approx = active.get('decumulation_shortfall')

    print(f"{'=' * 120}")
    print(f"  📉  DECUMULATION SHORTFALL (issue #707) -- did the money last?")
    print(f"{'=' * 120}")
    if not exhausted:
        print(f"  ✅ No shortfall: every scenario that drew down met its net "
              f"spending target from its own assets through the horizon.")
        print()
        return

    if approx is not None:
        print(f"\n  ⛔ {approx.summary}")
        ctx = model_fidelity.FidelityContext(cfg=cfg, objective_name=_objective_name_for_results(results))
        for finding in approx.findings_for(ctx):
            print(f"     {finding}")

    print(f"\n  {'Scenario':<40} {'1st shortfall':>15} {'Gap $':>12} "
          f"{'Shortfall yrs':>15} {'Total unmet $':>15}")
    print(f"  {'-' * 100}")
    for r in engaged:
        s = r['drawdown_shortfall']
        # Explicit absence test (DP#32): not `r.get('strategy') or ...`.
        label = r.get('strategy')
        if label is None:
            label = r.get('label')
        if label is None:
            label = '?'
        label = label[:39]
        if s.get('exhausted'):
            yr = s.get('first_shortfall_year')
            yr_txt = f"year {yr}" if yr else "?"
            gap = Fields(s, report='decumulation shortfall report',
                         where=f'shortfall of {label}')
            print(f"  {label:<40} {yr_txt:>15} ${gap.num('first_shortfall_gap'):>11,.0f} "
                  f"{int(gap.num('shortfall_years')):>15} ${gap.num('total_unmet'):>14,.0f}")
    print()


def _objective_name_for_results(results: List[Dict]) -> Optional[str]:
    """The objective the ranked results were scored on, for the model_fidelity
    caveat's objective-sensitive predicates (issue #585).

    Every row of a run carries the run's one ``objective_name``, so the first one
    names it.
    """
    if not results:
        return None
    # Explicit: `.get()` already returns None when absent; no `or None`
    # (DP#32 -- a present falsy objective name would be clobbered by `or`).
    return results[0].get('objective_name')


def _print_solvency_report(winners: List[Dict]) -> None:
    """Issue #679's actual deliverable: solvency as a FIRST-CLASS output.

    "Months of runway, the year the money runs out, and what the household
    was forced to sell" -- these three facts ARE the answer to the job-loss
    question. The terminal net-benefit figure is not; it is the number the
    household reads when nobody tells it the truth.

    Skipped entirely (with a loud DP#32 notice) when no scenario has a verdict,
    because a household whose living costs are unknown and that is not ruined by
    its other bills has not been found SAFE (issue #625) -- it has not been
    CHECKED, and printing "0 shortfalls" for it would be the
    single most dangerous thing this report could say.
    """
    engaged = [w for w in winners if w['solvency'].get('engaged')]
    if not engaged:
        print(f"  ℹ️  SOLVENCY NOT CHECKED -- {_unchecked_reasons(winners, 'solvency', 'unchecked_reason')}")
        print(f"      This is NOT a finding of solvency.")
        print()
        return

    print(f"{'=' * 120}")
    print(f"  🩺  SOLVENCY BY INCOME SCENARIO (issue #679) -- can the household actually "
          f"fund its obligations?")
    print(f"{'=' * 120}")
    print(f"\n  {'Scenario':<28} {'Runway':>10} {'1st shortfall':>15} {'Ruin':>10} "
          f"{'Forced-sale tax':>17} {'Realised loss':>15}")
    print(f"  {'-' * 100}")

    for w in engaged:
        s = w['solvency']
        verdict = Fields(s, report='solvency report', where=f"scenario {w['label']}")
        runway = f"{verdict.num('runway_months_at_start'):.1f} mo"
        first = s.get('first_shortfall_year')
        first_txt = f"year {first}" if first else "none"
        ruin_year = s.get('first_ruin_year')
        ruin_txt = f"year {ruin_year}" if ruin_year else "no"
        tax = verdict.num('forced_liquidation_tax')
        loss = verdict.num('forced_liquidation_realized_loss')
        print(f"  {w['label']:<28} {runway:>10} {first_txt:>15} {ruin_txt:>10} "
              f"${tax:>16,.0f} ${loss:>14,.0f}")
    for note in _unchecked_notes(winners, 'solvency', 'unchecked_reason'):
        print(f"  {note}")

    for w in engaged:
        s = w['solvency']
        verdict = Fields(s, report='solvency report', where=f"scenario {w['label']}")
        if not s.get('first_shortfall_year'):
            continue
        print(f"\n  ── '{w['label']}' -- what the household was FORCED TO SELL ──")
        print(f"     Shortfall years: {int(verdict.num('shortfall_years'))}"
              f"   |   Declared reserve at start: "
              f"{verdict.num('runway_months_at_start'):.1f} months of essential outflows")
        by_source = s.get('forced_liquidation_gross_by_source', {})
        if by_source:
            # Printed in WATERFALL ORDER (the order actually drawn), because the
            # order and its cost are the answer the household needs -- not an
            # alphabetical list.
            for src in ('emergency_reserve', 'revolving_credit', 'non_reg', 'tfsa', 'registered'):
                if src in by_source and by_source[src] > 0:
                    label = _LIQUIDATION_SOURCE_LABELS.get(src, src)
                    print(f"       {label:<36} ${by_source[src]:>14,.0f} (gross drawn)")
        else:
            print(f"       (nothing left to sell -- every source was already empty)")
        if verdict.num('uncovered_shortfall') > 0:
            print(f"     ⛔ UNCOVERED SHORTFALL: ${verdict.num('uncovered_shortfall'):,.0f} -- the waterfall "
                  f"exhausted EVERY source and the household is still short.")
        if s.get('credit_facility_unrepresentable'):
            # Issue #689. An honest understatement beats a silent one.
            print(f"     ⚠️  RESILIENCE UNDERSTATED (issue #689): the waterfall's second step -- a "
                  f"revolving, unsecured credit")
            print(f"        facility (a line of credit) -- CANNOT be declared in the input contract "
                  f"today, so it was drawn as $0.")
            print(f"        A household that HOLDS such a facility is more resilient than this "
                  f"report shows. The HELOC margin is")
            print(f"        deliberately NOT substituted: a HELOC is SECURED against the same "
                  f"charge as the mortgage (#664/#681),")
            print(f"        and spending investment-loan room as an emergency line would model a "
                  f"different product.")
    print()


def _print_runway_report(winners: List[Dict]) -> None:
    """Issue #758's console deliverable: months-to-ruin as a FIRST-CLASS
    output, beside the solvency verdict.

    "You have N months if the shock lands now" -- that is the number a
    household wants before signing a mortgage, and the bracket + the
    interpolation label travel with it so a year-granular engine never
    prints a false-precision month. Mirrors ``_print_solvency_report`` /
    ``_print_decumulation_shortfall_report``: the facts are DATA on the
    ranking row (``runway``), this only renders them.

    Skipped with a loud DP#32 notice when no scenario engaged the cash-flow
    identity -- "UNCHECKED" for every row is the only honest thing to say.
    """
    # A row carrying no `runway` (an older/synthetic winner) is ABSENT, not
    # an un-engaged one -- guard with `in`, never truthiness (DP#32).
    with_runway = [w for w in winners if 'runway' in w and w['runway'].get('engaged')]
    if not with_runway:
        print(f"  ℹ️  RUNWAY NOT CHECKED (issue #758) -- "
              f"{_unchecked_reasons(winners, 'runway', 'unengaged_reason')}")
        print(f"      This is NOT a finding of safety: the household has not been "
              f"checked, not cleared.")
        print()
        return

    print(f"{'=' * 120}")
    print(f"  🛟  RUNWAY — months to insolvency after the income shock (issue #758)")
    print(f"{'=' * 120}")
    print(f"  The headline is a LABELLED interpolation inside an honest bracket")
    print(f"  (the engine steps in years; ~N mo is a point estimate, [lo–hi] is the")
    print(f"  structural range). '>=N mo (survives)' = the cushion outlasts the horizon.")
    print(f"\n  {'Scenario':<28} {'Runway':>22} {'Stress begins':>16} {'Caveats':<40}")
    print(f"  {'-' * 110}")
    for w in with_runway:
        rw = w['runway']
        runway_txt = _format_runway_inline(rw)
        stress = rw.get('stress_begins_months')
        stress_txt = f"~{stress:.0f} mo" if stress is not None else "—"
        caveats = []
        if rw.get('relies_on_credit_facility'):
            caveats.append("leans on credit line")
        if rw.get('drew_registered'):
            caveats.append("drew RRSP (taxed at low yr-rate)")
        caveat_txt = "; ".join(caveats) if caveats else "—"
        print(f"  {w['label']:<28} {runway_txt:>22} {stress_txt:>16}   {caveat_txt:<40}")
    print(f"\n  Interpolation method: linear within the ruin year (uniform monthly")
    print(f"  burn); the fraction is the #679 waterfall's own covered/shortfall.")
    notes = _unchecked_notes(winners, 'runway', 'unengaged_reason')
    for note in notes:
        print(f"  {note}")
    caveat = _rigid_spend_caveat(with_runway, notes)
    if caveat:
        print(f"  {caveat}: all spend treated as rigid (no")
        print(f"  discretionary/non-discretionary split exists in the contract yet) and")
        print(f"  contributions are counted as committed -- a household in real distress")
        print(f"  stops both, so the true runway is longer. See the model-fidelity section.")
    print()
