#!/usr/bin/env python3
"""Issue #899: the estate bound and the annual balance sheet are assembled from
different pictures of the same household.

Registering ``estate_value_never_exceeds_pretax_balance_sheet`` on the run path
(#898) priced the estate against ``total_assets - total_debt + house_value`` for
the first time and found four disagreements. Two were pure omissions in the
comparison and were repaired there (the terminal RESP, #602, and the
second-property mortgages added back twice, #967). The two parked here are
MODEL gaps, i.e. two places where the estate is not a picture of the year it is
priced for:

  1. **A debt secured by a property that does not cover it leaves the estate.**
     ``objective._estate_call_args`` computed
     ``house_equity = max(0.0, house_value - mortgage)`` and passed only
     ``other_debt = max(0.0, total_debt - mortgage)``, so a $100,000 mortgage on
     a $0 declared property was subtracted from neither side and the estate
     reported $100,000 the household owed. The annual balance sheet always
     carried the whole debt (``total_debt``), so this is the estate's own
     arithmetic, not a modelling question: #1065 deliberately made
     ``EstateResult.net_estate`` UNFLOORED so an insolvent death stays
     distinguishable from a clean one.

  2. **The ``estate`` block is a TERMINAL snapshot, so pricing any other year
     values a property the household does not own yet, at a value it does not
     hold.** ``contract_estate._map_estate`` bakes ``taxable_property_fmv``
     (and the death benefit's lapse, and the rollover elections) for a death at
     the horizon, while ``total_assets`` correctly holds no equity until a dated
     purchase (#696) and compounds a declared appreciation (#956). Measured on
     the example household plus a dated $400,000 rental bought in 2031: the
     estate read 1,392,799.68 against a balance sheet of 1,054,504.98 in 2026,
     for a property the household does not own for five more years.

#898 therefore priced the TERMINAL year only and announced the years it did not
price. This module pins the fix: the estate's real-property picture is resolved
per year (ownership gate, year value) from the SAME facts the annual balance
sheet compounds, and the guard prices every year.

Fabricated round numbers, role-based names only (DP#4/DP#15).
"""

import copy
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import contract_schema
import input_contract
import objective
import trajectory_invariants as ti
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from year_result import YearResult

from test_input_contract import _load_example, _two_generation_subset

CHECK = 'estate_value_never_exceeds_pretax_balance_sheet'
START_YEAR = 2026
EAP_TERMS = {'resp_eap_taxable_portion': 1.0, 'resp_lump_sum_eap_tax_rate': 0.15}


# ============================================================================
# Fixtures: the example household, plus one dated rental.
# ============================================================================

def _add_rental(doc, *, value=400_000, acb=300_000, purchase=None,
                appreciation_rate=None, financed=None):
    """The base household with a rental the primary couple owns whole.

    ``purchase`` is a contract ``purchase`` block (a dated acquisition, #696);
    ``financed`` the mortgage amount originated at that purchase (#967);
    ``appreciation_rate`` a declared annual growth rate (#956)."""
    doc = copy.deepcopy(doc)
    prop = {
        "id": "couple_rental",
        "owner": {"joint": [{"person": "p1", "pct": 0.5},
                            {"person": "p2", "pct": 0.5}]},
        "kind": "rental",
        "value": {"amount": value, "as_of": "2026-06-30"},
        "acb": acb,
        "designated_principal_residence_years": [],
        "rental": {"gross_rent_annual": 24_000, "expenses_annual": 8_000,
                   "as_of": "2026-06-30"},
    }
    if purchase is not None:
        prop["purchase"] = dict(purchase)
    if financed is not None:
        prop["purchase"]["financing"] = {
            "mortgage_amount": financed, "rate": 0.05, "rate_type": "fixed",
            "amortization_years": 25}
    if appreciation_rate is not None:
        prop["appreciation_rate"] = appreciation_rate
    doc["properties"].append(prop)
    return doc


def _run(doc):
    """Run the engine, returning ``(config, results)``."""
    contract_schema.validate_contract(doc)
    legacy = input_contract.to_internal_config(doc)
    config = SimulationConfig.from_dict(legacy)
    return config, FamilySimulation(config).run()


def _estate_cfg(config):
    """The objective's own cfg for a ``SimulationConfig`` (DP#9: the estate the
    check prices is the estate the objective ranks on)."""
    return objective.objective_cfg(config)


def _at(config, results, index):
    """The after-tax estate priced AT ``index`` -- the terminal index for the
    objective, any index for the run-path bound."""
    return objective.compute_after_tax_estate(results, _estate_cfg(config),
                                              index=index)


# ============================================================================
# 1. Face one: an underwater mortgage is debt, and the estate carries it.
# ============================================================================

class TestADebtSecuredByAPropertyThatDoesNotCoverIt:
    """``house_equity`` floors the home at zero, and ``other_debt`` floored the
    debt the same way -- so the excess left the estate entirely."""

    @staticmethod
    def _rows(mortgage=100_000.0):
        """A terminal year holding $120,000 of TFSA (tax-free, so the estate
        needs no tax machinery) and a $100,000 mortgage on no declared
        property. ``total_debt`` carries the mortgage, as the fold always
        did."""
        return [YearResult(year=1, total_assets=120_000.0, total_tfsa=120_000.0,
                           non_reg_acb=0.0, mortgage_balance=mortgage,
                           total_debt=mortgage)]

    def test_the_excess_mortgage_is_subtracted_from_the_estate(self):
        """$120,000 of assets against $100,000 of mortgage is a $20,000 estate
        -- whatever the collateral is worth. Before #899 the estate priced the
        whole $120,000: the mortgage was netted out of a house worth $0."""
        estate = objective.compute_after_tax_estate(
            self._rows(), {'property': {'house_value': 0.0},
                           'tax': {'province': 'quebec', 'year': START_YEAR},
                           'assumptions': dict(EAP_TERMS), 'estate': {}})
        assert estate.net_estate == pytest.approx(20_000.0)

    def test_a_house_that_covers_its_mortgage_is_unchanged(self):
        """The repair is inert where it always was right: a $700,000 home with
        a $100,000 mortgage contributes $600,000 of equity and no excess
        debt."""
        args = objective._estate_call_args(
            self._rows(), {'property': {'house_value': 700_000.0},
                           'tax': {'province': 'quebec', 'year': START_YEAR},
                           'assumptions': dict(EAP_TERMS), 'estate': {}})
        assert args['house_equity'] == pytest.approx(600_000.0)
        assert args['debts'] == pytest.approx(0.0)

    def test_the_bound_prices_the_household_instead_of_skipping_it(self, caplog):
        """#898 skipped this regime and announced why, because the estate it
        priced was not the balance sheet's. With the excess carried as debt the
        regime is bounded, so it is PRICED -- and a deliberately broken bound
        still reports."""
        rows = self._rows()
        ctx = {'house_value': 0.0, 'start_year': START_YEAR,
               'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS),
               'estate': {}}
        caplog.clear()
        assert ti.run_invariant(CHECK, rows, ctx) == []
        assert CHECK not in caplog.text, (
            'every year of this household is bounded now, so nothing should be '
            f'announced -- got {caplog.text!r}')
        breach = ti.run_invariant(CHECK, rows, {**ctx, 'tolerance': -1_000.0})
        assert [v.year for v in breach] == [START_YEAR], (
            'the underwater-mortgage household must be priced, so a broken '
            'bound must be REPORTED rather than skipped')


# ============================================================================
# 2. Face two: the estate's real property is the YEAR's picture.
# ============================================================================

class TestAPropertyIsNotInTheEstateBeforeItIsBought:
    """Measured: the 2026 estate of the example household plus a $400,000
    rental bought in 2031 read 1,392,799.68 against a balance sheet of
    1,054,504.98 -- the rental, priced five years before the household owns
    it."""

    PURCHASE = {"date": "2031-06-30", "closing_costs": 10_000}

    @classmethod
    def setup_class(cls):
        cls.base = _two_generation_subset(_load_example())
        cls.base_config, cls.base_rows = _run(cls.base)
        cls.with_property = _add_rental(cls.base, purchase=cls.PURCHASE)
        cls.config, cls.rows = _run(cls.with_property)

    def _index_of(self, year):
        return year - self.config.start_year

    def test_the_2026_estate_is_the_household_that_owns_nothing_yet(self):
        """Before the purchase year the household is the SAME household as one
        that never declared the rental: same balance sheet, same estate."""
        index = self._index_of(2030)
        assert index >= 0, 'the fixture horizon must reach the purchase year'
        with_it = _at(self.config, self.rows, index)
        without = _at(self.base_config, self.base_rows, index)
        assert with_it.net_estate == pytest.approx(without.net_estate), (
            'a property bought in 2031 is not owned in 2030, so it cannot '
            'change the 2030 estate')

    def test_the_rental_IS_in_the_estate_from_its_purchase_year(self):
        """The gate is a gate, not a deletion: from 2031 the rental's value
        reaches the estate (and the same household without it does not)."""
        index = self._index_of(2031)
        with_it = _at(self.config, self.rows, index)
        without = _at(self.base_config, self.base_rows, index)
        assert with_it.taxable_property_gross == pytest.approx(400_000.0)
        assert with_it.net_estate > without.net_estate

    def test_the_bound_prices_every_year_and_announces_nothing(self, caplog):
        """The run-path check now prices the years #898 had to skip, on a
        household that owns the property from 2031 -- i.e. the announced
        ``pre_purchase`` regime is gone, and the years it covered are covered
        by the assertion instead."""
        ctx = ti.run_path_ctx(self.config)
        caplog.clear()
        assert ti.run_invariant(CHECK, self.rows, ctx) == []
        assert CHECK not in caplog.text, (
            f'no year is unpriced on this household anymore -- got {caplog.text!r}')


class TestAnAppreciatingPropertyIsValuedWhereItIs:
    """The balance sheet compounds a declared ``appreciation_rate`` from the
    ownership year (#956); the estate priced the contract's STATIC value, so the
    two pictures disagreed by the appreciation."""

    @classmethod
    def setup_class(cls):
        base = _two_generation_subset(_load_example())
        cls.doc = _add_rental(base, appreciation_rate=0.03)
        cls.config, cls.rows = _run(cls.doc)

    def test_the_terminal_estate_values_the_rental_at_its_death_value(self):
        """The terminal estate's non-principal property gross is the
        appreciated value the balance sheet holds, not the purchase-date
        value: 3% for ``len(results) - 1`` years on $400,000."""
        years = len(self.rows) - 1
        expected = 400_000.0 * (1.03 ** years)
        estate = _at(self.config, self.rows, len(self.rows) - 1)
        assert estate.taxable_property_gross == pytest.approx(expected)

    def test_the_balance_sheet_and_the_estate_agree_on_the_homes_value(self):
        """The bound is only worth asserting over years whose two pictures
        agree: on every year of this household the estate's property value is
        the value ``total_assets`` already carries."""
        from simulation_state import _property_equity_for_year

        for index in range(len(self.rows)):
            year = self.config.start_year + index
            gross = sum(_property_equity_for_year(p, year, self.config.start_year)
                        for p in self.config.properties)
            estate = _at(self.config, self.rows, index)
            assert estate.taxable_property_gross == pytest.approx(gross), (
                f'{year}: the estate values the rental at '
                f'{estate.taxable_property_gross:,.2f} while the balance sheet '
                f'carries {gross:,.2f}')


# ============================================================================
# 3. The guard prices every year, which is what agreement buys.
# ============================================================================

class TestTheBoundPricesEveryYear:
    """#898 priced the terminal year only and announced the others: "a control
    that prices one year of a horizon and reports only 'no violation' is
    indistinguishable from one that priced them all" (§TestTheRegimes in
    tests/test_issue_896_run_path_invariant_ctx.py). That narrowing is what
    faces 1 and 2 bought; with them fixed the guard covers the horizon."""

    @staticmethod
    def _rows(n=4, assets=500_000.0):
        return [YearResult(year=i + 1, total_assets=assets, total_tfsa=100_000.0,
                           non_reg_acb=0.0) for i in range(n)]

    @staticmethod
    def _ctx(**overrides):
        ctx = {'house_value': 800_000.0, 'start_year': START_YEAR,
               'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS),
               'estate': {}}
        ctx.update(overrides)
        return ctx

    def test_a_breach_in_an_earlier_year_is_reported_at_that_year(self):
        """The year on a violation is the year that was priced -- every one of
        them now, not only the horizon."""
        rows = self._rows(3)
        violations = ti.run_invariant(CHECK, rows,
                                      self._ctx(tolerance=-5_000_000.0))
        assert [v.year for v in violations] == [START_YEAR, START_YEAR + 1,
                                                START_YEAR + 2]

    def test_no_year_is_announced_as_unpriced(self, caplog):
        caplog.clear()
        assert ti.run_invariant(CHECK, self._rows(4), self._ctx()) == []
        assert CHECK not in caplog.text, (
            f'every year is priced, so nothing should be announced -- got '
            f'{caplog.text!r}')

    def test_a_purchase_dated_after_the_horizon_is_priced(self, caplog):
        """#898's second skip: a property bought after the household dies, so
        every year of the horizon is before its purchase. The estate gates on
        the year's ownership now, so every year is bounded and nothing is
        announced -- the bound is the household without the property, year by
        year."""
        caplog.clear()
        ctx = self._ctx(properties=[{
            'id': 'future_cottage', 'net_equity': 300_000.0,
            'value_share': 300_000.0, 'secured_share': 0.0,
            'acb_share': 200_000.0, 'purchase': {'year': START_YEAR + 5}}])
        rows = self._rows(2)
        assert ti.run_invariant(CHECK, rows, ctx) == []
        assert CHECK not in caplog.text, (
            f'a property this household never owns cannot make its years '
            f'unpriced -- got {caplog.text!r}')
        # ... and it is genuinely EXCLUDED, asserted on the estate ITSELF rather
        # than through a tolerance (Cite review on #908: a tolerance low enough
        # to breach every year passes whether or not the cottage is valued).
        for index in range(len(rows)):
            estate = objective.compute_after_tax_estate(
                rows, {'property': {'house_value': 800_000.0},
                       'tax': {'province': 'quebec', 'start_year': START_YEAR},
                       'assumptions': dict(EAP_TERMS), 'estate': {},
                       'properties': ctx['properties']}, index=index)
            assert estate.taxable_property_gross == 0.0, (
                f'year index {index}: the cottage is bought in '
                f'{START_YEAR + 5}, so no priced year may hold its value; got '
                f'{estate.taxable_property_gross:,.2f}')

    def test_a_property_owned_from_year_zero_is_priced_in_every_year(self):
        """A property with no dated purchase is on the balance sheet from year 0
        (#692), so the year's picture holds it in EVERY year.

        Two assertions, and they prove DIFFERENT directions (Cite review on #908,
        twice over). The gross value asserts the direction a bound structurally
        cannot: an OMITTED property makes the estate smaller, so `== []` would pass
        on a gate that dropped it. `== []` asserts the other direction -- the bound
        holds with the property priced, i.e. the estate does not OVERSTATE it.

        The rows therefore carry the cottage's equity in `total_assets`
        (`assets=350_000` = 100,000 TFSA + 250,000 cottage): with the looser 500,000
        of the class fixture the balance sheet held 400,000 of nothing, and `== []`
        passed on slack rather than on the bound."""
        rows = self._rows(2, assets=350_000.0)
        props = [{'id': 'cottage', 'net_equity': 250_000.0,
                  'value_share': 250_000.0, 'secured_share': 0.0,
                  'acb_share': 200_000.0}]
        ctx = self._ctx(
            properties=props,
            estate={'taxable_property_fmv': 250_000.0,
                    'taxable_property_acb': 200_000.0})
        for index in range(len(rows)):
            estate = objective.compute_after_tax_estate(
                rows, {**ctx, 'property': {'house_value': 800_000.0}},
                index=index)
            assert estate.taxable_property_gross == pytest.approx(250_000.0), (
                f'year index {index}: a cottage held from year 0 is priced in '
                f'every year; got {estate.taxable_property_gross:,.2f}')
        assert ti.run_invariant(CHECK, rows, ctx) == [], (
            'the bound must hold on a balance sheet that already carries the '
            'cottage, so a double-counted property would show up here')


# ============================================================================
# 4. The whole run path: a financed purchase is bounded in every year.
# ============================================================================

class TestAFinancedPurchaseIsBoundedEveryYear:
    """#967 originates the mortgage at the purchase year and amortizes it,
    while the annual equity nets the STATIC secured share. The sheet must
    reconcile the two the way the estate nets the year's actual balance --
    otherwise the bound drifts by every dollar of principal repaid (an estate
    that exceeds the sheet while being perfectly correct). The run-path
    invariant is asserted by ``FamilySimulation.run`` itself, so reaching the
    end of this test is the proof; the explicit call pins it anyway."""

    @staticmethod
    def _home_at(config, index):
        """The principal residence's gross value at ``index`` -- the one spelling
        the bound's pre-tax side uses too."""
        return objective.principal_value_for_year(
            config.house_value,
            config.estate_data.get('principal_residence_appreciation_rate'),
            None, config.start_year + index, config.start_year)

    def _assert_estate_nets_the_years_own_debt(self, config, rows, index):
        """Two assertions that look alike and catch DIFFERENT failures, so
        neither may be deleted as the other's duplicate (Cite review on #908):

        * ``estate.debts == total_debt - min(mortgage_balance, home)`` is the
          INTERFACE CONTRACT, and it is the one that catches a declared STATIC
          secured share (or any other amount) being netted instead of the year's
          mortgage balance.
        * ``house_equity - debts == home - total_debt`` is the weaker identity
          the bound relies on: ``min(m, home)`` cancels between the two terms, so
          it catches a mortgage netted twice or not at all, and deliberately does
          not care which amount both terms use.
        """
        estate = _at(config, rows, index)
        home = self._home_at(config, index)
        netted = min(rows[index].mortgage_balance, home)
        assert estate.debts == pytest.approx(rows[index].total_debt - netted), (
            f'year index {index}: the estate nets {estate.debts:,.2f} of debt '
            f'while the year owes {rows[index].total_debt:,.2f} against a home '
            f'of {home:,.2f} -- it must net the year\'s own mortgage balance')
        assert (estate.house_equity - estate.debts) == pytest.approx(
            home - rows[index].total_debt), (
            f'year index {index}: the estate nets '
            f'{estate.house_equity - estate.debts:,.2f} of home-less-debt while '
            f'the balance sheet holds {home - rows[index].total_debt:,.2f}')

    def test_every_year_of_a_financed_purchase_is_bounded(self):
        base = _two_generation_subset(_load_example())
        doc = _add_rental(base, purchase={"date": "2031-06-30",
                                          "closing_costs": 10_000},
                          financed=240_000)
        config, rows = _run(doc)
        assert ti.run_invariant(CHECK, rows, ti.run_path_ctx(config)) == []
        last = len(rows) - 1
        # ... and the last year is priced on a property the household holds.
        assert _at(config, rows, last).taxable_property_gross == pytest.approx(
            400_000.0)
        # Cite review on #908: `debts > 0` at the terminal year passed on an
        # unrelated HELOC and proved nothing about this mortgage. The 25-year
        # mortgage taken in 2031 is repaid by 2056, so the horizon owes it
        # nothing -- and the estate must net the year's BALANCE, on both sides of
        # that: outstanding in the purchase year, zero after the payoff.
        purchase = 2031 - config.start_year
        assert rows[purchase].second_property_mortgage_balance > 0.0
        assert rows[last].second_property_mortgage_balance == 0.0
        self._assert_estate_nets_the_years_own_debt(config, rows, purchase)
        self._assert_estate_nets_the_years_own_debt(config, rows, last)


# ============================================================================
# 5. The assembly's own edges: what it refuses, and what it announces.
# ============================================================================

class TestTheAssemblyRefusesWhatItCannotPrice:
    """``objective``'s per-year assembly must not answer a question it cannot
    price (DP#32): every branch below would otherwise produce a plausible
    number from a missing fact."""

    LEGACY_CFG = {'property': {'house_value': 0.0},
                  'tax': {'province': 'quebec', 'year': START_YEAR},
                  'assumptions': dict(EAP_TERMS), 'estate': {}}

    def _rows(self, n=2):
        return [YearResult(year=i + 1, total_assets=100_000.0, total_tfsa=100_000.0,
                           non_reg_acb=0.0) for i in range(n)]

    def test_a_property_whose_gross_value_moved_needs_its_shares(self):
        """A property the mapper carries shares for is one whose value or
        ownership MOVES; without ``value_share`` the assembly cannot say what it
        is worth, and a ``net_equity`` is not a gross value (it is net of the
        mortgage)."""
        with pytest.raises(ValueError, match='value_share'):
            objective.property_gross_for_year(
                {'id': 'rental', 'net_equity': 250_000.0}, START_YEAR, START_YEAR)

    def test_a_property_dropped_before_its_purchase_needs_its_cost_base(self):
        """Dropping a property the household does not own yet must drop its ACB
        too: leaving it behind would zero out a REMAINING property's gain tax
        and inflate the estate."""
        cfg = {**self.LEGACY_CFG,
               'estate': {'taxable_property_fmv': 400_000.0,
                          'taxable_property_acb': 300_000.0},
               'properties': [{'id': 'rental', 'net_equity': 400_000.0,
                               'value_share': 400_000.0, 'secured_share': 0.0,
                               'purchase': {'year': START_YEAR + 5}}]}
        with pytest.raises(ValueError, match='acb_share'):
            objective.compute_after_tax_estate(self._rows(), cfg, index=0)

    def test_an_aggregate_that_cannot_be_the_sum_of_its_parts_refuses(self):
        """The declared aggregate is the horizon's snapshot; adjusting it by a
        property the plan does not hold would go NEGATIVE, which is not a
        balance sheet -- refine the numbers rather than clamp to zero."""
        cfg = {**self.LEGACY_CFG,
               'estate': {'taxable_property_fmv': 0.0,
                          'taxable_property_acb': 0.0},
               'properties': [{'id': 'rental', 'net_equity': 400_000.0,
                               'value_share': 400_000.0, 'secured_share': 0.0,
                               'acb_share': 300_000.0,
                               'purchase': {'year': START_YEAR + 5}}]}
        with pytest.raises(ValueError, match='negative'):
            objective.compute_after_tax_estate(self._rows(n=10), cfg, index=0)


class TestAPropertyThatAppreciatesFromItsPurchaseYear:
    """The appreciation compounds from the year ownership BEGINS -- the purchase
    year for a dated purchase, the projection's start otherwise (#956 bite A) --
    and the estate's value is the one the balance sheet holds, year by year."""

    def test_the_value_compounds_from_the_purchase_year(self):
        prop = {'id': 'rental', 'net_equity': 400_000.0, 'value_share': 400_000.0,
                'secured_share': 0.0, 'acb_share': 300_000.0,
                'appreciation_rate': 0.03, 'purchase': {'year': 2031}}
        assert objective.property_gross_for_year(prop, 2030, 2026) == 0.0
        assert objective.property_gross_for_year(prop, 2031, 2026) == pytest.approx(400_000.0)
        assert objective.property_gross_for_year(prop, 2034, 2026) == pytest.approx(
            400_000.0 * 1.03 ** 3)
        # ... and it leaves the estate from its sale year on (#956 bite B).
        prop = {**prop, 'sale': {'year': 2033, 'selling_costs': 0.0}}
        assert objective.property_gross_for_year(prop, 2033, 2026) == 0.0
        assert objective.property_owned_in_year(prop, 2033) is False


class TestThePrincipalResidenceSharesOneSpelling:
    """``principal_value_for_year`` is the ONE spelling of the home's value, used
    by the estate and by the bound's pre-tax side (issue #899, DP#9)."""

    def test_a_static_home_is_its_declared_value_and_never_reads_the_exponent(self):
        assert objective.principal_value_for_year(
            650_000.0, None, None, 2050, START_YEAR) == 650_000.0
        assert objective.principal_value_for_year(
            650_000.0, 0.0, None, 2050, START_YEAR) == 650_000.0

    def test_an_appreciating_home_compounds_from_the_projection_start(self):
        assert objective.principal_value_for_year(
            650_000.0, 0.07, None, START_YEAR + 3, START_YEAR) == pytest.approx(
                650_000.0 * 1.07 ** 3)
        # A negative rate is a real (falling) market, not an absent one.
        assert objective.principal_value_for_year(
            650_000.0, -0.05, None, START_YEAR + 2, START_YEAR) == pytest.approx(
                650_000.0 * 0.95 ** 2)

    def test_a_sold_home_is_worth_nothing_from_the_sale_year_on(self):
        for year in (2031, 2032, 2050):
            assert objective.principal_value_for_year(
                650_000.0, 0.07, 2031, year, START_YEAR) == 0.0
        assert objective.principal_value_for_year(
            650_000.0, 0.07, 2031, 2030, START_YEAR) == pytest.approx(
                650_000.0 * 1.07 ** 4)


class TestThePerPropertyExemptionPathResolvesPerYear:
    """When the family's s.40(2)(b) exemption is allocated per property (#695),
    ``plan.property_gains`` carries one entry per property, and the per-year
    assembly must gate and value each entry by its property -- not leave a
    dated purchase priced from year 0."""

    def _household(self):
        """The example plus a dated cottage; the COTTAGE is designated for the
        early years so the per-property PRE allocation engages (two properties,
        at least one designated)."""
        doc = _two_generation_subset(_load_example())
        for prop in doc['properties']:
            if prop['kind'] == 'principal':
                # A partial designation leaves part of the home's gain taxable,
                # which the contract refuses without a cost base: declare one.
                prop['acb'] = 400_000
                prop['designated_principal_residence_years'] = [
                    {'from': '2026-01-01', 'to': '2029-12-31'}]
        doc = _add_rental(doc, value=300_000, acb=150_000,
                          purchase={"date": "2031-06-30",
                                    "closing_costs": 10_000})
        for prop in doc['properties']:
            if prop['kind'] == 'rental':
                prop['designated_principal_residence_years'] = [
                    {'from': '2030-01-01', 'to': '2075-12-31'}]
        return doc

    def test_the_plan_carries_one_entry_per_property(self):
        config, _ = _run(self._household())
        plan = objective.plan_from_config(objective.objective_cfg(config))
        assert plan.property_gains is not None, (
            'the fixture must engage the per-property PRE path, or it tests '
            'nothing this class is about')
        assert len(plan.property_gains) == 2

    def test_a_dated_purchase_is_dropped_from_its_entry_before_it_exists(self):
        config, rows = _run(self._household())
        cfg = objective.objective_cfg(config)
        before = objective.compute_after_tax_estate(rows, cfg, index=0)
        after = objective.compute_after_tax_estate(rows, cfg,
                                                   index=len(rows) - 1)
        assert before.taxable_property_gross == 0.0, (
            'the cottage is bought in 2031, so the 2026 estate cannot hold it')
        assert after.taxable_property_gross == pytest.approx(300_000.0)


class TestTheBoundRefusesAMortgageItCannotIdentify:
    """A financed mid-horizon mortgage (#967) rides in ``total_debt`` AND is
    already netted out of the annual equity. Without its ``secured_share`` the
    bound cannot tell which dollars to add back, and a silent zero would compare
    the estate against a balance sheet that subtracts the mortgage twice."""

    def test_a_malformed_property_entry_is_skipped_not_coerced(self):
        """`ctx['properties']` is `SimulationConfig.properties` in production;
        only a hand-built ctx can carry a non-dict, and it must fall out of the
        reconciliation rather than crash the guard."""
        rows = [YearResult(year=1, total_assets=500_000.0, total_tfsa=100_000.0,
                           non_reg_acb=0.0)]
        ctx = {'house_value': 800_000.0, 'start_year': START_YEAR,
               'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS),
               'estate': {}, 'properties': ['not-a-property']}
        assert ti.run_invariant(CHECK, rows, ctx) == []

    def test_a_financed_property_without_its_secured_share_refuses(self):
        rows = [YearResult(year=i + 1, total_assets=200_000.0, total_tfsa=0.0,
                           non_reg_acb=0.0) for i in range(8)]
        ctx = {'house_value': 0.0, 'start_year': START_YEAR,
               'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS),
               'estate': {'taxable_property_fmv': 400_000.0,
                          'taxable_property_acb': 300_000.0},
               'properties': [{'id': 'rental', 'net_equity': 160_000.0,
                               'value_share': 400_000.0,
                               'acb_share': 300_000.0,
                               'purchase': {'year': START_YEAR + 5,
                                            'financing': {'mortgage_amount': 240_000}}}]}
        with pytest.raises(ValueError, match='secured_share'):
            ti.run_invariant(CHECK, rows, ctx)


class TestThePerPropertyPathAnnouncesWhatItCannotPrice:
    """Under the #695 per-property PRE allocation, a property SOLD by the horizon
    is absent from the plan's entries, so its share of the family's s.40(2)(b)
    exemption is not carried. A year in which the household still owned it is
    priced WITHOUT it -- the conservative direction for a bound -- and the
    omission is announced rather than silent (a silently smaller estate is a
    silently looser bound)."""

    def _household(self):
        doc = _two_generation_subset(_load_example())
        for prop in doc['properties']:
            if prop['kind'] == 'principal':
                prop['acb'] = 400_000
                prop['designated_principal_residence_years'] = [
                    {'from': '2026-01-01', 'to': '2029-12-31'}]
        doc = _add_rental(doc, value=300_000, acb=150_000)
        for prop in doc['properties']:
            if prop['kind'] == 'rental':
                prop['designated_principal_residence_years'] = [
                    {'from': '2030-01-01', 'to': '2075-12-31'}]
                prop['sale'] = {'year': START_YEAR + 6, 'selling_costs': 5_000}
        return doc

    def test_the_omission_is_announced_ONCE_for_the_whole_horizon(self, caplog):
        """A per-year guard pricing 40 years must not print 40 identical lines:
        the omission is a property of the plan, not of the year."""
        config, rows = _run(self._household())
        caplog.clear()
        assert ti.run_invariant(CHECK, rows, ti.run_path_ctx(config)) == []
        lines = [r for r in caplog.records
                 if r.name == 'trajectory_invariants' and CHECK in r.getMessage()]
        assert len(lines) == 1, (
            f'the omission must be announced exactly once; got {len(lines)} '
            f'line(s): {[r.getMessage() for r in lines]!r}')
        message = lines[0].getMessage()
        assert 'couple_rental' in message, (
            f'the announcement must name the property; got {message!r}')
        assert 'WITHOUT their value' in message, (
            f'the announcement must say what the bound did instead; got {message!r}')


class TestTheYearIsTheConfigsStartYearNot2026:
    """The estate's real-property year is the CONFIG's projection start, and the
    config writes it in two places: `objective_cfg` under `tax`, and the mapped
    internal config (`input_contract.to_internal_config`) under `assumptions`.
    `_estate_call_args` read only the second, so on the run path (which uses
    `objective_cfg`) every property year was 2026-relative."""

    @staticmethod
    def _shift_dates(node, years):
        """Every ISO date in the fixture moved by ``years`` -- a projection that
        starts in 2030 needs its declared room/balances dated then, or the
        contract refuses them as stale (#565)."""
        if isinstance(node, dict):
            return {k: TestTheYearIsTheConfigsStartYearNot2026._shift_dates(v, years)
                    for k, v in node.items()}
        if isinstance(node, list):
            return [TestTheYearIsTheConfigsStartYearNot2026._shift_dates(v, years)
                    for v in node]
        if isinstance(node, str) and len(node) == 10 and node[4] == '-' and node[7] == '-':
            return f'{int(node[:4]) + years}{node[4:]}'
        return node

    @staticmethod
    def _household():
        """The example shifted to a 2030 projection start, plus a rental bought
        in 2032 that appreciates and is SOLD in 2073 -- two years before the
        2075 horizon. Read 2026-relative, the terminal year is 2071, the sale is
        invisible, and the terminal estate values a property the household no
        longer owns."""
        doc = _two_generation_subset(_load_example())
        doc = TestTheYearIsTheConfigsStartYearNot2026._shift_dates(doc, 4)
        # p1 is born in 1984 after the shift; age 91 ends the horizon in 2075.
        doc['decisions']['horizon']['until_age'] = 91  # 2030..2075 inclusive
        doc = _add_rental(doc, value=400_000, acb=300_000,
                          purchase={"date": "2032-06-30", "closing_costs": 0},
                          appreciation_rate=0.03)
        for prop in doc['properties']:
            # No designation anywhere -> the LEGACY aggregate path, where the
            # estate values the property it owns that year (the per-property PRE
            # path cannot price a property sold by the horizon; see the class
            # below for that announcement).
            prop['designated_principal_residence_years'] = []
            if prop['kind'] == 'principal':
                prop['acb'] = 400_000  # a taxable gain needs a cost base
            if prop['kind'] == 'rental':
                prop['sale'] = {'year': 2073, 'selling_costs': 0}
        return doc

    def test_the_projection_start_is_the_configs_not_a_2026_default(self):
        config, _ = _run(self._household())
        assert config.start_year == 2030, (
            'the fixture must start in 2030, or it cannot tell the two '
            f'spellings apart; got {config.start_year}')

    def test_a_rental_sold_before_the_horizon_is_not_in_the_terminal_estate(self):
        config, rows = _run(self._household())
        assert config.start_year + len(rows) - 1 == 2075
        estate = _at(config, rows, len(rows) - 1)
        assert estate.taxable_property_gross == 0.0, (
            'the rental was sold in 2073, two years before the 2075 horizon, so '
            'the terminal estate cannot value it')

    def test_the_bound_agrees_on_every_year_of_a_2030_start(self):
        config, rows = _run(self._household())
        assert ti.run_invariant(CHECK, rows, ti.run_path_ctx(config)) == []
        # ... and the year the household DID own the rental is priced with it.
        owned = 2072 - config.start_year
        assert _at(config, rows, owned).taxable_property_gross > 0.0


class TestThePricedYearDecidesTheBrackets:
    """``index`` prices a year's death, and a death is taxed on THAT year's
    table. Threading the index while leaving the bracket year at the horizon
    (Cite review on #908) taxes an early death on a late table: less tax, a
    higher estate, and a bound that can refuse a correct trajectory."""

    @staticmethod
    def _rows(n=3):
        return [YearResult(year=i + 1, total_assets=500_000.0, total_tfsa=0.0,
                           non_reg_acb=0.0, primary_rrsp=100_000.0,
                           total_rrsp=100_000.0, spouse_rrsp=0.0,
                           spousal_rrsp=0.0) for i in range(n)]

    def _cfg(self, **tax):
        return {'property': {'house_value': 0.0},
                'tax': {'province': 'quebec', 'start_year': START_YEAR, **tax},
                'assumptions': dict(EAP_TERMS), 'estate': {}}

    def test_the_bracket_year_follows_the_index(self, monkeypatch):
        import objective as obj

        seen = []
        original = obj._terminal_brackets

        def spy(results, cfg, cal_year=None):
            seen.append(cal_year)
            return original(results, cfg, cal_year=cal_year)

        monkeypatch.setattr(obj, '_terminal_brackets', spy)
        obj.compute_after_tax_estate(self._rows(), self._cfg(), index=0)
        assert seen == [START_YEAR], (
            'pricing index 0 of a 3-year trajectory must read the FIRST year\'s '
            f'table, not the horizon\'s; got {seen!r}')

    def test_an_explicit_tax_year_still_wins(self, monkeypatch):
        """The documented override (`cfg['tax']['year']`) is the year to price --
        it decides the brackets AND the real-property year."""
        import objective as obj

        seen = []
        original = obj._terminal_brackets
        monkeypatch.setattr(
            obj, '_terminal_brackets',
            lambda r, c, cal_year=None: (seen.append(cal_year),
                                         original(r, c, cal_year=cal_year))[1])
        obj.compute_after_tax_estate(self._rows(), self._cfg(year=2040), index=0)
        assert seen == [2040]

    def test_the_registered_tax_matches_the_table_of_the_priced_year(self):
        """Each year's registered tax is the SAME arithmetic on that year's
        table -- an unconditional identity (Cite review on #908: the previous
        version fell back to `assert True` whenever the two years' tables were
        equal, so it could not fail). The table-to-index threading itself is
        pinned by `test_the_bracket_year_follows_the_index`, which does not
        depend on the tables differing."""
        import objective as obj

        rows = self._rows(2)
        provider = obj.default_tax_provider()
        for index in range(len(rows)):
            year = START_YEAR + index
            estate = obj.compute_after_tax_estate(rows, self._cfg(), index=index)
            expected = _registered_tax_on(
                estate, provider.get_combined_brackets(year, 'quebec'))
            assert estate.registered_tax == pytest.approx(expected, rel=1e-9), (
                f'year index {index} was not taxed on {year}\'s table')
            assert estate.registered_tax > 0.0


def _registered_tax_on(estate, brackets):
    """The registered deemed-disposition tax re-priced on ``brackets`` -- the
    same arithmetic, so a table change is visible (DP#9 keeps the real pricing
    in ``compute_estate``; this only re-reads its own input)."""
    from countries.canada.estate import tax_on_registered_at_death

    return tax_on_registered_at_death(estate.registered_gross, brackets)


class TestADeclaredSaleNeedsItsYear:
    """A ``principal_sale`` block with no calendar year cannot gate the home: the
    estate would value a house the household has sold. The refusal is the
    ESTATE's, one clear message, so the run-path guard never raises a bare
    KeyError from inside a check (Cite review on #908)."""

    def test_the_estate_refuses_a_year_less_sale_by_name(self):
        rows = [YearResult(year=1, total_assets=100_000.0, total_tfsa=100_000.0,
                           non_reg_acb=0.0)]
        cfg = {'property': {'house_value': 650_000.0,
                            'principal_sale': {'selling_costs': 10_000.0}},
               'tax': {'province': 'quebec', 'year': START_YEAR},
               'assumptions': dict(EAP_TERMS), 'estate': {}}
        with pytest.raises(ValueError, match='calendar year'):
            objective.compute_after_tax_estate(rows, cfg)

    def test_the_guard_does_not_raise_its_own_KeyError_first(self):
        """The invariant reads the same ctx value the mortgage-conservation check
        reads (`ctx['principal_sale'].get('year')`), so a hand-built year-less
        block reaches the estate's named refusal rather than crashing in a check."""
        rows = [YearResult(year=1, total_assets=100_000.0, total_tfsa=100_000.0,
                           non_reg_acb=0.0)]
        ctx = {'house_value': 650_000.0, 'start_year': START_YEAR,
               'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS),
               'estate': {}, 'principal_sale': {'selling_costs': 10_000.0}}
        with pytest.raises(ValueError, match='calendar year'):
            ti.run_invariant(CHECK, rows, ctx)


class TestOneStartYearForTheWholeReport:
    """`_terminal_calendar_year` and the estate must read the projection's start
    year through the SAME fallback chain (Cite review on #908). Reading only
    `tax.start_year` priced a mapped config's adults on their projection year and
    its children on 2026's table, so `family_balance_sheet` mixed two tax years."""

    @staticmethod
    def _rows(n=3):
        return [YearResult(year=i + 1, total_assets=500_000.0, total_tfsa=0.0,
                           non_reg_acb=0.0) for i in range(n)]

    def test_the_terminal_year_reads_the_assumptions_start_year(self):
        """The mapped internal config (`input_contract.to_internal_config`) puts
        the start year under `assumptions`, not `tax`."""
        assert objective._terminal_calendar_year(
            self._rows(3), {'assumptions': {'start_year': 2030}}) == 2032

    def test_tax_start_year_still_wins_over_assumptions(self):
        """`objective_cfg` writes it under `tax`; that is the production path and
        it must not be displaced by a stale `assumptions` block."""
        assert objective._terminal_calendar_year(
            self._rows(3),
            {'tax': {'start_year': 2030}, 'assumptions': {'start_year': 2050}}) == 2032

    def test_the_children_and_the_estate_agree_on_the_year(self):
        """The two consumers of the fallback chain agree, which is the whole
        point: one household, one tax year, in one report."""
        cfg = {'assumptions': {'start_year': 2030}}
        rows = self._rows(3)
        assert (objective._projection_start_year(cfg) + len(rows) - 1
                == objective._terminal_calendar_year(rows, cfg))


class TestARentalIsRecapturedOnlyInAYearItIsOwned:
    """CCA recapture belongs to a death the household owns the rental for. A
    rental bought after the priced year has no CCA to recapture yet, and charging
    it there added the future rental's recapture income to an early death -- a
    SMALLER estate, so a silently looser bound (Cite review on #908; it gated on
    the sale year only)."""

    @staticmethod
    def _rental_cfg(purchase_year):
        return {'property': {'house_value': 0.0},
                'tax': {'province': 'quebec', 'start_year': START_YEAR},
                'assumptions': dict(EAP_TERMS),
                # The declared plan carries the property at its horizon value,
                # as the mapper writes it; the per-year assembly adjusts from
                # there.
                'estate': {'taxable_property_fmv': 400_000.0,
                           'taxable_property_acb': 300_000.0},
                'properties': [{
                    'id': 'rental', 'net_equity': 400_000.0,
                    'value_share': 400_000.0, 'secured_share': 0.0,
                    'acb_share': 300_000.0,
                    'purchase': {'year': purchase_year},
                    # UCC below cost so there is something to recapture
                    # (proceeds cap at capital cost, ITA s.13(1)).
                    'rental': {'cca': {'rate': 0.04, 'capital_cost': 380_000,
                                       'opening_ucc': 300_000,
                                       'fmv_at_disposition': 400_000}}}]}

    @staticmethod
    def _rows(n=3):
        return [YearResult(year=i + 1, total_assets=100_000.0, total_tfsa=100_000.0,
                           non_reg_acb=0.0) for i in range(n)]

    def test_recapture_is_charged_in_the_year_the_rental_is_owned(self):
        cfg = self._rental_cfg(START_YEAR)
        estate = objective.compute_after_tax_estate(self._rows(), cfg, index=0)
        assert estate.cca_recapture_tax > 0.0

    def test_recapture_is_not_charged_before_the_purchase_year(self):
        cfg = self._rental_cfg(START_YEAR + 2)
        rows = self._rows()
        for index in range(2):  # years 2026, 2027 -- before the 2028 purchase
            estate = objective.compute_after_tax_estate(rows, cfg, index=index)
            assert estate.cca_recapture_tax == 0.0, (
                f'year index {index} is before the rental exists; recapture '
                f'must be zero, got {estate.cca_recapture_tax:,.2f}')
        owned = objective.compute_after_tax_estate(rows, cfg, index=2)
        assert owned.cca_recapture_tax > 0.0, (
            'the purchase year itself is owned, so recapture applies')


class TestTheIndexMustNameAYearThatExists:
    """``index`` is a year that exists, never Python's negative habit. Before
    this refusal, ``index=-1`` priced the LAST balance sheet on
    ``start_year - 1``'s brackets and dropped properties the household already
    owned -- a wrong number that raised nothing (Cite review on #908, the fault
    class this repository spent a week removing)."""

    @staticmethod
    def _rows(n=3):
        return [YearResult(year=i + 1, total_assets=100_000.0, total_tfsa=100_000.0,
                           non_reg_acb=0.0) for i in range(n)]

    def _estate(self, index):
        cfg = {'property': {'house_value': 0.0},
               'tax': {'province': 'quebec', 'start_year': START_YEAR},
               'assumptions': dict(EAP_TERMS), 'estate': {}}
        return objective.compute_after_tax_estate(self._rows(), cfg, index=index)

    def test_a_negative_index_refuses_and_names_the_bound(self):
        with pytest.raises(ValueError) as excinfo:
            self._estate(-1)
        message = str(excinfo.value)
        assert '0..2' in message, (
            f'the refusal must name the bound, not just fail: {message!r}')
        assert 'terminal year is 2' in message

    def test_an_index_past_the_end_refuses(self):
        with pytest.raises(ValueError, match=r'results\[3\]'):
            self._estate(3)

    def test_an_interior_index_is_not_refused(self):
        """The refusal must not swallow the happy path: an interior year prices
        normally (Cite review: a refusal with no boundary test is one nobody has
        seen fire)."""
        estate = self._estate(1)
        assert estate.tfsa == pytest.approx(100_000.0)


class TestAMalformedPurchaseOrSaleBlockRefusesByName:
    """A property's ``purchase``/``sale`` block is mapped with its calendar year
    resolved; one that is a bare year (or a dict with no ``year``) is a hand-built
    ``SimulationConfig``. Indexing it raised `TypeError`, and `.get` on an int
    raised `AttributeError` from inside the guard -- every run a traceback instead
    of a verdict (Cite round 7 on #908)."""

    @staticmethod
    def _rows():
        return [YearResult(year=1, total_assets=100_000.0, total_tfsa=100_000.0,
                           non_reg_acb=0.0)]

    def test_a_bare_year_purchase_refuses_by_name(self):
        prop = {'id': 'rental', 'net_equity': 400_000.0,
                'value_share': 400_000.0, 'acb_share': 300_000.0,
                'purchase': START_YEAR + 2}
        with pytest.raises(ValueError, match="'purchase'"):
            objective.property_owned_in_year(prop, START_YEAR)

    def test_a_purchase_without_a_year_refuses_by_name(self):
        prop = {'id': 'rental', 'purchase': {'closing_costs': 10_000.0}}
        with pytest.raises(ValueError, match='calendar'):
            objective.property_gross_for_year(prop, START_YEAR + 2, START_YEAR)

    def test_the_guard_does_not_raise_its_own_error_first(self):
        """The sheet's financed-mortgage reconciliation skips a malformed purchase
        instead of raising, so the ESTATE's named refusal is what the caller sees."""
        ctx = {'house_value': 0.0, 'start_year': START_YEAR,
               'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS),
               'estate': {}, 'properties': [{'id': 'rental', 'purchase': 2031}]}
        with pytest.raises(ValueError, match="'purchase'"):
            ti.run_invariant(CHECK, self._rows(), ctx)

    def test_a_bare_year_purchase_reaches_the_named_refusal_through_the_guard(self):
        """The bare shape the claim named, end to end: `properties=[{'purchase':
        2031, ...}]` must reach the estate's refusal naming `'purchase'` -- not a
        `TypeError` from indexing the year, not an `AttributeError` from `.get`, and
        not a silent `[]` (Cite round 8 on #908: the first version swallowed
        `ValueError` and `TypeError` together, so the bug it named passed)."""
        ctx = {'house_value': 0.0, 'start_year': START_YEAR,
               'tax_province': 'quebec', 'assumptions': dict(EAP_TERMS),
               'estate': {'taxable_property_fmv': 1.0,
                          'taxable_property_acb': 1.0},
               'properties': [{'id': 'r', 'purchase': 2031,
                               'value_share': 1.0, 'acb_share': 1.0}]}
        with pytest.raises(ValueError) as excinfo:
            ti.run_invariant(CHECK, self._rows(), ctx)
        message = str(excinfo.value)
        assert "'purchase'" in message, (
            f'the refusal must name the block it cannot read; got {message!r}')
        assert 'hand-built' in message, (
            f'the refusal must say where the shape can come from; got {message!r}')


class TestAPropertyEntryNeedsItsId:
    """The per-property PRE list and the omission announcement key on a property's
    ``id``; an entry carrying ``value_share`` without one indexed ``prop['id']`` and
    raised ``KeyError`` from inside the bound (Cite round 8 on #908). The estate
    refuses that shape by name, like every other malformed block."""

    @staticmethod
    def _rows():
        return [YearResult(year=1, total_assets=100_000.0, total_tfsa=100_000.0,
                           non_reg_acb=0.0)]

    @staticmethod
    def _plan_with_gains():
        """The per-property PRE plan (#695): one entry per property, which is the
        path that keys on a property's id."""
        return objective.plan_from_config({'estate': {'property_gains': [
            {'id': 'cottage', 'fmv': 400_000.0, 'acb': 300_000.0,
             'taxable_fraction': 1.0, 'is_principal': False}]}})

    def test_the_omission_announcement_refuses_an_entry_without_an_id(self):
        with pytest.raises(ValueError) as excinfo:
            objective.properties_the_pre_allocation_cannot_price(
                self._plan_with_gains(), [{'value_share': 1.0}], START_YEAR)
        assert "'id'" in str(excinfo.value), (
            f'the refusal must name the key it needs; got {excinfo.value}')

    def test_the_per_year_assembly_refuses_an_entry_without_an_id(self):
        with pytest.raises(ValueError) as excinfo:
            objective._real_property_plan_for_year(
                self._plan_with_gains(),
                properties=[{'value_share': 1.0, 'acb_share': 1.0}],
                cal_year=START_YEAR, horizon_terminal_year=START_YEAR + 5,
                start_year=START_YEAR, house_value=0.0)
        assert "'id'" in str(excinfo.value)
