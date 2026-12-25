"""Issue #330: the 2024 Health Services Fund figures reach a simulated year.

The fold charges the individual contribution on self-employment income (#978),
so supplying the 2024 figures moves a self-employed Quebec household, not only
the calculator.

DP#4/DP#15: fabricated round numbers and role-based names only.
"""

import unittest

from countries.canada.adapter import CanadaAdapter
from countries.canada.cpp_sharing import compute_cpp2_contribution
from countries.canada.provinces.quebec.quebec_credits import quebec_qpip_premium
from countries.canada.tax_calc import canada_employment_credit
from simulation import FamilySimulation
from simulation_config import SimulationConfig

GROSS = 60_000
YEAR = 2024


def _after_tax_income(kind: str) -> float:
    cfg = SimulationConfig(
        projection_years=1,
        house_value=0, mortgage_balance=0, margin_available=0,
        start_year=YEAR,
        province='quebec',
        savings_rate=0.0,
        living_costs=30_000,
        family_members=[
            {"role": "primary", "birth_year": 1985, "gross_income": GROSS,
             "rrsp_room_accumulated": 0, "tfsa_room_accumulated": 0,
             "income_segments": [
                 {"kind": kind, "amount": GROSS,
                  "from": f"{YEAR}-01-01", "to": None},
             ]},
        ],
    )
    sim = FamilySimulation(cfg, adapter=CanadaAdapter(cfg))
    return sim.run()[0].after_tax_income


class TestHealthServicesFundIsChargedIn2024(unittest.TestCase):

    def test_self_employed_year_is_charged_the_health_services_fund(self):
        gap = _after_tax_income('employment') - _after_tax_income('self_employment')
        other = (
            compute_cpp2_contribution(GROSS, year=YEAR, province='quebec')['total_self_employed']
            + quebec_qpip_premium(GROSS, is_self_employed=True, year=YEAR)
            # The credit also lowers the Quebec abatement by 16.5% of itself (#350).
            + canada_employment_credit(GROSS, YEAR) * (1 - 0.165)
        )
        # Schedule F 2024: $60,000 is between the first cap and the second
        # threshold ($61,315), so the contribution is the $150 cap.
        self.assertAlmostEqual(gap - other, 150.0, places=2)


if __name__ == '__main__':
    unittest.main()
