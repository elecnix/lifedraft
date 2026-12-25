"""Issue #570: federal non-capital losses from excess carrying charges.

The current year's ``deduction_value(0, amount)`` remains 0: there is no current
tax to save. The unused federal deduction instead becomes a dated non-capital
loss under ITA s.111(1)(a), usable through year Y+20. Only prospective carry-
forward is modelled: the input snapshot contains no pre-snapshot taxable-income
history against which the three-year carryback could be settled.

Quebec's Schedule L investment-expense carry-forward is a separate provincial
mechanism. These tests never use it as a substitute for the federal loss ledger.

All households are fabricated, round-numbered and role-named (DP#15).
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from tax_calculator import deduction_value, default_tax_provider


def _cfg(income_overrides=None, projection_years=1):
    """A working primary whose only deductible charge is drawn-margin interest."""
    member = {
        "role": "primary", "id": "p1", "birth_year": 1990,
        "retirement_age": 65, "gross_income": 0,
        "rrsp_room_accumulated": 0, "tfsa_room_accumulated": 0,
    }
    if income_overrides is not None:
        member["income_overrides"] = income_overrides
    return {
        "family": {"members": [member], "children": []},
        "property": {
            "house_value": 800_000, "mortgage_balance": 0,
            "margin_available": 400_000, "heloc_rate": 0.055,
            "mortgage_rate": 0.05, "ltv_max": 0.80,
            "amortization_years": 25,
        },
        "assumptions": {
            "start_year": 2026, "projection_years": projection_years,
            "investment_return": 0.0, "salary_growth": 0.0,
            "inflation": 0.0, "frozen_brackets": True,
        },
        "portfolio": {"accounts": {"non_reg": {
            "balance": 0, "cost_basis": 0,
            "composition": {"cdn_equity_pct": 0.6, "fixed_income_pct": 0.4},
            # No Schedule L income: Quebec's own carry-forward engages, but it
            # must not be reported as the federal non-capital loss.
            "yield": {"eligible_dividends": 0.0, "interest": 0.0},
        }}},
        "accounts": {"rrsp_annual_max": 0},
        "tax": {"province": "qc"},
    }


def _run(cfg_dict):
    """Drive the real FamilySimulation fold, never a rebuilt engine state."""
    cfg = SimulationConfig.from_dict(cfg_dict)
    return FamilySimulation(
        cfg, adapter=CanadaAdapter(cfg), use_readvanceable=False,
        deduct_later=False, lump_sum=400_000,
    ).run()


def _segments(*annual_incomes):
    """One calendar-year employment segment per supplied annual income."""
    return [{
        "kind": "employment", "amount": amount,
        "from": f"{2026 + index}-01-01",
        "to": f"{2027 + index}-01-01" if index + 1 < len(annual_incomes) else None,
    } for index, amount in enumerate(annual_incomes)]


class TestFederalLossReachesTheLiveFold:
    def test_zero_income_year_preserves_the_full_excess_with_its_vintage(self):
        rows = _run(_cfg())

        charge = rows[0].margin_deductible_interest
        assert rows[0].primary_income == 0.0
        assert charge > 0.0
        assert (rows[0].readvance_tax_savings
                + rows[0].traced_borrowing_tax_savings) == 0.0
        assert rows[0].federal_non_capital_loss_created == pytest.approx(charge)
        assert rows[0].federal_non_capital_loss_deducted == 0.0
        assert rows[0].federal_non_capital_losses == [
            {"year": 2026, "amount": pytest.approx(charge)}
        ]
        assert rows[0].federal_non_capital_loss_carryforward == pytest.approx(
            charge)
        # The provincial Schedule L remainder remains distinct and observable.
        assert rows[0].sm_qc_carry_forward == pytest.approx(charge)

    def test_next_year_consumes_the_loss_at_the_slices_actually_removed(self):
        rows = _run(_cfg(_segments(0, 100_000), projection_years=2))
        loss = rows[0].federal_non_capital_loss_created
        row = rows[1]
        current_charge = row.margin_deductible_interest
        residual_income = row.primary_income - current_charge
        assert 0 < loss < residual_income

        assert row.federal_non_capital_loss_deducted == pytest.approx(loss)
        assert row.federal_non_capital_loss_created == 0.0
        assert row.federal_non_capital_losses == []
        assert row.federal_non_capital_loss_carryforward == 0.0

        federal, quebec = default_tax_provider().get_split_brackets(
            2026, province="qc")
        expected_current = (
            deduction_value(row.primary_income, current_charge, federal)
            + deduction_value(row.primary_income, row.sm_qc_deductible, quebec)
        )
        expected_prior = deduction_value(residual_income, loss, federal)
        actual = row.readvance_tax_savings + row.traced_borrowing_tax_savings
        assert actual == pytest.approx(expected_current + expected_prior)
        assert expected_prior > 0.0

    def test_partial_use_keeps_the_same_vintage_until_a_later_year(self):
        rows = _run(_cfg(
            _segments(0, 30_000, 100_000), projection_years=3))
        original = rows[0].federal_non_capital_loss_created
        partial = rows[1]
        residual_income = partial.primary_income - partial.margin_deductible_interest
        expected_used = min(original, residual_income)
        assert 0 < expected_used < original

        assert partial.federal_non_capital_loss_deducted == pytest.approx(
            expected_used)
        assert partial.federal_non_capital_losses == [{
            "year": 2026,
            "amount": pytest.approx(original - expected_used),
        }]
        assert rows[2].federal_non_capital_loss_deducted == pytest.approx(
            original - expected_used)
        assert rows[2].federal_non_capital_losses == []


class TestFederalLossLedger:
    """Unit tests for the pure arithmetic; composition is tested above (DP#11)."""

    def test_current_year_zero_saving_creates_a_loss_instead(self):
        brackets = [{"min": 0.0, "max": None, "rate": 0.50}]
        assert deduction_value(0, 3_290, brackets) == 0.0

        from countries.canada.non_capital_loss import settle_year
        settled = settle_year([], 2026, current_deduction=3_290,
                              taxable_income=0)
        assert settled.current_used == 0.0
        assert settled.prior_used == 0.0
        assert settled.created == 3_290
        assert settled.expired == 0.0
        assert settled.closing == [{"year": 2026, "amount": 3_290}]

    def test_twentieth_forward_year_is_claimable(self):
        from countries.canada.non_capital_loss import settle_year
        settled = settle_year(
            [{"year": 2026, "amount": 3_290}], 2046,
            current_deduction=0, taxable_income=5_000)
        assert settled.prior_used == 3_290
        assert settled.expired == 0.0
        assert settled.closing == []

    def test_twenty_first_forward_year_expires_loudly_in_the_ledger(self):
        from countries.canada.non_capital_loss import settle_year
        settled = settle_year(
            [{"year": 2026, "amount": 3_290}], 2047,
            current_deduction=0, taxable_income=5_000)
        assert settled.prior_used == 0.0
        assert settled.expired == 3_290
        assert settled.closing == []

    def test_oldest_loss_is_used_first_and_current_excess_is_booked_last(self):
        from countries.canada.non_capital_loss import settle_year
        settled = settle_year(
            [{"year": 2025, "amount": 2_000},
             {"year": 2026, "amount": 3_000}],
            2027, current_deduction=2_500, taxable_income=4_000)
        assert settled.current_used == 2_500
        assert settled.prior_used == 1_500
        assert settled.created == 0.0
        assert settled.closing == [
            {"year": 2025, "amount": 500},
            {"year": 2026, "amount": 3_000},
        ]

        no_room = settle_year(
            settled.closing, 2028, current_deduction=5_000,
            taxable_income=5_000)
        assert no_room.prior_used == 0.0
        assert no_room.created == 0.0
        assert no_room.closing == settled.closing

        new_loss = settle_year(
            no_room.closing, 2029, current_deduction=6_000,
            taxable_income=5_000)
        assert new_loss.created == 1_000
        assert new_loss.closing[-1] == {"year": 2029, "amount": 1_000}

    def test_cpp_pension_capacity_is_populated_before_charge_settlement(self):
        """A retiree whose income is CPP+pension has no rental slice. The
        cpp+pension field is written by retirement_income (first in RULE_ORDER)
        before sm_interest reads it, so the charge is absorbed and no loss is
        manufactured."""
        from test_issue_1033_deduction_through_taxable_income import _retiree_cfg
        from test_issue_1033_deduction_through_taxable_income import _run as _run_retiree

        rows = _run_retiree(_retiree_cfg())
        assert any(r.margin_deductible_interest > 0 for r in rows), (
            "premise: the CPP+pension retiree must have a deductible charge")
        assert any(r.cpp_income + r.pension_income > 0 for r in rows)
        for row in rows:
            assert row.federal_non_capital_loss_created == 0.0, (
                f"year {row.year}: retirement_income must populate the "
                f"cpp+pension capacity before sm_interest settles the charge")

    def test_no_capacity_does_not_consume_a_prior_loss(self):
        from countries.canada.non_capital_loss import settle_year
        opening = [{"year": 2025, "amount": 30_000.0}]
        settled = settle_year(opening, 2026, current_deduction=0.0,
                              taxable_income=0.0)
        assert settled.prior_used == 0.0
        assert settled.closing == opening

    def test_created_and_expired_can_match_without_being_the_same_vintage(self):
        """The example's terminal row creates 1,090.95 and expires 1,090.95.
        Those are two different vintages: the year-2055 loss reaches Y+21 while
        the same-sized year-2076 excess is created. The closing ledger keeps the
        new vintage."""
        from countries.canada.non_capital_loss import settle_year
        settled = settle_year(
            [{"year": 2055, "amount": 1_090.9483626644087}], 2076,
            current_deduction=1_090.9483626644087, taxable_income=0.0)
        assert settled.created == 1_090.9483626644087
        assert settled.expired == 1_090.9483626644087
        assert settled.closing == [
            {"year": 2076, "amount": 1_090.9483626644087}
        ]

    @pytest.mark.parametrize("kwargs", [
        {"current_deduction": -1, "taxable_income": 0},
        {"current_deduction": 0, "taxable_income": -1},
        {"current_deduction": 0, "taxable_income": 0,
         "carryforward_years": -1},
        {"current_deduction": float('nan'), "taxable_income": 0},
        {"current_deduction": float('inf'), "taxable_income": 0},
        {"current_deduction": 0, "taxable_income": float('nan')},
        {"current_deduction": 0, "taxable_income": float('inf')},
    ])
    def test_negative_or_non_finite_inputs_are_refused(self, kwargs):
        from countries.canada.non_capital_loss import settle_year
        with pytest.raises(ValueError, match="must be >= 0"):
            settle_year([], 2026, **kwargs)

    @pytest.mark.parametrize("opening", [
        [{"amount": 100}],
        [{"year": 2026}],
        [{"year": "2026", "amount": 100}],
        [{"year": 2026, "amount": "100"}],
        [{"year": 2026, "amount": -100}],
        [{"year": 2026, "amount": float('nan')}],
        [{"year": 2026, "amount": float('inf')}],
        [{"year": 2027, "amount": 100}],
    ])
    def test_malformed_or_impossible_vintages_are_refused(self, opening):
        from countries.canada.non_capital_loss import settle_year
        with pytest.raises(ValueError):
            settle_year(opening, 2026, current_deduction=0,
                        taxable_income=0)


class TestLaterRulesSeeTheFederalLoss:
    def test_prior_loss_is_routed_against_rental_income_in_retirement(self):
        """An opening vintage consumed against rental income must produce the
        actual FEDERAL bracket-fill saving through the drawdown route, not the
        combined federal+provincial rate the current charge earns."""
        from dataclasses import replace

        from test_issue_142_management_fee_deduction import _ctx

        from rule_registry import YearWorkingState
        from rules_drawdown import apply_retirement_drawdown
        from tax_calculator import deduction_value, default_tax_provider

        federal, _provincial = default_tax_provider().get_split_brackets(
            2026, province='qc')
        ctx = replace(_ctx(SimulationConfig(), retired=True,
                           taxable_income=50_000),
                      year_brackets=default_tax_provider().get_combined_brackets(
                          2026, 'qc'))
        ws = YearWorkingState()
        ws.sm_interest_deduction = 0.0
        ws.federal_non_capital_loss_deducted = 30_000.0
        ws.drawdown_other_taxable_income_primary = 0.0
        ws.drawdown_other_taxable_income = 0.0
        ws.drawdown_bracket_target_explicit = True
        ws.drawdown_net_target = 0.0

        apply_retirement_drawdown(ws, ctx)
        assert ws.federal_non_capital_loss_nondrawdown_tax_saving == \
            pytest.approx(deduction_value(50_000.0, 30_000.0, federal))
        assert ws.federal_non_capital_loss_nondrawdown_tax_saving > 0.0
        # The current-charge channel is separate and empty here.
        assert ws.sm_interest_nondrawdown_tax_saving == 0.0

    def test_prior_loss_retirement_routing_without_federal_split_is_refused(
            self, monkeypatch):
        from dataclasses import replace

        from test_issue_142_management_fee_deduction import _ctx

        import rules_leverage
        from rule_registry import YearWorkingState
        from rules_drawdown import apply_retirement_drawdown

        monkeypatch.setattr(
            rules_leverage, '_year_split_brackets_for',
            lambda _ctx: (None, None))
        ctx = replace(_ctx(SimulationConfig(), retired=True,
                           taxable_income=50_000), year_brackets=[])
        ws = YearWorkingState()
        ws.federal_non_capital_loss_deducted = 30_000.0
        ws.drawdown_other_taxable_income_primary = 0.0
        ws.drawdown_other_taxable_income = 0.0
        ws.drawdown_bracket_target_explicit = True
        ws.drawdown_net_target = 0.0

        with pytest.raises(ValueError, match='federal split'):
            apply_retirement_drawdown(ws, ctx)

    def test_no_split_does_not_raise_when_no_prior_slice_remains(
            self, monkeypatch):
        """A current remainder that consumes all rental income leaves zero
        prior slice to value, so a missing federal split must not abort a year
        where there is nothing federal to price."""
        from dataclasses import replace

        from test_issue_142_management_fee_deduction import _ctx

        import rules_leverage
        from rule_registry import YearWorkingState
        from rules_drawdown import apply_retirement_drawdown

        monkeypatch.setattr(
            rules_leverage, '_year_split_brackets_for',
            lambda _ctx: (None, None))
        ctx = replace(_ctx(SimulationConfig(), retired=True,
                           taxable_income=50_000), year_brackets=None)
        ws = YearWorkingState()
        ws.sm_interest_deduction = 50_000.0
        ws.federal_non_capital_loss_deducted = 30_000.0
        ws.drawdown_other_taxable_income_primary = 0.0
        ws.drawdown_other_taxable_income = 0.0
        ws.drawdown_bracket_target_explicit = True
        ws.drawdown_net_target = 0.0

        apply_retirement_drawdown(ws, ctx)
        assert ws.federal_non_capital_loss_nondrawdown_tax_saving == 0.0

    def test_rent_only_retiree_routes_the_charge_instead_of_discarding_it(self):
        """The cpp+pension base is zero, but #1083 routes the remainder against
        rental income, so a $40k charge on $50k of rent is deducted, not booked
        as a loss or discarded. The ledger capacity counts that same field."""
        from dataclasses import replace

        from test_issue_142_management_fee_deduction import _ctx

        from countries.canada.non_capital_loss import settle_year
        from rule_registry import YearWorkingState
        from rules_drawdown import apply_retirement_drawdown
        from rules_leverage import _non_capital_loss_income_capacity
        from tax_calculator import deduction_value, default_tax_provider

        brackets = default_tax_provider().get_combined_brackets(2026, 'qc')
        ctx = replace(_ctx(SimulationConfig(), retired=True,
                           taxable_income=50_000), year_brackets=brackets)
        ws = YearWorkingState()
        ws.sm_interest_deduction = 40_000.0
        ws.drawdown_other_taxable_income_primary = 0.0
        ws.drawdown_other_taxable_income = 0.0
        ws.drawdown_bracket_target_explicit = True
        ws.drawdown_net_target = 0.0

        apply_retirement_drawdown(ws, ctx)
        expected = deduction_value(50_000.0, 40_000.0, brackets)
        assert expected > 0.0
        assert ws.sm_interest_nondrawdown_tax_saving == pytest.approx(expected)

        capacity = _non_capital_loss_income_capacity(ctx, ws)
        assert capacity == 50_000.0
        settled = settle_year([], 2026, current_deduction=40_000.0,
                              taxable_income=capacity)
        assert settled.created == 0.0

    def test_prior_loss_without_a_federal_split_is_refused(self, monkeypatch):
        """A federal-only loss cannot be valued on the COMBINED brackets: that
        would credit it at the provincial rate too. With no federal split, the
        rule must refuse loudly rather than book an overstated saving."""
        from dataclasses import replace

        from test_issue_142_management_fee_deduction import _ctx

        import rules_leverage
        from rule_registry import YearWorkingState

        monkeypatch.setattr(
            rules_leverage, '_year_split_brackets_for',
            lambda _ctx: (None, None))
        ctx = replace(_ctx(SimulationConfig(), taxable_income=10_000),
                      year_brackets=None)
        ws = YearWorkingState()
        ws.opening_federal_non_capital_losses = [
            {'year': 2025, 'amount': 1_000.0}]

        with pytest.raises(ValueError, match='federal split'):
            rules_leverage.apply_sm_interest(ws, ctx)

    def test_retirement_charge_absorbed_by_routed_income_is_not_a_loss(self):
        """No double capture: the retirement routing removes the charge from
        ``drawdown_other_taxable_income_primary``, and the SAME field is in the
        loss ledger's capacity. When that income absorbs the charge, no loss is
        booked for it, so it cannot relieve tax again next year."""
        from test_issue_1083_interest_routing import _retiree_with_rental_cfg
        from test_issue_1083_interest_routing import _run as _run_retiree

        rows = _run_retiree(_retiree_with_rental_cfg())
        assert any(r.margin_deductible_interest > 0 for r in rows), (
            "premise: the retiree must have a deductible margin charge")
        for row in rows:
            assert row.federal_non_capital_loss_created == 0.0, (
                f"year {row.year}: a charge absorbed by cpp/pension + rental "
                f"income was also booked as a loss")
            assert row.federal_non_capital_loss_deducted == 0.0

    def test_accumulation_uses_a_prior_loss_with_no_current_charge(self):
        from dataclasses import replace

        from test_issue_142_management_fee_deduction import _ctx

        from rule_registry import YearWorkingState
        from rules_leverage import apply_sm_interest

        ctx = replace(_ctx(SimulationConfig(), taxable_income=10_000),
                      year_brackets=default_tax_provider().get_combined_brackets(
                          2026, 'qc'))
        ws = YearWorkingState()
        ws.opening_federal_non_capital_losses = [
            {"year": 2025, "amount": 1_000.0}]
        federal, _ = default_tax_provider().get_split_brackets(
            2026, province='qc')
        assert apply_sm_interest(ws, ctx)
        assert ws.federal_non_capital_loss_deducted == 1_000.0
        assert ws.new_federal_non_capital_losses == []
        # Valued on the FEDERAL split, never the combined/flat rate.
        assert ws.traced_borrowing_tax_savings == pytest.approx(
            deduction_value(10_000.0, 1_000.0, federal))
        # The retirement-only routing field stays untouched in accumulation.
        assert ws.federal_non_capital_loss_nondrawdown_tax_saving == 0.0

    def test_prior_loss_does_not_reduce_combined_priced_draw_base(self):
        """A federal-only s.111(1) loss may not shelter provincial tax on a
        draw priced with combined brackets. It is therefore not subtracted from
        the cpp+pension draw base; that base only takes the CURRENT charge."""
        from test_issue_142_management_fee_deduction import _ctx

        from rule_registry import YearWorkingState
        from rules_drawdown import apply_retirement_drawdown

        ws = YearWorkingState()
        ws.sm_interest_deduction = 0.0
        ws.federal_non_capital_loss_deducted = 3_290.0
        ws.drawdown_other_taxable_income = 5_000.0
        ws.drawdown_other_taxable_income_primary = 5_000.0
        ws.drawdown_bracket_target_explicit = True
        ws.drawdown_net_target = 0.0

        apply_retirement_drawdown(ws, _ctx(SimulationConfig(), retired=True))
        assert ws.drawdown_other_taxable_income_primary == 5_000.0
        assert ws.drawdown_other_taxable_income == 5_000.0
        assert ws.federal_non_capital_loss_nondrawdown_tax_saving == 0.0


    def test_retirement_does_not_consume_prior_loss_against_combined_base(self):
        from dataclasses import replace

        from test_issue_142_management_fee_deduction import _ctx

        from rule_registry import YearWorkingState
        from rules_leverage import apply_sm_interest

        ctx = replace(_ctx(SimulationConfig(), retired=True), year_brackets=None)
        ws = YearWorkingState()
        ws.opening_federal_non_capital_losses = [
            {"year": 2025, "amount": 1_000.0}]
        ws.drawdown_other_taxable_income_primary = 10_000.0
        # No prologue (rental/loan) income: the federal-only loss cannot be
        # valued against the combined-priced cpp+pension base, so it stays.
        assert not apply_sm_interest(ws, ctx)
        assert ws.federal_non_capital_loss_deducted == 0.0
        assert ws.new_federal_non_capital_losses == [
            {"year": 2025, "amount": 1_000.0}]
        assert ws.traced_borrowing_tax_savings == 0.0
        assert ws.readvance_tax_savings == 0.0

    def test_prior_loss_does_not_reduce_the_combined_draw_base(self):
        from test_issue_142_management_fee_deduction import _ctx

        from rule_registry import YearWorkingState
        from rules_drawdown import apply_retirement_drawdown

        ws = YearWorkingState()
        ws.sm_interest_deduction = 0.0
        ws.federal_non_capital_loss_deducted = 3_290.0
        ws.drawdown_other_taxable_income = 4_000.0
        ws.drawdown_other_taxable_income_primary = 4_000.0
        ws.drawdown_bracket_target_explicit = True

        apply_retirement_drawdown(ws, _ctx(SimulationConfig(), retired=True))
        assert ws.drawdown_other_taxable_income_primary == pytest.approx(4_000.0)
        assert ws.drawdown_other_taxable_income == pytest.approx(4_000.0)
        assert ws.federal_non_capital_loss_nondrawdown_tax_saving == 0.0

    def test_amt_receives_the_non_capital_loss_deduction(self, monkeypatch):
        from test_issue_142_management_fee_deduction import _ctx

        import countries.canada.amt as amt_module
        from rule_registry import YearWorkingState
        from rules_amt import apply_amt

        captured = {}

        def fake_total_tax_with_amt(**kwargs):
            captured.update(kwargs)
            return {
                "amt_surcharge": 0.0, "minimum_amount": 0.0,
                "adjusted_income": kwargs["taxable_income"],
            }

        monkeypatch.setattr(
            amt_module, "total_tax_with_amt", fake_total_tax_with_amt)
        ws = YearWorkingState()
        ws.drawdown_taxable = 100_000.0
        ws.federal_non_capital_loss_deducted = 3_290.0
        apply_amt(ws, _ctx(SimulationConfig(), retired=True))

        assert captured["non_capital_loss_deducted"] == 3_290.0
        # s.111(1) loss is a DEDUCTION: regular taxable income and the AMT
        # benchmark must see 100,000 - 3,290, not the pre-loss 100,000.
        assert captured["taxable_income"] == pytest.approx(96_710.0)

    def test_amt_adds_back_only_the_loss_dollars_actually_deducted(
            self, monkeypatch):
        from test_issue_142_management_fee_deduction import _ctx

        import countries.canada.amt as amt_module
        from rule_registry import YearWorkingState
        from rules_amt import apply_amt

        captured = {}

        def fake_total_tax_with_amt(**kwargs):
            captured.update(kwargs)
            return {
                "amt_surcharge": 0.0, "minimum_amount": 0.0,
                "adjusted_income": kwargs["taxable_income"],
            }

        monkeypatch.setattr(
            amt_module, "total_tax_with_amt", fake_total_tax_with_amt)
        ws = YearWorkingState()
        ws.drawdown_taxable = 400_000.0
        ws.federal_non_capital_loss_deducted = 1_000_000.0
        apply_amt(ws, _ctx(SimulationConfig(), retired=True))

        assert captured["taxable_income"] == 0.0
        assert captured["non_capital_loss_deducted"] == pytest.approx(400_000.0)
