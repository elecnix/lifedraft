"""Issue #195: a household without a declared budget still pays what it owes.

The yearly cash check once stopped before it charged anything when
``household_budget.annual_living_costs`` was missing. These bills were then never
paid, while the assets that they buy still counted:

  - #696  a dated property purchase (net equity and closing costs),
  - #1010 the yearly carrying costs of a second property,
  - #760  dated ``expense_segments``,
  - #142  management fees.

Since #648 the check runs every year.

All fixtures use fabricated ids and round numbers, role-based names
(DP#4/DP#15 -- no personal data, ever). Every scenario drives the live fold
(`FamilySimulation.run()`), never hand-built engine state (DP#11).
"""

import copy
import dataclasses
import os
import sys
import unittest

from liquidation_waterfall import summarize_solvency

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig


# ============================================================================
# A compact accumulation household that runs a REAL shortfall every year, so
# every charged outflow must be funded through the liquidation waterfall and
# therefore necessarily bites the balance sheet. Fabricated round numbers
# (DP#15); roles only (DP#4).
#
# Why the shortfall pressure: when the solvency identity is solvent
# (required <= available) it charges nothing but paper -- the waterfall never
# fires. Sizing the savings sweep near/above after-tax income guarantees the
# identity must liquidate real accounts every year, so a stranded outflow
# shows up as money that never leaves (delta 0 on main) and a repaired gate
# shows up as a real, compounding drag.
# ============================================================================

START_YEAR = 2026
HORIZON_YEARS = 12          # 2026..2037, primary age 40..51: never retires
PURCHASE_YEAR = 2031
PURCHASE_INDEX = PURCHASE_YEAR - START_YEAR   # results[5]

GROSS_INCOME = 120_000
SAVINGS_RATE = 0.80         # forces a shortfall every year (see above)
COTTAGE_NET_EQUITY = 200_000
CARRYING_ANNUAL = 5_000
PURCHASE_NET_EQUITY = 60_000
PURCHASE_CLOSING = 10_000
NON_REG_BALANCE = 400_000
NON_REG_ACB = 200_000


def _household(properties=None):
    cfg = {
        "family": {
            "members": [
                {"role": "primary", "birth_year": 1986, "retirement_age": 75,
                 "gross_income": GROSS_INCOME, "cpp_monthly_estimated": 0,
                 "rrsp_room_accumulated": 0, "tfsa_room_accumulated": 0},
            ],
            "children": [],
        },
        "property": {"house_value": 500_000, "mortgage_balance": 0,
                     "margin_available": 0, "mortgage_rate": 0.05,
                     "ltv_max": 0.80, "amortization_years": 25},
        # Internal-config property shape (the mapped form
        # input_contract._map_owned_properties produces): the household owns
        # 100%, so equity and annual amounts pass at the identity.
        "properties": properties or [],
        "assumptions": {"start_year": START_YEAR,
                        "projection_years": HORIZON_YEARS,
                        "investment_return": 0.06, "salary_growth": 0.0,
                        "inflation": 0.0, "frozen_brackets": True},
        "portfolio": {"accounts": {"non_reg": {
            "balance": NON_REG_BALANCE, "cost_basis": NON_REG_ACB,
            "composition": {"cdn_equity_pct": 0.6, "fixed_income_pct": 0.4},
            "yield": {"eligible_dividends": 0.015, "interest": 0.01}}}},
        "accounts": {"rrsp_annual_max": 0},
        # Deliberately NO household_budget key: living_costs is undeclared, and
        # every outflow below must still be charged.
        "savings": {"rate": SAVINGS_RATE},
        "tax": {"province": "qc"},
    }
    return cfg


def _cottage(carrying_costs=None):
    prop = {"id": "cottage_a", "kind": "recreational",
            "net_equity": COTTAGE_NET_EQUITY,
            "owner_roles": {"primary": 1.0, "spouse": 0.0}}
    if carrying_costs is not None:
        prop["carrying_costs"] = {"annual_amount": carrying_costs}
    return prop


def _bought_property():
    return {"id": "bought_a", "kind": "recreational",
            "net_equity": PURCHASE_NET_EQUITY,
            "owner_roles": {"primary": 1.0, "spouse": 0.0},
            "purchase": {"year": PURCHASE_YEAR,
                         "closing_costs": PURCHASE_CLOSING}}


def _run(cfg):
    sim_cfg = SimulationConfig.from_dict(copy.deepcopy(cfg))
    sim = FamilySimulation(sim_cfg, adapter=CanadaAdapter(sim_cfg),
                           use_readvanceable=False, deduct_later=False)
    return sim.run()


def _run_declared_living_costs(cfg, living_costs):
    """The same household WITH a declared living-costs budget -- the control
    that shows the solvency identity charges these outflows when engaged."""
    cfg = copy.deepcopy(cfg)
    cfg["household_budget"] = {"living_costs": living_costs}
    return _run(cfg)


class TestCarryingCostsChargedWithoutLivingCosts(unittest.TestCase):
    """#1010 carrying costs in a household that declares NO living costs.

    The cottage's equity lands on the balance sheet either way; the $5k/yr
    carrying cost must leave too. On main it never does: the household ends
    richer for owning a costing asset -- money invented from nothing.
    """

    def setUp(self):
        self.with_costs = _run(_household([_cottage(CARRYING_ANNUAL)]))
        self.without_costs = _run(_household([_cottage()]))

    def test_carrying_cost_charged_every_year_of_ownership(self):
        """The carrying cost must appear in the identity's spending outflow
        in every year of the ownership window -- unconditionally, not only
        when a living-costs budget happens to be declared."""
        for r in self.with_costs:
            self.assertGreaterEqual(
                r.solvency_spending_outflow, CARRYING_ANNUAL - 1e-6,
                f"year {r.year}: solvency_spending_outflow "
                f"{r.solvency_spending_outflow!r} does not include the "
                f"declared ${CARRYING_ANNUAL}/yr carrying cost -- the #195 "
                f"gate dropped a real third-party outflow")

    def test_total_charged_over_the_fold_covers_the_declared_costs(self):
        expected = CARRYING_ANNUAL * HORIZON_YEARS
        charged = sum(r.solvency_spending_outflow
                      for r in self.with_costs)
        self.assertGreaterEqual(
            charged, expected - 1e-6,
            f"charged {charged!r} over the fold; the declared "
            f"{expected!r} of carrying costs never left the household")

    def test_money_is_conserved_terminal_wealth_is_lower_with_costs(self):
        """End-to-end conservation across the fold: a household paying
        $5k/yr it cannot absorb from income must end with strictly less
        than its cost-free twin. On main the two trajectories are
        byte-identical (delta 0.0): the cost is stranded, the asset is free.

        Quantitative, not directional: the terminal delta must be at least
        the ACCUMULATED declared outflows ($5k x 12 = $60k) -- every charged
        dollar leaves before it can compound, so it can only cost the
        household its face value or more by the fold's end (measured:
        compounding plus liquidation drag put it well above). A gate that
        charged $1 of the $60k stream would pass a sign test and still be
        badly wrong; this bound fails it.
        """
        delta = (self.without_costs[-1].total_assets
                 - self.with_costs[-1].total_assets)
        self.assertLess(
            self.with_costs[-1].total_assets,
            self.without_costs[-1].total_assets,
            f"terminal total_assets identical-or-higher with a declared "
            f"${CARRYING_ANNUAL}/yr carrying cost "
            f"({self.with_costs[-1].total_assets!r} vs "
            f"{self.without_costs[-1].total_assets!r}): the household ended "
            f"richer for owning a costing asset -- money invented "
            f"from nothing (#195)")
        self.assertGreaterEqual(
            delta, CARRYING_ANNUAL * HORIZON_YEARS - 1e-6,
            f"terminal delta {delta!r} is below the accumulated declared "
            f"carrying costs {CARRYING_ANNUAL * HORIZON_YEARS!r} -- the "
            "gate is under-charging the stream it claims to charge")


class TestPurchaseOutflowChargedWithoutLivingCosts(unittest.TestCase):
    """#696 mid-horizon purchase in a household that declares NO living
    costs. On main the property's net_equity is credited in the purchase
    year while the down payment + closing costs are never charged: the
    household acquires real property for free (+net_equity at the fold's
    end)."""

    def setUp(self):
        self.with_purchase = _run(_household([_bought_property()]))
        self.without_property = _run(_household())

    def test_purchase_year_charges_equity_plus_closing_costs(self):
        outflow = self.with_purchase[PURCHASE_INDEX].solvency_spending_outflow
        expected = PURCHASE_NET_EQUITY + PURCHASE_CLOSING
        self.assertGreaterEqual(
            outflow, expected - 1e-6,
            f"year {PURCHASE_YEAR}: solvency_spending_outflow {outflow!r} "
            f"does not include the ${expected} down payment + closing costs "
            f"-- the property was acquired for free (#195)")

    def test_money_is_conserved_terminal_wealth_is_lower_with_purchase(self):
        """A purchase converts portfolio dollars into property equity at a
        net LOSS of the closing costs (plus liquidation drag): the buyer must
        end strictly below the twin that never bought. On main the buyer ends
        ABOVE by exactly the credited net_equity -- free property.

        Quantitative, not directional: the charged outflow is equity +
        closing costs, but the equity does not LEAVE the household -- it
        converts into property that stays on the balance sheet. The pure
        leak is the closing costs, so the terminal delta must be at least
        the declared closing costs. A gate that charged $1 of the $10k
        would pass a sign test and still be badly wrong; this bound fails
        it (the exact $70k charge is pinned separately above).
        """
        delta = (self.without_property[-1].total_assets
                 - self.with_purchase[-1].total_assets)
        self.assertLess(
            self.with_purchase[-1].total_assets,
            self.without_property[-1].total_assets,
            f"terminal total_assets identical-or-higher after buying real "
            f"property for ${PURCHASE_NET_EQUITY + PURCHASE_CLOSING} "
            f"({self.with_purchase[-1].total_assets!r} vs "
            f"{self.without_property[-1].total_assets!r}): the household "
            f"was credited equity it never paid for (#195)")
        self.assertGreaterEqual(
            delta, PURCHASE_CLOSING - 1e-6,
            f"terminal delta {delta!r} is below the declared closing costs "
            f"{PURCHASE_CLOSING!r} -- the purchase outflow is under-charged "
            "even before the equity conversion is accounted for")


class TestABillWithoutABudgetGivesNoCleanVerdict(unittest.TestCase):
    """#195 (reporting side): a declared carrying cost or purchase is charged in its
    year without a living-costs budget. #625: that gives no clean verdict, because
    living costs were never counted, so the summary stays unchecked and names what is
    missing. A ruin is always reported. Whether the costs were known is the engine's
    own stamp (``YearResult.living_costs_known``), which the fold reads (DP#11).

    Purchase-bound pin caveat: the bought-property run's terminal balance
    sheet is not asserted here -- the pin only asserts the charges and the verdict,
    so it carries no dependence on modelled property appreciation never
    outpacing portfolio return plus liquidation drag.
    """

    def _assert_living_costs_missing(self, results):
        summary = summarize_solvency(results)
        self.assertFalse(summary['ruined'])
        self.assertFalse(summary['engaged'])
        self.assertIn("living costs are not declared", summary['unchecked_reason'])

    def test_carrying_cost_household_is_checked_every_year(self):
        results = _run(_household([_cottage(CARRYING_ANNUAL)]))
        for r in results:
            self.assertAlmostEqual(r.solvency_spending_outflow, CARRYING_ANNUAL)
        self._assert_living_costs_missing(results)

    def test_purchase_household_is_checked_in_the_purchase_year(self):
        results = _run(_household([_bought_property()]))
        self.assertEqual([i for i, r in enumerate(results) if r.solvency_spending_outflow > 0],
                         [PURCHASE_INDEX])
        self._assert_living_costs_missing(results)

    def test_pure_household_still_reports_unengaged(self):
        results = _run(_household())
        self.assertFalse(
            summarize_solvency(results)['engaged'],
            "the pure household (no budget, no obligation) must stay "
            "UNCHECKED -- the stamp must not over-engage (#195)")


class TestControlOutflowsChargedWhenLivingCostsDeclared(unittest.TestCase):
    """The GREEN control, passing on main today: the identical outflows ARE
    charged once the household declares a living-costs budget. This proves
    the red tests above isolate the #195 gate itself -- not a broken fixture
    or an unreachable rule path."""

    def test_carrying_costs_charged_when_living_costs_declared(self):
        results = _run_declared_living_costs(
            _household([_cottage(CARRYING_ANNUAL)]), 60_000)
        for r in results:
            self.assertGreaterEqual(
                r.solvency_spending_outflow, CARRYING_ANNUAL - 1e-6,
                f"year {r.year}: control household failed to charge the "
                f"carrying cost -- the fixture itself is broken, not #195")
        without = _run_declared_living_costs(_household([_cottage()]), 60_000)
        self.assertLess(results[-1].total_assets,
                        without[-1].total_assets)

    def test_purchase_outflow_charged_when_living_costs_declared(self):
        results = _run_declared_living_costs(
            _household([_bought_property()]), 60_000)
        expected = PURCHASE_NET_EQUITY + PURCHASE_CLOSING
        self.assertGreaterEqual(
            results[PURCHASE_INDEX].solvency_spending_outflow,
            expected - 1e-6,
            f"year {PURCHASE_YEAR}: control household failed to charge the "
            f"purchase outflow -- the fixture itself is broken, not #195")


class TestAHouseholdThatDeclaresNoBillIsChecked(unittest.TestCase):
    """#648: the check has no gate left. This household owes no debt and no bill,
    but it contributes more than its net income, and that money has to come from
    somewhere."""

    def test_contributions_above_the_net_income_are_funded_by_sales(self):
        results = _run(_household())
        for r in results:
            self.assertEqual(r.solvency_spending_outflow, 0.0)
            self.assertAlmostEqual(
                r.solvency_shortfall, r.contributions_total - r.after_tax_income, 2)
        self.assertGreater(results[0].solvency_shortfall, 0.0)
        self.assertTrue(results[0].forced_liquidation_events)
        self.assertFalse(
            summarize_solvency(results)['engaged'],
            "a household that never declared a budget must stay UNCHECKED, "
            "not read as safely solvent (DP#32)")

    def test_a_zero_budget_differs_from_an_absent_one_only_by_being_known(self):
        """0 is a declared value and an absent budget is not (DP#32). No amount
        may differ, only what the report may conclude."""
        zero_cfg = copy.deepcopy(_household())
        zero_cfg["household_budget"] = {"living_costs": 0}
        absent = [dataclasses.asdict(r) for r in _run(_household())]
        zero = [dataclasses.asdict(r) for r in _run(zero_cfg)]
        for a, z in zip(absent, zero, strict=True):
            self.assertEqual((a.pop('living_costs_known'), z.pop('living_costs_known')),
                             (False, True))
            self.assertEqual(a, z)


if __name__ == "__main__":
    unittest.main()
