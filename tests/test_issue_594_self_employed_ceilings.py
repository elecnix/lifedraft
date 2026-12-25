"""Issue #594: the contribution ceilings of a self-employed adult follow the household's
own inflation, like its tax brackets. They always rose by 2% a year."""
import pytest

from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig

PAY = 300_000  # above every ceiling in every year


def _after_tax(kind, mode, inflation):
    config = SimulationConfig(
        projection_years=11, start_year=2026, time_step=mode, province="quebec",
        inflation=inflation, salary_growth=0.0, savings_rate=0.0, living_costs=30_000,
        house_value=0, mortgage_balance=0, margin_available=0,
        family_members=[{
            "role": "primary", "birth_year": 1985, "gross_income": PAY,
            "rrsp_room_accumulated": 0, "tfsa_room_accumulated": 0,
            "income_segments": [
                {"kind": kind, "amount": PAY, "from": "2026-01-01", "to": None}]}])
    return FamilySimulation(config, adapter=CanadaAdapter(config)).run()[10].after_tax_income


@pytest.mark.parametrize("mode", ["yearly", "monthly"])
@pytest.mark.parametrize("inflation", [0.02, 0.04])
def test_the_ceilings_of_2036_follow_the_households_inflation(mode, inflation):
    """By hand, at 4%. QPP: (76,700 x 1.04^9 - 3,500) x 12.6%, then 10,700 x 1.04^9 x 8%,
    from the ceilings published for 2027. QPIP: 103,000 x 1.04^10 x 0.764%. Health
    Services Fund: 1,000, a fixed maximum. That is 16,697 a year. At 2% it is 14,091,
    and that was charged whatever the inflation."""
    since_2026, since_2027 = (1 + inflation) ** 10, (1 + inflation) ** 9
    contributions = ((76_700 * since_2027 - 3_500) * 0.126 + 10_700 * since_2027 * 0.08
                     + 103_000 * since_2026 * 0.00764 + 1_000)
    assert contributions == pytest.approx({0.02: 14_091, 0.04: 16_697}[inflation], abs=1)
    # Only an employee has the federal credit on 1,501 of pay. The engine counts it in
    # full, without Quebec's abatement: that is #350.
    employee_credit = 1_501 * since_2026 * 0.14
    gap = _after_tax("employment", mode, inflation) - _after_tax("self_employment", mode, inflation)
    assert gap == pytest.approx(contributions + employee_credit, abs=0.05)
