"""Issue #140: the capital-loss carry-forward ledger.

A capital loss is recorded in taxable-basis (included) dollars once it is
allowed, then carried forward. It lowers the tax on a later gain, and NEVER
deducts against ordinary income. The pool falls only by what lowered a tax.

Carryback is deliberately out of scope: this is a forward-only projection.
"""

import os
import sys
import unittest
from dataclasses import replace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from capital_loss_carryforward import settle_year
import simulation_rules  # noqa: F401 -- populates RULES via rules_* imports
import rules_capital_loss  # noqa: F401  (registers the `capital_loss` rule)
from rule_registry import RULES, RuleContext, YearWorkingState

INCLUSION = 0.5


class TestSettleYear:
    """The pool at the end of a year, in includable dollars."""

    def test_an_allowed_loss_joins_the_pool(self):
        assert settle_year(opening_pool=10_000.0, used=0.0, added=20_000.0) == 30_000.0

    def test_the_pool_falls_by_what_lowered_a_tax(self):
        assert settle_year(opening_pool=10_000.0, used=8_000.0, added=0.0) == 2_000.0

    def test_a_year_that_uses_nothing_leaves_the_pool(self):
        assert settle_year(opening_pool=25_000.0, used=0.0, added=0.0) == 25_000.0

    def test_this_years_loss_does_not_replace_what_was_used(self):
        assert settle_year(opening_pool=10_000.0, used=10_000.0, added=5_000.0) == 5_000.0

    @pytest.mark.parametrize('amounts', [(-1.0, 0.0, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, -1.0)])
    def test_a_negative_amount_is_refused(self, amounts):
        with pytest.raises(ValueError, match='negative'):
            settle_year(*amounts)

    def test_using_more_than_the_pool_held_is_refused(self):
        with pytest.raises(ValueError, match='used 11000.0 of losses of 10000.0'):
            settle_year(opening_pool=10_000.0, used=11_000.0, added=0.0)


class TestCapitalLossRule(unittest.TestCase):
    """The registered `capital_loss` rule: the pool falls by what the pricing
    layer sheltered and grows by the losses allowed. Driven directly, as the
    epic-#795 bite tests drive their registered rules."""

    @staticmethod
    def _ctx(inclusion=INCLUSION):
        from simulation_config import SimulationConfig
        cfg = SimulationConfig.from_dict({
            'assumptions': {'start_year': 2026, 'investment_return': 0.05,
                            'inflation': 0.02, 'horizon_age': 95},
            'property': {'house_value': 500000, 'mortgage_balance': 0,
                         'margin_available': 0, 'ltv_max': 0.80,
                         'amortization_years': 25, 'mortgage_rate': 0.045},
            'family': {'members': [{'role': 'primary', 'id': 'p',
                                    'birth_date': '1976-01-01'}],
                       'children': []},
            'accounts': {},
            'tax': {'province': 'qc'},
        })
        cfg.capital_gains_inclusion = inclusion
        return RuleContext(
            year=0, calendar_year=2026, allocations={}, config=cfg,
            investment_return=0.0, mortgage_rate=0.0, heloc_rate=0.0,
            mortgage_data=None, use_readvanceable=False, deduct_later=False,
            primary_marginal_rate=0.0, spouse_marginal_rate=0.0, resp_data=None,
            fhsa_contribution=0.0, rrsp_annual_limit=None,
            tfsa_annual_limit=None, fhsa_annual_limit=None,
            non_reg_after_tax_return=None, cpp_income=0.0, oas_income=0.0,
            pension_income=0.0, drawdown_order=None,
            rrif_min_rate_primary=0.0, rrif_min_rate_spouse=0.0,
            drawdown_net_target=0.0, retiree_marginal_rate=0.0,
            drawdown_bracket_target=None, drawdown_other_taxable_income=0.0)

    def test_an_allowed_loss_grows_the_pool(self):
        # $40k raw loss -> $20k includable added.
        ws = YearWorkingState(year=0)
        ws.capital_loss_allowed = {'primary': 40_000.0}
        fired = RULES['capital_loss'](ws, self._ctx())
        assert ws.new_capital_loss_carryforward == {'primary': pytest.approx(20_000.0)}
        assert ws.capital_loss_added == {'primary': pytest.approx(20_000.0)}
        assert fired is True

    def test_an_inclusion_rate_out_of_range_is_refused(self):
        for bad in (-0.1, 1.5):
            with pytest.raises(ValueError, match='inclusion rate out of range'):
                RULES['capital_loss'](YearWorkingState(year=0), self._ctx(inclusion=bad))

    def test_one_sales_gain_does_not_hide_anothers_loss(self):
        # A loan prepayment sells at a loss of 30,000. The borrowed portfolio's
        # gain of 20,000 paid its full tax, so the whole loss is held.
        ws = YearWorkingState(year=0)
        ws.loan_prepayment_realized_gain = -30_000.0
        ws.sm_unwind_realized_gain = 20_000.0
        ws.sale_losses = [{'owner': 'primary', 'amount': 30_000.0, 'sold': 50_000.0, 'account': 'non_reg'}]
        RULES['superficial_loss'](ws, self._ctx())
        assert ws.superficial_loss_pended == 30_000.0
        assert ws.capital_loss_allowed == {'primary': 0.0}

    def test_pricing_consumed_slice_is_settled_once(self):
        # The withdrawal's price used $6k of the $10k pool, for a taxable gain
        # of $6k. No gain is left for the other $4k, so it stays.
        from countries.canada.withdrawal_tax import Income
        ws = YearWorkingState(year=0)
        ws.drawdown_realized_capital_gain = 12_000.0
        ws.drawdown_income_by_owner = {
            'primary': Income(taxable_gains=6_000.0, losses_carried_forward=6_000.0)}
        ws.opening_capital_loss_carryforward = {'primary': 10_000.0}
        ws.cg_loss_offset_used = {'primary': 6_000.0}
        fired = RULES['capital_loss'](ws, self._ctx())
        assert ws.new_capital_loss_carryforward == {'primary': pytest.approx(4_000.0)}
        assert ws.capital_loss_added == {'primary': 0.0}
        assert ws.capital_loss_refund == 0.0
        assert fired is True

    def test_a_sale_that_used_more_than_the_pool_is_refused(self):
        # A price took $16k off a taxable gain, and the pool holds $10k.
        from countries.canada.withdrawal_tax import Income
        ws = YearWorkingState(year=0)
        ws.sale_income_by_owner = {'primary': Income(taxable_gains=50_000.0, losses_carried_forward=16_000.0)}
        ws.opening_capital_loss_carryforward = {'primary': 10_000.0}
        ws.cg_loss_offset_used = {'primary': 16_000.0}
        ctx = replace(self._ctx(), year_brackets=[{'min': 0, 'max': None, 'rate': 0.30}])
        with pytest.raises(ValueError, match="primary's sales used past losses that they don't have, "
                                             "which lowered their tax by 1800.0"):
            RULES['capital_loss'](ws, ctx)

    def test_empty_pool_no_dispositions_is_a_strict_noop(self):
        # The golden path: nothing realized, nothing carried -> 0.0/0.0,
        # rule reports not-fired (DP#32: a strict no-op, byte-identical).
        ws = YearWorkingState(year=0)
        fired = RULES['capital_loss'](ws, self._ctx())
        assert ws.new_capital_loss_carryforward == {}
        assert ws.capital_loss_added == {}
        assert fired is False


class TestPersistenceAndSurfacing(unittest.TestCase):
    """The pool persists into jurisdiction_state['canada']
    ['capital_loss_carryforward'] and surfaces on YearResult."""

    def _sale_run(self, seeded_pool):
        """Run one year of the #956-bite-B cottage-sale household (the same
        shape the #584 registry sweep's Scenario M/P use) with an optional
        seeded opening pool; return (YearResult, post-year state)."""
        from simulation_config import SimulationConfig
        from simulation_state import (
            SimState,
            simulate_year_pure, _build_year_inputs,
        )
        from canada_state_accessors import _default_canada_state
        from test_issue_584_rules_registry import (
            _default_tax_provider_combined_brackets)
        from test_golden_trajectory_581 import golden_household_config
        cfg_dict = golden_household_config()
        cfg_dict.setdefault('properties', []).append({
            'id': 'cottage',
            'kind': 'recreational',
            'net_equity': 200_000.0,
            'value_share': 500_000.0,
            'secured_share': 300_000.0,
            'acb_share': 400_000.0,       # a $100k accrued gain
            'sale': {
                'year': 2026,
                'selling_costs': 25_000.0,
                'owner_roles': {'primary': 0.5, 'spouse': 0.5},
                'designated_principal_residence_years': [],
            },
        })
        cfg = SimulationConfig.from_dict(cfg_dict)
        canada = dict(_default_canada_state())
        if seeded_pool:
            canada['capital_loss_carryforward'] = {'primary': seeded_pool}
        state = SimState(jurisdiction_state={'canada': canada})
        result, new_state = simulate_year_pure(
            state=state,
            year=0,
            inputs=_build_year_inputs(
                calendar_year=2026,
                allocations={'_primary_income': 130_000, '_spouse_income': 50_000,
                             '_annual_savings': 0},
                config=cfg, investment_return=0.0,
                primary_marginal_rate=0.40, spouse_marginal_rate=0.20,
                year_brackets=_default_tax_provider_combined_brackets()
            ),
        )
        return result, new_state

    def test_a_property_sale_gets_back_the_tax_that_the_pool_covers(self):
        # Each spouse has half of the $50k taxable gain. The first adult's pool
        # covers their $25k, and the other $5k carries forward (#828).
        without, _ = self._sale_run(seeded_pool=0.0)
        result, new_state = self._sale_run(seeded_pool=30_000.0)
        assert result.sale_disposition_tax == without.sale_disposition_tax
        assert result.capital_loss_refund > 0
        assert result.total_assets == pytest.approx(
            without.total_assets + result.capital_loss_refund)
        assert result.capital_loss_carryforward == 5_000.0
        assert (new_state.jurisdiction_state['canada']
                ['capital_loss_carryforward']) == {'primary': 5_000.0}

    def test_no_pool_no_dispositions_surfaces_zeros(self):
        # The golden path: nothing realized, nothing carried -- every new
        # YearResult field reads 0.0 and the persisted pool stays 0.0.
        result, new_state = self._sale_run(seeded_pool=0.0)
        assert result.capital_loss_carryforward == 0.0
        assert result.capital_loss_added == 0.0
        assert result.capital_loss_offset_priced == 0.0
        assert (new_state.jurisdiction_state['canada']
                ['capital_loss_carryforward']) == {}


class TestWaterfallUnfloored(unittest.TestCase):
    """Issue #140: the two `max(0.0, ...)` floors are unfloored so the
    signed loss reaches the tax path. The floor now sits on the TAX (a loss
    never writes a check -- no carryback, never against ordinary income),
    never on the GAIN (which flows signed to the ledger)."""

    def test_capital_gains_cost_loss_flows_signed_tax_stays_zero(self):
        from liquidation_waterfall import capital_gains_cost
        cost = capital_gains_cost(-0.2, 0.5, 0.40)
        net, tax, gain = cost(50_000)
        # $50k gross from a pot 20% below ACB: a genuine $10k raw loss,
        # signed all the way (unfloored); the tax is floored at 0, not the
        # gain -- and never negative (no carryback, no ordinary-income
        # deduction).
        assert gain == pytest.approx(-10_000.0)
        assert tax == 0.0
        assert net == pytest.approx(50_000.0)

    def test_capital_gains_cost_gain_unchanged(self):
        from liquidation_waterfall import capital_gains_cost
        cost = capital_gains_cost(0.2, 0.5, 0.40)
        net, tax, gain = cost(50_000)
        assert gain == pytest.approx(10_000.0)
        assert tax == pytest.approx(10_000.0 * 0.5 * 0.40)
        assert net == pytest.approx(50_000.0 - tax)

    def test_solvency_realized_gain_nets_the_loss(self):
        from liquidation_waterfall import (
            LiquidationSource, capital_gains_cost, identity_cost,
            run_waterfall)
        # A $10k shortfall funded entirely from a below-ACB non-reg pot:
        # every step's realized gain is a signed loss, so the signed net
        # (solvency_realized_gain's new semantics) is negative while the
        # loss-side report matches it.
        sources = [
            LiquidationSource('non_reg', 100_000.0,
                              capital_gains_cost(-0.2, 0.5, 0.40)),
        ]
        result = run_waterfall(10_000, sources)
        assert result.ruined is False
        signed_net = sum(step.realized_gain for step in result.steps)
        loss_side = sum(min(0.0, step.realized_gain) for step in result.steps)
        assert signed_net < 0.0
        assert signed_net == loss_side  # every step is a loss


class TestDrawdownPricingSeam(unittest.TestCase):
    """The carry-forward pool's cash value: the non-reg draw's lead tax-free
    slice in plan_drawdown_net (cg_loss_offset)."""

    def test_lead_slice_delivered_tax_free(self):
        from _planner import plan_from_numbers as plan_drawdown_net
        # Non-reg pot at 100k with a 50k ACB (gain_frac 0.5); inclusion
        # 0.5 -> every gross dollar is 0.25 taxable. A $10k net need from a
        # $5k includable offset: the whole draw lands in the lead tax-free
        # slice -- nothing recognized as taxable income, and the consumed
        # offset is exactly the draw's taxable slice.
        canada = {'tfsa_primary_balance': 0}
        plan = plan_drawdown_net(
            10_000, ['non_reg'], canada, non_reg_balance=100_000,
            non_reg_acb=50_000, marginal_rate=0.40,
            cg_loss_offset={'household': 5_000.0})
        assert plan.net_delivered == pytest.approx(10_000.0)
        assert plan.total_withdrawn == pytest.approx(10_000.0)
        assert plan.taxable_withdrawn == pytest.approx(0.0)
        assert plan.cg_loss_offset_used == {'household': pytest.approx(2_500.0)}
        # The gain is still REALIZED (sheltering is a tax effect, not an
        # erasure): 10k gross x 0.5 gain_frac.
        assert plan.realized_capital_gain == pytest.approx(5_000.0)

    def test_offset_capped_at_the_draws_taxable_slice(self):
        from _planner import plan_from_numbers as plan_drawdown_net
        # A larger pool than the draw needs: only the draw's taxable slice
        # is sheltered; the unused offset is NOT consumed.
        canada = {'tfsa_primary_balance': 0}
        plan = plan_drawdown_net(
            10_000, ['non_reg'], canada, non_reg_balance=100_000,
            non_reg_acb=50_000, marginal_rate=0.40,
            cg_loss_offset={'household': 50_000.0})
        assert plan.net_delivered == pytest.approx(10_000.0)
        assert plan.taxable_withdrawn == pytest.approx(0.0)
        assert plan.cg_loss_offset_used == {'household': pytest.approx(2_500.0)}

    def test_partial_shelter(self):
        from _planner import plan_from_numbers as plan_drawdown_net
        # A $1k includable offset shelters the FIRST $1k of the draw's
        # taxable slice; the rest is priced at the flat rate.
        canada = {'tfsa_primary_balance': 0}
        plan = plan_drawdown_net(
            10_000, ['non_reg'], canada, non_reg_balance=100_000,
            non_reg_acb=50_000, marginal_rate=0.40,
            cg_loss_offset={'household': 1_000.0})
        # Lead slice: 1k/0.25 = 4k gross delivers 4k tax-free. Remaining
        # 6k net at 1 - 0.25*0.40 = 0.90 net per gross -> 6,666.67 gross.
        assert plan.cg_loss_offset_used == {'household': pytest.approx(1_000.0)}
        assert plan.total_withdrawn == pytest.approx(4_000.0 + 20_000.0 / 3.0)
        assert plan.taxable_withdrawn == pytest.approx(20_000.0 / 3.0 * 0.25)
        assert plan.net_delivered == pytest.approx(10_000.0)

    def test_offset_larger_than_the_pot_exhausts_it_tax_free(self):
        # The offset covers the ENTIRE pot while the net need exceeds what the
        # pot can deliver, so the pot empties without any tax.
        from _planner import plan_from_numbers as plan_drawdown_net
        canada = {'tfsa_primary_balance': 0}
        plan = plan_drawdown_net(
            20_000, ['non_reg'], canada, non_reg_balance=10_000,
            non_reg_acb=5_000, marginal_rate=0.40,
            cg_loss_offset={'household': 10_000.0})
        assert plan.net_delivered == pytest.approx(10_000.0)
        assert plan.total_withdrawn == pytest.approx(10_000.0)
        assert plan.taxable_withdrawn == pytest.approx(0.0)
        # The sheltered slice is the draw's whole taxable slice: 10k gross at
        # gain_frac 0.5 x inclusion 0.5 = 2.5k includable.
        assert plan.cg_loss_offset_used == {'household': pytest.approx(2_500.0)}
        assert plan.realized_capital_gain == pytest.approx(5_000.0)

    def test_no_offset_is_byte_identical_to_pre_140(self):
        from _planner import plan_from_numbers as plan_drawdown_net
        canada = {'tfsa_primary_balance': 0}
        baseline = plan_drawdown_net(
            10_000, ['non_reg'], canada, non_reg_balance=100_000,
            non_reg_acb=50_000, marginal_rate=0.40)
        explicit_zero = plan_drawdown_net(
            10_000, ['non_reg'], canada, non_reg_balance=100_000,
            non_reg_acb=50_000, marginal_rate=0.40, cg_loss_offset={'household': 0.0})
        assert baseline.total_withdrawn == explicit_zero.total_withdrawn
        assert baseline.taxable_withdrawn == explicit_zero.taxable_withdrawn
        assert baseline.net_delivered == explicit_zero.net_delivered
        assert explicit_zero.cg_loss_offset_used == {}

