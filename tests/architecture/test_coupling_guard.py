"""RULE_ORDER coupling guard: a rule that writes ``ws.<field>`` must run before
every rule that reads that field, or the consumer silently reads stale
(default) data -- DP#32 in the ordering dimension.

## The failure this prevents

When ``RULE_ORDER`` is reordered, a producer rule can end up after its
consumer.  The consumer then reads the field's *default* (0.0 / False /
[]), not the value the producer wrote -- and the run completes, green,
printing a confident wrong number.  ~3,900 tests missed #575-#580 for the
same reason: they assert terminal scalars, not the internal producer-consumer
seams that feed them.

Concrete example: ``management_fee`` (pos 20) writes ``ws.management_fee``;
``solvency`` (pos 31) reads it.  If ``management_fee`` is moved to 35,
``solvency`` reads 0.0 and the household's solvency check runs without the
real fee -- the optimizer cheerfully ranks a strategy that silently dropped
its cash-outflow against one that included it.

## What the scan proves

``repo_scan.find_ws_field_accesses()`` walks every ``rules_*.py`` file, finds
each ``@rule("name")`` definition, resolves its transitive same-file callees
(so a ``ws.<field>`` access buried inside a helper is attributed to the RULE
that calls it, not the helper), and records every ``ws.<field>`` read and
write per rule.  ``AugAssign`` (``ws.field += x``) counts as both read and
write -- the rule loads the old value and stores the sum.

## The ordering check

For each field touched by **more than one rule** (a cross-rule seam), the
guard asserts the producer precedes the consumer in ``RULE_ORDER``:

- **Single-rule-writer fields** (the common case, e.g. ``management_fee``):
  the writer must precede *every* pure consumer (a rule that reads the
  field but does not also write it).  Any reordering of the writer past any
  reader is a violation.

- **Multi-rule-writer fields** (e.g. ``new_nonreg_bal``, written by 9 rules):
  the *first* writer in ``RULE_ORDER`` must precede the *last* pure consumer.
  A multi-writer field is fed incrementally (each writer AugAssigns += its
  slice); the consumer reads the *latest* preceding writer, so any writer
  appearing before any consumer is sufficient.  The first-writer /
  last-reader check is the strongest sound test that avoids false positives on
  legitimate multi-writer incremental feeds.
"""

from __future__ import annotations

import os
import sys
from collections import defaultdict
from dataclasses import dataclass

import pytest

# Add the repo root so `import simulation_rules` resolves.  The root conftest.py
# covers this under pytest; the explicit insert covers direct execution / IDE too.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import repo_scan  # noqa: E402

import simulation_rules as sr  # noqa: E402


@dataclass(frozen=True)
class _FieldInfo:
    """Writers and pure-readers for one ``ws.<field>``, at rule granularity."""

    field: str
    writers: set  # rule names that write the field
    pure_readers: set  # rule names that read but do NOT also write the field
    writer_files: set  # source files of the writer rules


@dataclass
class _Inventory:
    """Aggregate scan of every ``ws.<field>`` access across all rules."""

    fields: dict  # field name -> _FieldInfo
    rule_to_file: dict  # rule name -> source file (e.g. 'rules_leverage.py')
    rule_names_in_scan: set  # every @rule name the scanner found


def _build_inventory() -> _Inventory:
    """Scan the rule layer once and fold the flat ``WsAccess`` list into a
    per-field writer/reader index."""
    accesses = repo_scan.find_ws_field_accesses()
    rule_to_file = {a.rule_name: a.file for a in accesses}

    writers = defaultdict(set)
    readers = defaultdict(set)
    for a in accesses:
        if a.kind == "write":
            writers[a.field].add(a.rule_name)
        if a.kind == "read":
            readers[a.field].add(a.rule_name)

    all_fields = set(writers) | set(readers)
    fields = {}
    for f in sorted(all_fields):
        w = writers.get(f, set())
        r = readers.get(f, set())
        pure_r = r - w
        writer_files = {rule_to_file[rw] for rw in w} if w else set()
        fields[f] = _FieldInfo(f, w, pure_r, writer_files)

    return _Inventory(
        fields=fields,
        rule_to_file=rule_to_file,
        rule_names_in_scan=set(rule_to_file),
    )


@pytest.fixture(scope="module")
def inventory() -> _Inventory:
    return _build_inventory()


# ── Measurements ───────────────────────────────────────────────────────────


def test_ws_field_inventory(inventory: _Inventory):
    """The scanner must account for every ``ws.<field>`` the rules touch.

    These counts are pinned so a scanner regression (missing a rule file,
    failing to resolve a helper) turns into a loud mismatch rather than a
    silently-weaker guard.  The exact numbers are computed from the source
    on this commit -- see the module docstring for the methodology.
    """
    total_fields = len(inventory.fields)
    multi_module_writers = sum(1 for f in inventory.fields.values() if len(f.writer_files) > 1)

    # 275: the total ws.<field> surface touched by all rules (#286 added
    #      ws.rrsp_deduction_carried_forward, written by rrsp_deduction;
    #      #488 added ws.rrsp_deduction_base, written by rrsp_deduction;
    #      #498 added ws.non_reg_cash_share, read by non_reg_growth;
    #      #491 added ws.rrif_slice_netted and ws.rrif_slice_unfunded,
    #      written by rrif_minimum; #525 added ws.credits_applied_primary
    #      and ws.credits_applied_spouse, written by credits and read by
    #      solvency; #537 added ws.rrif_slice_covered, written by
    #      rrif_minimum and threaded onto YearResult for the shortfall
    #      invariant to subtract; #513 added ws.loan_prepayment_applied/_cash/_penalty/_tax/
    #      _realized_gain/_taxable, written by loan_prepayment, and
    #      ws.mortgage_prepayment, written by mortgage; #81 added
    #      ws.foreign_withholding_tax, accumulated by the growth rules).
    #  30: fields written by >1 source module (module-level multi-writers;
    #      #306 added ws.new_tfsa_p_room and ws.new_tfsa_sp_room, which
    #      rrsp_refund_heloc_paydown now draws down when the refund fills TFSA
    #      room, beside rules_contributions that opens and resets them).
    #      #568 added three same-rule fields around the lifetime AIP-to-RRSP
    #      transfer (opening_/new_resp_aip_rrsp_transferred and
    #      resp_aip_rrsp_transfer), and the resp rule now also writes the
    #      RRSP balances/rooms that rules_contributions opens and resets.
    #  281/#576: the RESP rule's `resp_reinvestment` audit map, written by
    #      `resp` and read by `solvency` (the matching inflow).
    #  286: #570 added five fields for the federal non-capital-loss ledger --
    #      opening_federal_non_capital_losses, new_federal_non_capital_losses
    #      and the created/deducted/expired settlement figures, written by
    #      sm_interest and read by retirement_drawdown / amt; plus the
    #      federal-only nondrawdown routing saving written by
    #      retirement_drawdown and read by solvency.
    #  290: #586 added three fields for the FHSAs after the first owner's --
    #      opening_further_fhsa, read by fhsa and management_fee, and
    #      new_further_fhsa and further_fhsa_actual, written by fhsa (solvency
    #      reads the last one, so the cash check counts every owner).
    #  293: #601 added forced_lif_by_owner, written by lira_lif and read by
    #      rrif_minimum, and forced_withdrawal_tax and
    #      forced_withdrawal_reinvested, written by rrif_minimum for the yearly
    #      check on forced cash.
    #  294: #625 added living_costs_known, written by solvency for the reports.
    #  295: #720 added lif_drawn_by_owner, written by retirement_drawdown. Solvency
    #      reads it through owned_accounts.lif_room_left, which this scan doesn't see.
    #  295: #648 removed solvency_engaged, because the check runs every year, and
    #      added assumed_replacement_rate, written by retirement_income for the reports.
    #  300: #691 taxes an emergency sale on its owner's income. It added
    #      rrsp_deducted_by_owner (written by rrsp_deduction), forced_taxable_by_owner
    #      (rrif_minimum), sale_taxable_by_owner (the sales of the year),
    #      oas_taken_back_by_owner (retirement_drawdown, rrif_minimum and solvency)
    #      and solvency_oas_taken_back (solvency, for the reports).
    #  301: #556 added solvency_taxable, written by solvency for the minimum tax.
    #  302: #805 added spending_unpaid, written by solvency.
    #  301: one price for every withdrawal. drawdown_income_by_owner and
    #      sale_income_by_owner, by kind of income, replace the two drawdown_taxable_*
    #      fields and sale_taxable_by_owner. employer_pension_by_owner and
    #      interest_in_pension_base replace the two retiree_marginal_rate_* fields.
    #  303: #787 added oas_paid_by_sales, read by solvency, and expected_minimum_by_owner,
    #      written by retirement_income and read by retirement_drawdown.
    #  304: #140 added drawdown_realized_capital_loss, the loss of a planned withdrawal.
    #  306: #140 added sale_losses, each sale's loss with its owner, and
    #      superficial_loss_by_owner.
    #  308: #110 added sm_unwind_realized_loss and heloc_servicing_realized_loss.
    #  310: #141 added non_reg_price_factor and taxable_price_factor, which compare what was
    #      sold and bought at one price.
    #  314: #828 added withdrawal_tax_by_owner, capital_loss_refund, capital_loss_settled and
    #       property_gains_by_owner.
    #  315: #721 added closed_deposit.
    #  317: #140 added invested_after_growth and distributions_reinvested.
    assert total_fields == 317, (
        f"expected 317 ws fields, got {total_fields} -- the scanner missed "
        "rules_*.py files or failed to resolve a helper; the guard's"
        " measurements are no longer trustworthy."
    )
    #  32: #601 made `solvency` a second writer of rrif_after_tax_to_spending and
    #      forced_withdrawal_reinvested. Before anyone retires, only that rule
    #      knows the year's need, so it moves the LIF cash from reinvested to spent.
    #  33: #805 made `sm_unwind` lower drawdown_shortfall, which rrif_minimum wrote
    #      before that sale paid its part of the gap.
    #  34: #787 made retirement_drawdown correct forced_rrif_after_tax, which
    #      retirement_income worked out before the year's first sales.
    #  35: #141 made superficial_loss add a denied loss to new_sm_cost_basis, when the borrowed
    #      portfolio is what bought back.
    #  36: #721. The deposit grows in rules_growth.py, and rules_solvency.py takes money out.
    #  37: #140. RESP money and the RRSP refund both add to invested_after_growth.
    assert multi_module_writers == 37, (
        f"expected 37 multi-module-writer fields, got {multi_module_writers}"
    )


def test_seam_inventory(inventory: _Inventory):
    """A *seam* is a (producer_rule, consumer_rule) pair where the producer
    is the LATEST writer of a field that precedes a PURE consumer (a reader
    that does not also write the field).  53 such pairs exist today; the
    count is pinned so adding or removing a seam is a deliberate, reviewed
    change rather than a silent drift.

    (#286 removed two: ``rrsp_deduction`` and ``rrsp_refund_heloc_paydown``
    no longer read the ``contributions`` rule's ``*_rrsp_actual`` amounts --
    the refund is the ledger's capped claim, one source, not a second
    ``contribution x marginal rate`` product computed from those amounts.
    It then added one: ``retirement_income`` -> ``rrsp_deduction``. A
    retired contributor's deduction base includes the CPP/pension/OAS and
    forced RRIF minimum that ``retirement_income`` (first in RULE_ORDER)
    writes, so a deduction carried at retirement is claimed against
    retirement income instead of sitting undeducted for the rest of the
    horizon.)

    (The feasibility brief estimated "52"; the difference is methodology --
    the brief's ad-hoc prototype did not resolve two same-file helper
    callees that this guard does.  Pinning the actual count, not the
    estimate, is the point.)
    """
    order_idx = {n: i for i, n in enumerate(sr.RULE_ORDER)}

    seam_pairs = set()
    for f in inventory.fields.values():
        if not f.writers or not f.pure_readers:
            continue
        sorted_w = sorted(f.writers, key=lambda r: order_idx[r])
        for consumer in f.pure_readers:
            ci = order_idx[consumer]
            preceding = [w for w in sorted_w if order_idx[w] < ci]
            if preceding:
                seam_pairs.add((preceding[-1], consumer))

    # 61: #513 added the `loan_prepayment` rule, which adds six seams (one of
    #      them mortgage -> loan_prepayment, the check that the schedule applied
    #      the declared lump) --
    # consumer_loans -> loan_prepayment (the end balance it reduces),
    # loan_prepayment -> solvency (the cash repaid is an outflow) and
    # loan_prepayment -> amt / capital_loss / superficial_loss (the realised gain
    # of a non_reg sale), net of seams its position displaces.
    # (55: #525 added the `credits` rule between tuition_credit and solvency,
    # which adds two seams -- tuition_credit -> credits (the non-refundable
    # floor is taken against what tuition left) and credits -> solvency (the
    # cash-flow identity counts the post-credit after-tax income.)
    #  63/#576: `resp` -> `rrsp_ledger` (the RRSP slice of a study-year
    #      withdrawal enters the ledger in its contribution year) and
    #      `resp` -> `solvency` (the reinvested EAP/PSE is the matching inflow).
    #  64: #570 added sm_interest -> retirement_drawdown (the prior-year federal
    #      non-capital-loss dollars claimed by sm_interest join the current charge
    #      in the drawdown's taxable-income routing).
    #  65: #601 added lira_lif -> rrif_minimum (the LIF minimum is settled with
    #      the RRIF minimum: taxed, spent or reinvested).
    #  66: #601 added property_disposition -> solvency (a sale that costs more
    #      than it brings in uses forced cash, which then can't pay a shortfall).
    #  68: #691. An emergency sale starts from what the year already taxed, which
    #      adds rrsp_deduction -> solvency (the deductions claimed), sm_interest ->
    #      solvency (the interest deducted) and heloc_interest_servicing -> solvency
    #      (the gain sold to pay interest). It lowers oas_income, so solvency becomes
    #      the last writer before amt, and rrif_minimum -> amt goes away.
    #  66: #787 taxes every sale on its owner's income so far, which one helper in
    #      rules_drawdown.py adds up. This scan stays in a rule's own file, so it no longer
    #      sees solvency read what four rules put there, and test_income_is_known_before_a_sale_is_taxed holds
    #      their order. heloc_interest_servicing also stops reading two bases (retirement_income
    #      -> heloc_interest_servicing goes away), and sm_interest gains the three sales that
    #      deduct the interest: principal_disposition, loan_prepayment, property_disposition.
    #  61: #140 took away the five seams of a sale into `capital_loss`
    #      (heloc_interest_servicing, loan_prepayment, property_disposition,
    #      sm_unwind and solvency). The pool falls only by what lowered a tax,
    #      so the rule no longer reads the year's gains.
    #  62: #140 again. A planned withdrawal below cost records its loss, which adds
    #      retirement_drawdown -> superficial_loss.
    #  57: #140 again. The sales record their losses through record_sale_loss, in another
    #      file, so this scan no longer sees four of them reach `superficial_loss`.
    #      test_a_sale_records_its_loss_before_the_losses_are_sorted holds their order. Nor
    #      does it see an item set in a dictionary that `capital_loss` reads.
    #  61: #141. `superficial_loss` reads the accounts that `solvency` and `sm_unwind` leave,
    #      and the price from `non_reg_growth`. It also sets whole dictionaries for
    #      `capital_loss`, so the scan sees that seam again.
    #  64: #828. `capital_loss` compares the year's tax with and without the losses, so it reads
    #      the property sales and the interest deduction, and `amt` reads what it settled. The scan
    #      names only the last rule that writes a field, so it shows the rentals and not the home.
    #  65: #140. `superficial_loss` reads what the RRSP refund invested. The scan names only the
    #      last rule that writes the field, so it doesn't show the RESP.
    assert len(seam_pairs) == 65, (
        f"expected 65 producer-consumer rule pairs, got {len(seam_pairs)} -- "
        f"a rule was added/removed/reordered. Review the change."
    )


# ── Ordering enforcement ───────────────────────────────────────────────────


@dataclass
class _Violation:
    field: str
    writer: str
    writer_pos: int
    reader: str
    reader_pos: int
    kind: str  # 'single' or 'multi'


def _check_ordering(inventory: _Inventory, order=None) -> list:
    """Run the RULE_ORDER preceding check on every cross-rule field.

    - Single-rule-writer fields: the writer must precede ALL pure consumers.
    - Multi-rule-writer fields: the FIRST writer (lowest position) must
      precede the LAST pure consumer (highest position).
    """
    order_idx = {n: i for i, n in enumerate(order if order is not None else sr.RULE_ORDER)}
    violations = []

    for f in inventory.fields.values():
        if not f.writers or not f.pure_readers:
            continue  # no cross-rule seam

        if len(f.writers) == 1:
            w = next(iter(f.writers))
            wi = order_idx[w]
            for r in f.pure_readers:
                ri = order_idx[r]
                if ri < wi:
                    violations.append(_Violation(f.field, w, wi, r, ri, "single"))
        else:
            first_w = min(f.writers, key=lambda r: order_idx[r])
            last_r = max(f.pure_readers, key=lambda r: order_idx[r])
            if order_idx[first_w] >= order_idx[last_r]:
                violations.append(
                    _Violation(
                        f.field, first_w, order_idx[first_w], last_r, order_idx[last_r], "multi"
                    )
                )
    return violations


def test_no_under_ordered_pair_violations(inventory: _Inventory):
    """Every producer rule must precede every consumer rule it feeds in
    ``RULE_ORDER``.  A violation means a consumer reads the field's default
    instead of the producer's write -- the silent-zero class of defect this
    guard exists to make a build failure.

    See the module docstring for why single-writer fields get a strict
    'all writers precede all readers' check while multi-writer fields get
    the weaker 'first writer precedes last reader' check (the incremental
    ``+=`` feed pattern makes the weaker check both necessary and sound).
    """
    violations = _check_ordering(inventory)
    if violations:
        lines = "\n".join(
            f"  {v.kind}: {v.writer}({v.writer_pos}) writes ws.{v.field} "
            f"but {v.reader}({v.reader_pos}) reads it first"
            for v in violations
        )
        raise AssertionError(
            f"RULE_ORDER ordering violation(s) -- a consumer reads ws.<field> "
            f"before its producer writes it:\n{lines}"
        )


def test_every_rule_has_a_ruler_order_position(inventory: _Inventory):
    """Every ``@rule(...)``-registered rule must appear in ``RULE_ORDER``,
    and vice versa -- a rule outside ``RULE_ORDER`` never runs, and a
    ``RULE_ORDER`` entry with no function is a silent no-op.
    """
    scanned = inventory.rule_names_in_scan
    ordered = set(sr.RULE_ORDER)

    missing_from_order = scanned - ordered
    assert not missing_from_order, (
        f"Registered rule(s) not in RULE_ORDER (they never execute): {sorted(missing_from_order)}"
    )

    missing_from_registry = ordered - scanned
    assert not missing_from_registry, (
        f"RULE_ORDER declares rule(s) with no @rule registration "
        f"(silent no-ops): {sorted(missing_from_registry)}"
    )

    assert len(sr.RULE_ORDER) == len(ordered), (
        f"RULE_ORDER has duplicate entries: {len(sr.RULE_ORDER)} names, {len(ordered)} unique"
    )


# ── Regression pins: the canonical single-writer seams ─────────────────────


def test_management_fee_precedes_solvency(inventory: _Inventory):
    """The canonical seam from the issue: ``management_fee`` writes
    ``ws.management_fee`` and ``ws.management_fee_deductible``;
    ``solvency`` and ``sm_interest`` read them.  If this ever regresses,
    the solvency identity runs without the real management fee.
    """
    order_idx = {n: i for i, n in enumerate(sr.RULE_ORDER)}
    mgmt = order_idx["management_fee"]

    assert "management_fee" in inventory.fields, (
        "management_fee field missing from scanner output -- the "
        "find_ws_field_accesses() scan changed."
    )
    info = inventory.fields["management_fee"]
    assert "management_fee" in info.writers, (
        "management_fee rule no longer writes ws.management_fee"
    )
    assert "solvency" in info.pure_readers, "solvency no longer reads ws.management_fee"
    assert mgmt < order_idx["solvency"], "management_fee must precede solvency in RULE_ORDER"


def test_rerun_with_modified_order_catches_management_fee_misorder(inventory: _Inventory):
    """Simulate moving ``management_fee`` past its consumers and confirm the
    ordering check fires -- proof that the guard is sound, not a no-op.
    """
    # Move management_fee to the dead last position.
    modified = list(sr.RULE_ORDER)
    modified.remove("management_fee")
    modified.append("management_fee")

    violations = _check_ordering(inventory, order=modified)
    assert violations, (
        "Expected violations when management_fee is moved to the end -- "
        "the guard is not detecting reorderings it should."
    )
    assert any(v.field == "management_fee" for v in violations), (
        "management_fee reordering was not detected"
    )


#: (writer, field, reader): what orders the RRSP refund after ``contributions``.
_REFUND_AFTER_CONTRIBUTIONS = (
    ("contributions", "p_rrsp_actual", "rrsp_ledger"),
    ("rrsp_ledger", "new_ledger", "rrsp_deduction"),
    ("rrsp_deduction", "rrsp_deduction_savings", "rrsp_refund_heloc_paydown"),
)


#: What each sale's tax starts from, by the rule that writes it (#691, #787). The scan can't
#: see these reads: they are in rules_drawdown.income_so_far, outside the rules' own files.
_INCOME_BEFORE_A_SALE = {
    'heloc_interest_servicing': ('retirement_income', 'rrsp_deduction'),
    'principal_disposition': ('retirement_income', 'rrsp_deduction', 'sm_interest',
                              'heloc_interest_servicing'),
    'loan_prepayment': ('retirement_income', 'rrsp_deduction', 'sm_interest',
                        'heloc_interest_servicing', 'principal_disposition'),
    'retirement_drawdown': ('retirement_income', 'heloc_interest_servicing',
                            'principal_disposition', 'loan_prepayment'),
    'sm_unwind': ('rrsp_deduction', 'sm_interest', 'loan_prepayment', 'retirement_drawdown',
                  'rrif_minimum'),
    'property_disposition': ('rrsp_deduction', 'sm_interest', 'loan_prepayment',
                             'retirement_drawdown', 'rrif_minimum', 'sm_unwind'),
    'solvency': ('rrsp_deduction', 'sm_interest', 'heloc_interest_servicing',
                 'principal_disposition', 'loan_prepayment', 'retirement_drawdown',
                 'rrif_minimum', 'sm_unwind', 'property_disposition'),
}


def _taxed_too_early(order):
    """The sales that ``order`` taxes before the income under them is known."""
    at = {name: i for i, name in enumerate(order)}
    return [(before, sale) for sale, needed in _INCOME_BEFORE_A_SALE.items()
            for before in needed if at[before] > at[sale]]


def test_income_is_known_before_a_sale_is_taxed():
    assert _taxed_too_early(sr.RULE_ORDER) == []
    # A sale moved ahead of the interest it deducts is caught.
    order = [name for name in sr.RULE_ORDER if name != 'loan_prepayment']
    order.insert(order.index('sm_interest'), 'loan_prepayment')
    assert ('sm_interest', 'loan_prepayment') in _taxed_too_early(order)


@pytest.mark.parametrize('sale', ['retirement_drawdown', 'loan_prepayment', 'solvency'])
def test_a_sale_records_its_loss_before_the_losses_are_sorted(sale):
    """Issue #140: a sale records its loss through ``record_sale_loss``, in another file, so the
    scan doesn't see that ``superficial_loss`` reads it."""
    assert sr.RULE_ORDER.index(sale) < sr.RULE_ORDER.index('superficial_loss')


def test_the_refund_is_chained_after_contributions(inventory: _Inventory):
    """Issue #306: both rules WRITE ``ws.new_tfsa_p_room``, so neither is a pure
    reader and that field does not order them. This chain does. Every link must
    be a single-writer field, the kind ``_check_ordering`` holds to 'the writer
    precedes ALL readers'; with one link gone, the refund could spend TFSA room
    before ``contributions`` opens it and the guard would stay green."""
    for writer, field, reader in _REFUND_AFTER_CONTRIBUTIONS:
        info = inventory.fields[field]
        assert info.writers == {writer}, field
        assert reader in info.pure_readers, field


@pytest.mark.parametrize("moved", ["rrsp_refund_heloc_paydown", "contributions"])
def test_a_refund_before_contributions_breaks_that_chain(
        inventory: _Inventory, moved):
    order = [name for name in sr.RULE_ORDER if name != moved]
    if moved == "contributions":
        order.insert(order.index("rrsp_refund_heloc_paydown") + 1, moved)
    else:
        order.insert(order.index("contributions"), moved)
    broken = {v.field for v in _check_ordering(inventory, order=order)}
    # The link that breaks is the moved rule's own: other seams do not count.
    link = next(field for writer, field, reader in _REFUND_AFTER_CONTRIBUTIONS
                if moved in (writer, reader))
    assert link in broken
