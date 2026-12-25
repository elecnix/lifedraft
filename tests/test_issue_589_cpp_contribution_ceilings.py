"""Issue #589: contributions are charged on the ceilings the CRA publishes.

The pension estimate and the contribution charge must use the same earnings
ceilings. The contribution side held 81,900 as the 2026 second ceiling and
68,500 (the 2024 value) as the 2025 first ceiling in the provincial rows, and
it projected 2027 although 2027 is published.

Every expected figure is typed from an official table, never read back from
the code under test:

* CPP, first ceiling, exemption, rate and maximum contribution, 2024 to 2027:
  https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/payroll/payroll-deductions-contributions/canada-pension-plan-cpp/cpp-contribution-rates-maximums-exemptions.html
* CPP2, second ceiling, rate and maximum contribution, 2024 to 2027:
  https://www.canada.ca/en/revenue-agency/services/tax/businesses/topics/payroll/calculating-deductions/making-deductions/second-additional-cpp-contribution-rates-maximums.html
* QPP and QPP2, 2024 to 2026, Retraite Québec:
  https://www.retraitequebec.gouv.qc.ca/en/programmes/regime_rentes/travail_cotisations/Pages/revenus-de-travail-admissibles-et-cotisations.aspx
* QPP and QPP2, 2027, CRA T4127 tables 8.3 and 8.6:
  https://www.canada.ca/content/dam/cra-arc/formspubs/pub/t4127-jan/cpp-qpp-ttl-01-27e.csv
  https://www.canada.ca/content/dam/cra-arc/formspubs/pub/t4127-jan/cpp-qpp-scnd-addntl-01-27e.csv

The engine charges contributions only on self-employment income in Quebec
(#978), so only Quebec can be driven through the engine. Ontario is checked at
the public contribution calculator.
"""

from dataclasses import fields, replace

import pytest

from countries.canada.adapter import CanadaAdapter
from countries.canada.cpp_sharing import compute_cpp2_contribution
from countries.canada.provinces.quebec.quebec_credits import (
    quebec_health_services_fund_individual,
    quebec_qpip_premium,
)
from countries.canada.retirement import CPP_OAS_BY_YEAR
from countries.canada.tax_calc import canada_employment_credit
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from tax_data import TaxDataProvider, TaxYearData, default_tax_provider

JURISDICTIONS = ("federal", "ontario", "quebec", "qc")

# year: (first ceiling, second ceiling)
PUBLISHED_CEILINGS = {
    2024: (68500, 73200),
    2025: (71300, 81200),
    2026: (74600, 85000),
    2027: (76700, 87400),
}

# (province, year): (maximum base contribution, maximum second contribution)
PUBLISHED_EMPLOYEE_MAXIMUMS = {
    ("ontario", 2024): (3867.50, 188.00),
    ("ontario", 2025): (4034.10, 396.00),
    ("ontario", 2026): (4230.45, 416.00),
    ("ontario", 2027): (4209.00, 428.00),
    ("quebec", 2024): (4160.00, 188.00),
    ("quebec", 2025): (4339.20, 396.00),
    ("quebec", 2026): (4479.30, 416.00),
    ("quebec", 2027): (4611.60, 428.00),
}


def _config(kind: str, gross: float, year: int) -> SimulationConfig:
    """One Quebec earner, for one year, with nothing saved."""
    return SimulationConfig(
        projection_years=1,
        house_value=0, mortgage_balance=0, margin_available=0,
        start_year=year, province="quebec",
        savings_rate=0.0, living_costs=40_000,
        family_members=[
            {"role": "primary", "birth_year": 1985, "gross_income": gross,
             "rrsp_room_accumulated": 0, "tfsa_room_accumulated": 0,
             "income_segments": [
                 {"kind": kind, "amount": gross,
                  "from": f"{year}-01-01", "to": None}]},
        ],
    )


def _disposable_income(cfg: SimulationConfig) -> float:
    return FamilySimulation(cfg, adapter=CanadaAdapter(cfg)).run()[0].after_tax_income


def _qpp_charged_by_engine(gross: float, year: int) -> float:
    """QPP and QPP2, both halves, as the engine charged them.

    An employee and a self-employed earner at the same gross differ by the
    contribution stack and the Canada Employment Amount credit (#978, #530).
    Taking out the credit, QPIP and the health fund leaves the QPP charge.
    The engine indexes all three at the household's own inflation (#594).
    """
    employee = _config("employment", gross, year)
    gap = (_disposable_income(employee)
           - _disposable_income(_config("self_employment", gross, year)))
    income_tax_provider = TaxDataProvider()
    income_tax_provider.indexation_rate = employee.inflation
    return (gap
            - canada_employment_credit(gross, year, income_tax_provider)
            - quebec_qpip_premium(gross, is_self_employed=True, year=year,
                                  provider=income_tax_provider)
            - quebec_health_services_fund_individual(gross, year=year,
                                                     provider=income_tax_provider))


class TestEngineChargesPublishedContributions:
    def test_quebec_earner_at_85000_in_2026(self):
        # Both halves of 4,479.30 + 416.00.
        assert _qpp_charged_by_engine(85_000, 2026) == pytest.approx(9790.60, abs=0.01)

    def test_quebec_earner_at_85000_in_2027(self):
        # Both halves of 4,611.60 + 4% of (85,000 - 76,700).
        assert _qpp_charged_by_engine(85_000, 2027) == pytest.approx(9887.20, abs=0.01)


class TestCalculatorChargesPublishedContributions:
    def test_ontario_earner_at_85000_in_2026(self):
        charged = compute_cpp2_contribution(85_000, year=2026, province="ontario")
        assert charged["total_employee"] == pytest.approx(4646.45, abs=0.005)

    def test_ontario_earner_at_85000_in_2027(self):
        # 4,209.00 + 4% of (85,000 - 76,700).
        charged = compute_cpp2_contribution(85_000, year=2027, province="ontario")
        assert charged["total_employee"] == pytest.approx(4541.00, abs=0.005)

    @pytest.mark.parametrize("province,year", sorted(PUBLISHED_EMPLOYEE_MAXIMUMS))
    def test_top_earner_pays_the_published_maximum(self, province, year):
        base, second = PUBLISHED_EMPLOYEE_MAXIMUMS[(province, year)]
        charged = compute_cpp2_contribution(200_000, year=year, province=province)
        assert (charged["cpp1_employee"], charged["cpp2_employee"]) == (
            pytest.approx(base, abs=0.005), pytest.approx(second, abs=0.005))


class TestContributionCeilings:
    @pytest.mark.parametrize("year", sorted(PUBLISHED_CEILINGS))
    @pytest.mark.parametrize("jurisdiction", JURISDICTIONS)
    def test_ceilings_are_the_published_ones(self, jurisdiction, year):
        if jurisdiction == "ontario" and year == 2024:
            pytest.skip("Ontario has no 2024 row; contributions use the federal one")
        row = default_tax_provider().get_year_data(year, "canada", jurisdiction)
        assert (row.cpp_max_pensionable, row.cpp2_max_pensionable) == PUBLISHED_CEILINGS[year]

    @pytest.mark.parametrize("jurisdiction", JURISDICTIONS)
    def test_years_after_2027_project_from_the_published_2027_row(self, jurisdiction):
        provider = default_tax_provider()
        growth = 1 + provider.indexation_rate
        for year in (2028, 2035):
            row = provider.get_year_data(year, "canada", jurisdiction)
            factor = growth ** (year - 2027)
            assert row.cpp_max_pensionable == pytest.approx(76700 * factor, abs=0.01)
            assert row.cpp2_max_pensionable == pytest.approx(87400 * factor, abs=0.01)

    @pytest.mark.parametrize("year", (2024, 2027, 2028, 2040))
    @pytest.mark.parametrize("jurisdiction", JURISDICTIONS)
    def test_the_basic_exemption_is_not_indexed(self, jurisdiction, year):
        """The CRA table shows 3,500 every year while the ceilings rise."""
        if jurisdiction == "ontario" and year == 2024:
            pytest.skip("Ontario has no 2024 row; contributions use the federal one")
        row = default_tax_provider().get_year_data(year, "canada", jurisdiction)
        assert row.cpp_exemption == 3500

    @pytest.mark.parametrize("jurisdiction", JURISDICTIONS)
    def test_2027_moves_nothing_but_the_contribution_figures(self, jurisdiction):
        """Brackets and credits stay projected from 2026 (out of scope)."""
        provider = default_tax_provider()
        base = provider.get_year_data(2026, "canada", jurisdiction)
        unpublished = provider._project_from_base(
            replace(base, cpp_published_ahead={}), 2027)
        published = provider.get_year_data(2027, "canada", jurisdiction)
        moved = {f.name for f in fields(TaxYearData)
                 if getattr(published, f.name) != getattr(unpublished, f.name)}
        assert moved <= {*CPP_FIGURES, "qpp_rate"}
        assert {"cpp_max_pensionable", "cpp2_max_pensionable"} <= moved
        growth = 1 + provider.indexation_rate
        assert published.basic_personal_amount == pytest.approx(
            base.basic_personal_amount * growth, abs=0.01)
        brackets = "federal_brackets" if jurisdiction == "federal" else "provincial_brackets"
        assert getattr(published, brackets)[1].min_income == pytest.approx(
            getattr(base, brackets)[1].min_income * growth, abs=0.01)


class TestRatesStayWithTheirPlan:
    @pytest.mark.parametrize("year", (2027, 2028, 2040))
    def test_the_2027_cpp_rate_holds_for_each_subsequent_year(self, year):
        charged = compute_cpp2_contribution(85_000, year=year, province="ontario")
        assert charged["rate"] == 0.0575

    @pytest.mark.parametrize("year", (2026, 2027, 2028, 2040))
    def test_quebec_pays_the_qpp_rate_not_the_cpp_rate(self, year):
        charged = compute_cpp2_contribution(85_000, year=year, province="quebec")
        assert charged["rate"] == 0.063


CPP_FIGURES = {
    "cpp_max_pensionable": 76700, "cpp_exemption": 3500, "cpp_rate": 0.0575,
    "cpp2_max_pensionable": 87400, "cpp2_rate": 0.04,
}


def _row(figures: dict, qpp_rate: float = 0.0) -> TaxYearData:
    return TaxYearData(year=2026, country="canada", province="federal",
                       qpp_rate=qpp_rate, cpp_published_ahead={2027: figures})


class TestAnIncompletePublishedRowIsRefused:
    """A figure left out would silently keep its 2026 value (DP#32)."""

    def test_complete_rows_are_accepted(self):
        _row(CPP_FIGURES)
        _row({**CPP_FIGURES, "qpp_rate": 0.063}, qpp_rate=0.063)

    @pytest.mark.parametrize("missing", sorted(CPP_FIGURES))
    def test_each_cpp_figure_is_required(self, missing):
        figures = {k: v for k, v in CPP_FIGURES.items() if k != missing}
        with pytest.raises(ValueError, match=missing):
            _row(figures)

    @pytest.mark.parametrize("value", (0, None))
    def test_an_empty_figure_is_refused(self, value):
        with pytest.raises(ValueError, match="cpp_rate"):
            _row({**CPP_FIGURES, "cpp_rate": value})

    def test_a_plan_with_its_own_rate_must_publish_it(self):
        """A Quebec resident is never charged the federal rate."""
        with pytest.raises(ValueError, match="qpp_rate"):
            _row(CPP_FIGURES, qpp_rate=0.063)

    @pytest.mark.parametrize("year", (2025, 2026, "2027"))
    def test_only_a_later_year_can_be_published_ahead(self, year):
        with pytest.raises(ValueError, match="after 2026"):
            TaxYearData(year=2026, country="canada", province="federal",
                        cpp_published_ahead={year: CPP_FIGURES})

    def test_a_field_that_is_not_a_contribution_figure_is_refused(self):
        with pytest.raises(ValueError, match="basic_personal_amount"):
            _row({**CPP_FIGURES, "basic_personal_amount": 17000})


class TestBothSidesUseOneCeiling:
    @pytest.mark.parametrize("jurisdiction", JURISDICTIONS)
    def test_pension_and_contribution_ceilings_agree(self, jurisdiction):
        """Every year that both sides hold a row for, not a list of years."""
        provider = default_tax_provider()
        held = [year for year in sorted(CPP_OAS_BY_YEAR)
                if f"canada:{jurisdiction}:{year}" in provider._fallbacks]
        assert held, f"no common year for {jurisdiction}"
        disagreements = []
        for year in held:
            pension = CPP_OAS_BY_YEAR[year]
            row = provider.get_year_data(year, "canada", jurisdiction)
            if pension["cpp_max_pensionable"] != row.cpp_max_pensionable:
                disagreements.append(
                    (year, "first", pension["cpp_max_pensionable"], row.cpp_max_pensionable))
            if pension["cpp2_max_pensionable"] != row.cpp2_max_pensionable:
                disagreements.append(
                    (year, "second", pension["cpp2_max_pensionable"], row.cpp2_max_pensionable))
        assert disagreements == []
