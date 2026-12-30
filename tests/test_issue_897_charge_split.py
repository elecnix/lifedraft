#!/usr/bin/env python3
"""Enforcement tests for issue #897 -- the charge is the budget, the declared
``revolving_share`` divides it, and the amortizing mortgage is the COMPLEMENT.

#897's defect, measured: the refinance overlay moved the amortizing side while
the revolving line kept its own ``share x charge``, and nothing reconciled the
two before the run started. On the contract this repository ships as its
reference, the pair asked 101.6% of one charge -- 86.6% of it on the mortgage
plus 15.0% on the line -- and the optimizer aborted at its FIRST candidate, in
22 seconds, on the engine's own invariant::

    InvariantBreachedError: invariant 'total_secured_debt_within_charge_limit'
    failed in 1/49 year(s):
      - year 2026: total secured debt (mortgage 553,963.80 + HELOC 95,954.60
        = 649,918.40) exceeds the charge limit (640,000.00 = 80% x
        house_value 800,000.00)

The invariant is right and does not move: a projection that builds $649,918
against a $640,000 limit should refuse rather than price a loan nobody would
grant. The TRAVERSAL was wrong to build the combination.

The rule (issue #897, comment 1), stated once:

    line     = declared_share x charge        -- the declaration, untouched
    mortgage = (1 - declared_share) x charge  -- the complement, never a
                                                 separately sized number

and a candidate whose required amortizing debt does not fit that complement is
**skipped by name, with the shortfall in the reason** -- never resized to fit,
and never left to abort the run later.

The two rejected readings, both clamps, both pricing a different household:

  - shrinking the LINE keeps the advance the projection wanted and quietly
    changes the declared structure -- the plan explored is then not the plan
    described, and no abort ever reveals it;
  - shrinking the MORTGAGE delivers less than the household asked to owe, and
    books a debt reduction nothing funded.

Three halves are tested here (the issue's own list):

  1. the reference-shaped contract optimizes TO COMPLETION, with no
     ``InvariantBreachedError`` (`TestTheReferenceContractCompletes`);
  2. every candidate that comes back satisfies ``mortgage + line <= charge``
     **and** the allocation the rule says it chose -- ``line == share x charge``
     and ``mortgage == (1 - share) x charge`` to a stated tolerance, with the
     REALISED share recorded beside the declared one so a future clamp cannot
     hide behind a total that happens to fit
     (`TestEveryCandidateReportsTheSplitItBuilt`);
  3. a deliberately over-limit candidate is skipped BY NAME with the shortfall,
     not silently resized and not raised as a breach
     (`TestAnOverLimitCandidateIsSkippedByName`).

DP#4/DP#15: every figure below is fabricated and round; every name is
role-based. No real household's data appears here.
"""

import copy
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import contract_schema
import input_contract as ic
import optimize
from charge_limits import ChargeLimitExceededError
from trajectory_invariants import (
    InvariantBreachedError,
    assert_run_invariants,
    run_invariant,
)
from year_result import YearResult


# ── Fabricated households (DP#15) ──────────────────────────────────────────
#
# House 800,000 -> the OSFI B-20 combined charge limit is 640,000 (80% LTV) and
# the revolving-only ceiling 520,000 (65% LTV). Two contracts, both AT their
# charge, differing only in how much of it is already drawn:
#
#   AT_THE_LIMIT   mortgage 560,000 = 87.5% of the charge, 80,000 of room.
#                  A 30% line asks 87.5% + 30.0% = 117.5% of the charge -- the
#                  #897 shape (86.6% + 15.0% = 101.6% on the reference
#                  contract), with the overage large enough to survive the
#                  year-0 amortization that shrank the reported one.
#   WITH_ROOM      mortgage 400,000 = 62.5%, 240,000 of room -- the ordinary
#                  household the fix must NOT take out of the model (issue
#                  #897: "a household at 60% LTV with a line is entirely
#                  ordinary").
HOUSE_VALUE = 800_000.0
CHARGE = 640_000.0                 # 80% x house value
REVOLVING_CEILING = 520_000.0      # 65% x house value
AT_THE_LIMIT = {"mortgage": 560_000.0, "room": 80_000.0}
WITH_ROOM = {"mortgage": 400_000.0, "room": 240_000.0}

NO_CASH_OUT = {"id": "no_cash_out", "label": "No refinance", "cash_out": 0,
               "amortization_years": 25}
# Registers the charge at 80% LTV: 400,000 of mortgage grows to 640,000 and the
# room the advance consumes is gone, so the charge is unchanged at 640,000.
REFI_80 = {"id": "refi_80pct_ltv", "label": "Register the charge to 80% LTV",
           "cash_out": 240_000.0, "amortization_years": 25}

ALL_MORTGAGE = {"id": "all_mortgage",
                "label": "Whole charge as an amortizing mortgage",
                "revolving_share": 0.0}
SPLIT_30 = {"id": "split_30", "label": "Mortgage + 30% revolving line",
            "revolving_share": 0.30, "revolving_rate": 0.047,
            "revolving_rate_type": "variable"}
OVER_90 = {"id": "over_90", "label": "Line over the 65% ceiling",
           "revolving_share": 0.90, "revolving_rate": 0.047,
           "revolving_rate_type": "variable"}


def _doc(loan, refinance_options, structure_options):
    """The shipped example trimmed to the sub-family the engine represents
    (same technique as tests/test_issue_687_mortgage_structure.py), re-based on
    this file's fabricated property and decisions."""
    with open(contract_schema.EXAMPLE_PATH) as f:
        doc = copy.deepcopy(json.load(f))
    keep = {"p1", "p2", "ca", "cb"}
    doc["people"] = [p for p in doc["people"] if p["id"] in keep]
    for p in doc["people"]:
        p["relationships"] = [r for r in p["relationships"] if r["person"] in keep]

    def owner_ids(owner):
        return {j["person"] for j in owner["joint"]} if isinstance(owner, dict) else {owner}

    doc["accounts"] = [a for a in doc["accounts"] if owner_ids(a["owner"]) <= keep]
    doc["liabilities"] = [l for l in doc["liabilities"] if owner_ids(l["owner"]) <= keep]
    doc["properties"] = [p for p in doc["properties"] if owner_ids(p["owner"]) <= keep]
    doc["estate"]["rollover_overrides"] = [
        o for o in doc["estate"]["rollover_overrides"]
        if o["account"] in {a["id"] for a in doc["accounts"]}]
    doc["estate"]["life_insurance"] = [i for i in doc["estate"]["life_insurance"]
                                       if i["owner"] in keep]
    doc["assumptions"]["mortality"] = [m for m in doc["assumptions"]["mortality"]
                                       if m["person"] in keep]
    doc["properties"][0]["value"]["amount"] = HOUSE_VALUE
    for liability in doc["liabilities"]:
        if liability["kind"] == "mortgage":
            liability["balance"]["amount"] = loan["mortgage"]
            liability["rate"] = 0.037
        elif liability["kind"] == "heloc":
            liability["balance"]["amount"] = 0
            liability["limit"] = loan["room"]
            liability["rate"] = 0.047
    doc["decisions"]["mortgage"]["refinance_options"] = copy.deepcopy(
        list(refinance_options))
    doc["decisions"]["mortgage"]["structure_options"] = copy.deepcopy(
        list(structure_options))
    return doc


def _cfg(loan=AT_THE_LIMIT, refinance_options=(NO_CASH_OUT,),
         structure_options=(ALL_MORTGAGE, SPLIT_30)):
    return ic.to_internal_config(
        _doc(loan, refinance_options, structure_options))


# ============================================================================
# 1. The reference contract optimizes to completion
# ============================================================================

class TestTheReferenceContractCompletes:
    """Before #897 this raised on the FIRST candidate, 22 seconds in."""

    @classmethod
    def setup_class(cls):
        cls.cfg = _cfg()
        cls.results = optimize.explore('mortgage_structure', cls.cfg)

    def test_the_cross_completes_instead_of_aborting_on_the_engine(self):
        """The measured fault, asserted exactly: the contract that asks
        87.5% + 30.0% of one charge must produce a ranking, not an
        ``InvariantBreachedError`` out of ``sim.run()``."""
        assert self.results, "the feasible structures must still be scored"

    def test_every_returned_row_stays_inside_the_charge_every_year(self):
        """The invariant is not bypassed -- it is not reached. Every year of
        every scored row fits the 80% limit, read off the ENGINE's own
        year-by-year figures rather than re-derived here."""
        limit = HOUSE_VALUE * 0.80
        assert self.results
        for row in self.results:
            for year in row["year_by_year"]:
                secured = year["mortgage_balance"] + year["heloc_balance"]
                assert secured <= limit + 1.0, (
                    f"structure {row['structure_id']} at basis "
                    f"{row['structure_basis_id']} built ${secured:,.2f} of "
                    f"secured debt in {year['year']} against a ${limit:,.0f} "
                    f"charge limit")

    def test_the_unresizable_structure_is_named_in_the_traversal(self):
        """The candidate that cannot fit is REMOVED from the ranking and the
        removal is on the same list the report prints (DP#9) -- never silently
        dropped, never simulated on a resized config."""
        cells = optimize.structure_refinance_cells(self.cfg)
        by_structure = {c["structure"]["id"]: c for c in cells}
        assert by_structure["split_30"]["cfg"] is None
        assert by_structure["split_30"]["refusal"]
        assert by_structure["all_mortgage"]["cfg"] is not None
        scored = {r["structure_id"] for r in self.results}
        assert scored == {"all_mortgage"}

    def test_the_invariant_itself_is_untouched_and_still_bites(self):
        """The fix is in the traversal, not in the check. An over-limit
        trajectory is still refused, by the same invariant, with the same
        message -- so #897 cannot have been "fixed" by disarming the guard."""
        over = [YearResult(year=0, mortgage_balance=560_000.0,
                           heloc_balance=192_000.0)]
        violations = run_invariant("total_secured_debt_within_charge_limit",
                                   over, {"house_value": HOUSE_VALUE})
        assert violations, "752,000 of secured debt against a 640,000 limit"
        # The RUN-PATH assertion the engine itself calls (trajectory_invariants
        # .assert_run_invariants), on a real SimulationConfig -- the same door
        # #897 aborted through, so this cannot pass by the check going quiet.
        from simulation_config import SimulationConfig
        with pytest.raises(InvariantBreachedError, match="charge limit"):
            assert_run_invariants(
                over,
                SimulationConfig(house_value=HOUSE_VALUE, projection_years=1,
                                 family_members=[]))


# ============================================================================
# 2. Every candidate reports the split it built
# ============================================================================

class TestEveryCandidateReportsTheSplitItBuilt:
    """The record a reader needs to check that the split the optimizer chose is
    the split the contract asked for -- instead of inferring it from a total
    that happens to sit under the limit."""

    TOLERANCE = 1e-6

    @classmethod
    def setup_class(cls):
        cls.cfg = _cfg(loan=WITH_ROOM,
                       refinance_options=(NO_CASH_OUT, REFI_80),
                       structure_options=(ALL_MORTGAGE, SPLIT_30))
        cls.cells = optimize.structure_refinance_cells(cls.cfg)
        cls.results = optimize.explore('mortgage_structure', cls.cfg,
                                       cells=cls.cells)

    def _scored_cells(self):
        return [c for c in self.cells
                if c["cfg"] is not None and c["structure"].get("revolving_share") is not None]

    def test_the_cross_scores_both_declared_bases(self):
        """Premise: the fixture must exercise both compositions (cash-out $0
        through ``apply_structure_overlay`` and the cash-out basis through
        ``apply_sourcing_overlay``), or half the rule goes untested."""
        assert {c["basis"]["id"] for c in self._scored_cells()} == {
            "no_cash_out", "refi_80pct_ltv"}

    def test_every_candidate_records_its_charge_share_mortgage_and_line(self):
        """The issue's list, on the candidate the optimizer composed: house
        value, the charge, the declared share, the mortgage, the line, and the
        realised share."""
        scored = self._scored_cells()
        assert scored
        for cell in scored:
            split = cell["charge_split"]
            assert split is not None, (
                f"{cell['basis']['id']} x {cell['structure']['id']} returned a "
                f"composed config with no recorded split")
            for key in ("house_value", "charge", "declared_share", "mortgage",
                        "line", "realised_share"):
                assert key in split, f"the record must carry {key}"
            assert split["house_value"] == HOUSE_VALUE
            assert split["charge"] == pytest.approx(CHARGE)
            assert split["declared_share"] == cell["structure"]["revolving_share"]

    def test_the_allocation_is_the_one_the_rule_says_it_chose(self):
        """``line == share x charge`` AND ``mortgage == (1 - share) x charge``
        -- the half that catches a future clamp: a silently shrunk line still
        satisfies ``mortgage + line <= charge``, and only the recorded
        allocation reveals it."""
        for cell in self._scored_cells():
            split = cell["charge_split"]
            share, charge = split["declared_share"], split["charge"]
            assert split["line"] == pytest.approx(share * charge,
                                                  abs=self.TOLERANCE)
            assert split["mortgage"] == pytest.approx((1.0 - share) * charge,
                                                      abs=self.TOLERANCE)
            assert split["mortgage"] + split["line"] <= charge + self.TOLERANCE

    def test_the_realised_share_is_the_declared_one(self):
        """Nothing resized either facility: the line the built config carries,
        over the charge, is the share the contract asked for."""
        for cell in self._scored_cells():
            split = cell["charge_split"]
            assert split["realised_share"] == pytest.approx(
                split["declared_share"], abs=self.TOLERANCE), (
                f"{cell['basis']['id']} x {cell['structure']['id']} declared "
                f"{split['declared_share']:.2%} but built "
                f"{split['realised_share']:.2%}")

    def test_the_composed_config_carries_the_pair_the_record_describes(self):
        """The record is not a second opinion: the config the engine runs holds
        mortgage + room <= charge, which is what keeps every drawable dollar
        inside the charge and out of ``total_secured_debt_within_charge_limit``.
        """
        for cell in self._scored_cells():
            prop = cell["cfg"]["property"]
            room = prop.get("margin_available")
            room = 0.0 if room is None else room
            secured = prop.get("mortgage_balance", 0.0) + room
            assert secured <= cell["charge_split"]["charge"] + 1.0

    def test_every_returned_row_carries_the_split_it_was_scored_at(self):
        """DP#9: the figures the report prints come off the row that produced
        them, so a printed split cannot disagree with the ranking."""
        assert self.results
        for row in self.results:
            assert row["structure_charge"] == pytest.approx(CHARGE)
            assert row["structure_house_value"] == HOUSE_VALUE
            share = row["structure_revolving_share"]
            assert row["structure_line"] == pytest.approx(share * CHARGE,
                                                          abs=self.TOLERANCE)
            assert row["structure_mortgage"] == pytest.approx(
                (1.0 - share) * CHARGE, abs=self.TOLERANCE)
            assert row["structure_realised_share"] == pytest.approx(
                row["structure_declared_share"], abs=self.TOLERANCE)


# ============================================================================
# 3. An over-limit candidate is skipped by name, never resized, never a breach
# ============================================================================

class TestAnOverLimitCandidateIsSkippedByName:

    def test_a_structure_that_cannot_carry_the_mortgage_is_skipped_not_resized(self):
        """87.5% drawn + a 30% line = 117.5% of one charge. The candidate must
        leave the ranking with a reason in dollars -- the amortizing tranche is
        ``(1 - 0.30) x 640,000 = 448,000`` against a 560,000 mortgage, so the
        shortfall is 112,000."""
        cells = optimize.structure_refinance_cells(_cfg())
        split_30 = {c["structure"]["id"]: c for c in cells}["split_30"]
        assert split_30["cfg"] is None, (
            "the over-allocated candidate must not be simulated")
        reason = split_30["refusal"]
        assert "skipped, not resized" in reason
        assert "112,000" in reason, (
            "the skip reason must name the shortfall in dollars")
        assert "30.0%" in reason and "448,000" in reason and "560,000" in reason

    def test_the_declared_structure_is_left_exactly_as_the_contract_wrote_it(self):
        """A skip is not a clamp: nothing in the contract's own declaration
        moved, so the next basis (or the household) still sees the structure it
        asked for."""
        cfg = _cfg()
        declared = copy.deepcopy(cfg["property"]["structure_options"])
        optimize.structure_refinance_cells(cfg)
        assert cfg["property"]["structure_options"] == declared
        assert [s["revolving_share"] for s in declared] == [0.0, 0.30]
        assert cfg["property"]["mortgage_balance"] == AT_THE_LIMIT["mortgage"]

    def test_the_revolving_ceiling_still_names_its_own_shortfall(self):
        """The other over-limit candidate: a 90% line at an 80% charge asks
        576,000 of line against the 520,000 revolving-only ceiling. Refused --
        still at contract load, unchanged by #897 -- for THAT reason, with the
        56,000 named (the issue asks every skip to say how far past it is)."""
        from charge_limits import ChargeLimitExceededError as Ceiling
        from property_structure import apply_structure_overlay
        prop = {"house_value": HOUSE_VALUE, "mortgage_balance": 400_000.0,
                "margin_available": 240_000.0}
        with pytest.raises(Ceiling, match="revolving-only ceiling") as exc:
            apply_structure_overlay(prop, OVER_90)
        assert "56,000" in str(exc.value)
        assert "576,000" in str(exc.value)

    def test_a_combined_charge_over_the_limit_names_its_shortfall(self):
        """The 80% ceiling, same requirement: the charge that breaches it is
        reported with the dollars it is over by, not just as 'over'."""
        from charge_limits import ChargeLimitExceededError as Ceiling
        from property_structure import apply_structure_overlay
        prop = {"house_value": HOUSE_VALUE, "mortgage_balance": 680_000.0,
                "margin_available": 0.0}
        with pytest.raises(Ceiling, match="charge limit") as exc:
            apply_structure_overlay(prop, ALL_MORTGAGE)
        assert "40,000" in str(exc.value), "680,000 is 40,000 over the 640,000 limit"

    def test_the_skip_is_a_named_refusal_never_an_invariant_breach(self):
        """The whole point: the run starts only on candidates that fit, so the
        engine's invariant is never reached -- and no exception escapes the
        cross."""
        from property_structure import charge_split, refuse_required_mortgage
        cfg = _cfg()
        with pytest.raises(ChargeLimitExceededError):
            refuse_required_mortgage(
                SPLIT_30, charge_split(cfg["property"], SPLIT_30),
                cfg["property"]["mortgage_balance"])
        results = optimize.explore("mortgage_structure", cfg)
        assert results


# ============================================================================
# The rule itself, in isolation (DP#11: the mechanism, before the composition)
# ============================================================================

class TestChargeSplit:
    def _split(self, prop, share):
        from property_structure import charge_split
        return charge_split(prop, {"id": "s", "label": "s",
                                   "revolving_share": share})

    def test_the_line_is_the_share_and_the_mortgage_is_the_complement(self):
        prop = {"house_value": HOUSE_VALUE, "mortgage_balance": 400_000.0,
                "margin_available": 240_000.0}
        for share in (0.0, 0.15, 0.3, 0.5):
            split = self._split(prop, share)
            assert split["charge"] == pytest.approx(CHARGE)
            assert split["line"] == pytest.approx(share * CHARGE)
            assert split["mortgage"] == pytest.approx((1.0 - share) * CHARGE)
            assert split["mortgage"] + split["line"] == pytest.approx(CHARGE)

    def test_a_drawn_line_consumes_the_same_charge(self):
        """#1039: a declared drawn HELOC balance is borrowed against the same
        charge as the mortgage -- it CONSUMES room, it does not add to the
        charge. Omitting it understates the budget by exactly the drawn line,
        and then the two facilities are sized against different charges, which
        is the #897 fault in another costume.

        Both households below are valid contracts at the SAME 640,000 charge:
        the drawn one has 40,000 less room and 40,000 more drawn. A split that
        ignored the room and returned `0.80 x house_value + drawn` would pass
        the old (over-limit, 680,000) version of this fixture equally -- this
        one it cannot (Cite on #909).
        """
        undrawn = {"house_value": HOUSE_VALUE, "mortgage_balance": 400_000.0,
                   "margin_available": 240_000.0}
        drawn = dict(undrawn, margin_available=200_000.0,
                     heloc_opening_balance=40_000.0)
        assert self._split(undrawn, 0.3)["charge"] == pytest.approx(CHARGE)
        assert self._split(drawn, 0.3)["charge"] == pytest.approx(CHARGE)
        # Same charge, same split: the line is 192,000 either way, and only how
        # much of it is already drawn differs.
        split = self._split(drawn, 0.3)
        assert split["line"] == pytest.approx(0.3 * CHARGE)
        assert split["drawn_line"] == pytest.approx(40_000.0)
        assert split["mortgage"] == pytest.approx(0.7 * CHARGE)

    def test_zero_is_a_share_not_an_absence(self):
        """DP#32: a declared 0.0 means 'no revolving component', not 'unset' --
        and the mortgage takes the whole charge."""
        split = self._split({"house_value": HOUSE_VALUE,
                             "mortgage_balance": 400_000.0,
                             "margin_available": 240_000.0}, 0.0)
        assert split["line"] == 0.0
        assert split["mortgage"] == pytest.approx(CHARGE)

    def test_a_structure_with_no_declared_share_is_the_identity_case(self):
        """DP#13/#32: absence is not a 0% line. The two helpers the traversal
        runs per cell treat it as "no split to report", and the rule itself
        REFUSES to invent one -- a structure that declares no share must never
        be read as "carve out nothing" silently."""
        from optimize import (_charge_split_record,
                              _refuse_if_the_split_cannot_carry_the_debt)
        prop = {"house_value": HOUSE_VALUE, "mortgage_balance": 400_000.0,
                "margin_available": 240_000.0}
        identity = {"id": "no_share", "label": "No share declared"}
        assert _refuse_if_the_split_cannot_carry_the_debt(
            prop, identity) is None
        assert _charge_split_record(prop, identity, prop) is None
        from property_structure import charge_split
        with pytest.raises(ValueError, match="no revolving_share"):
            charge_split(prop, identity)


# ============================================================================
# A declared DRAWN line (#1039): it is part of the line, not of the mortgage
# ============================================================================

class TestADrawnLineSitsOnTheLineSide:
    """``margin_available`` is UNDRAWN room and ``heloc_opening_balance`` is the
    drawn balance, booked separately -- so the line's undrawn room is
    ``share x charge - drawn``, and the drawn dollars are neither amortizing
    debt nor room. Both mistakes are reachable and both were caught in review
    on #909: counting the drawn line as amortizing debt skips a FEASIBLE
    structure, and adding it to the mortgage books the same dollars twice."""

    # house 800,000, charge 640,000: mortgage 400,000 + drawn line 50,000 +
    # room 190,000. A 30% share gives the line 192,000, leaving 142,000 of it
    # to lend, and asks the amortizing side for 448,000 -- which 400,000 fits.
    PROP = {"house_value": HOUSE_VALUE, "mortgage_balance": 400_000.0,
            "margin_available": 190_000.0, "heloc_opening_balance": 50_000.0,
            "heloc_rate": 0.047, "mortgage_rate": 0.037,
            "refinance_amortization_years": 25}

    def test_the_drawn_line_is_not_amortizing_debt(self):
        """The review's exact case: 400,000 fits a 448,000 complement, so the
        candidate must be scored, not skipped for the line's own 50,000."""
        from optimize import _refuse_if_the_split_cannot_carry_the_debt
        assert _refuse_if_the_split_cannot_carry_the_debt(
            dict(self.PROP), SPLIT_30) is None

    def test_the_lines_room_net_of_what_is_already_drawn(self):
        """The line gets 192,000 of the charge; 50,000 of it is already drawn,
        so the config carries 142,000 of room -- and the recorded realised
        share is still the declared 30% of the charge."""
        from property_structure import apply_structure_overlay
        prop = apply_structure_overlay(dict(self.PROP), SPLIT_30)
        assert prop["margin_available"] == pytest.approx(142_000.0)
        assert prop["mortgage_balance"] == pytest.approx(400_000.0)
        assert prop["heloc_opening_balance"] == pytest.approx(50_000.0)
        # 400,000 mortgage + 50,000 drawn + 142,000 room = 592,000 <= 640,000.
        assert (prop["mortgage_balance"] + prop["heloc_opening_balance"]
                + prop["margin_available"]) <= CHARGE + 1.0

    def test_sourcing_never_books_the_drawn_line_as_mortgage(self):
        """The second review finding, measured: 400,000 of mortgage, a 100,000
        drawn line and 90,000 of room (charge 640,000), sourcing a 50,000
        surplus on a 30% share. The household must owe 550,000 -- not 550,000
        plus the drawn line again."""
        from property_structure import apply_sourcing_overlay
        from simulation_state import margin_draw_for_lump_sum
        post = dict(self.PROP, mortgage_balance=450_000.0,
                    margin_available=90_000.0,
                    heloc_opening_balance=100_000.0, cash_out=50_000.0)
        prop = apply_sourcing_overlay(post, SPLIT_30)
        booked = margin_draw_for_lump_sum(50_000.0,
                                          prop["margin_available"])
        total = (prop["mortgage_balance"] + prop["heloc_opening_balance"]
                 + booked)
        assert total == pytest.approx(550_000.0), (
            "the household borrowed 450,000 of mortgage (400,000 + a 50,000 "
            "advance) and already owed 100,000 on the line")

    def test_a_line_already_drawn_past_its_share_is_skipped_by_name(self):
        """The other side of the same coin: the structure gives the line less
        than is already on it, which would mean repaying it. Named, with the
        shortfall -- never a silent repayment nobody funded."""
        from property_structure import charge_split, refuse_drawn_line_over_share
        prop = {"house_value": HOUSE_VALUE, "mortgage_balance": 400_000.0,
                "margin_available": 0.0, "heloc_opening_balance": 200_000.0}
        split = charge_split(prop, SPLIT_30)      # line = 0.30 x 600,000
        with pytest.raises(ChargeLimitExceededError) as exc:
            refuse_drawn_line_over_share(SPLIT_30, split)
        assert "ALREADY drawn" in str(exc.value)
        assert "20,000" in str(exc.value)

    def test_an_over_drawn_line_never_raises_the_mortgage(self):
        """Neither overlay may turn a line drawn past its share into amortizing
        debt: with a 400,000 mortgage, a 100,000 drawn line and a 15% share of a
        500,000 charge, the line's room is ZERO (not -25,000), so the mortgage
        stays 400,000 and the household owes what it owed. The candidate is
        refused by name in the traversal; the overlay writes a coherent config
        because it is also the contract-load probe (Cite on #909)."""
        from property_structure import apply_sourcing_overlay
        over = {"house_value": 800_000.0, "mortgage_balance": 400_000.0,
                "margin_available": 0.0, "heloc_opening_balance": 100_000.0,
                "cash_out": 0.0, "mortgage_rate": 0.037,
                "refinance_amortization_years": 25}
        thin = {"id": "thin", "label": "15% line", "revolving_share": 0.15,
                "revolving_rate": 0.047, "revolving_rate_type": "variable"}
        prop = apply_sourcing_overlay(over, thin)
        assert prop["margin_available"] == 0.0, "room can never be negative"
        assert prop["mortgage_balance"] == pytest.approx(400_000.0), (
            "the drawn line must not be added to the amortizing side")
        # And the traversal still names it, rather than scoring it.
        from property_structure import charge_split, refuse_drawn_line_over_share
        with pytest.raises(ChargeLimitExceededError, match="ALREADY drawn"):
            refuse_drawn_line_over_share(thin, charge_split(over, thin))


class TestAPropertyLessContractDoesNotCrash:
    """A household that declares no property has no ``property`` key at all
    (#663/DP#32), and every reader of that block in the cross uses ``.get``.
    The structure cross must compose (or refuse by name), never raise KeyError
    out of the exploration (Cite on #909)."""

    def test_the_cross_composes_without_a_property_block(self):
        import optimize
        cells = optimize.structure_refinance_cells(
            {"scenarios": {}, "family": {"members": []}})
        assert cells, "the cross must still return its one identity cell"
        assert all("refusal" in c for c in cells)

    def test_the_returned_union_is_ranked_across_cells_not_grouped_by_them(self):
        """Cite on #909: sorting each (basis x structure) slice is not ranking
        the union -- a reader takes ``results[0]`` as the winner, and with the
        best row in a LATER cell that is a different plan. The cross must come
        back in one descending order, as it did before the fold was extracted.
        """
        results = optimize.explore(
            'mortgage_structure',
            _cfg(loan=WITH_ROOM, refinance_options=(NO_CASH_OUT, REFI_80),
                 structure_options=(ALL_MORTGAGE, SPLIT_30)))
        net = [r['net_benefit'] for r in results]
        assert net == sorted(net, reverse=True), (
            f"the union is not ranked: first row {net[0]:,.0f}, best "
            f"{max(net):,.0f}")
        assert {r['structure_basis_id'] for r in results} >= {
            'no_cash_out', 'refi_80pct_ltv'}, "premise: more than one cell"
