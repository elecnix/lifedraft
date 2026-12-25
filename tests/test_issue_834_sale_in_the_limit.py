"""Issue #834: a sale's taxable gain is investment income for Quebec's limit on expenses.

Schedule N of the Quebec return (TP-1.D.N-V, 2025-12), line 34, adds the year's taxable gains
to the investment income. The program leaves them out until one return prices the whole year
(#329). A limit on the refund, worked out beside the prices, gave back tax that was never
charged.
"""
import copy

import pytest

import test_issue_1035_qc_cap as home_loan
from countries.canada.adapter import CanadaAdapter
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_issue_796_one_quebec_limit_per_person import STEPS


def the_sale_year(time_step):
    """The year, and all of the interest that Quebec could deduct in it. Paid 150,000, with
    480,000 borrowed at 5.5% to invest. A bill of 700,000 in year 10 makes them sell."""
    doc = copy.deepcopy(home_loan._cfg(projection_years=10))
    doc['cash_flows'] = [{'year': 2035, 'amount': -700_000, 'tax_treatment': 'post-tax'}]
    cfg = SimulationConfig.from_dict(doc)
    cfg.time_step = time_step
    years = FamilySimulation(cfg, adapter=CanadaAdapter(cfg), use_readvanceable=False,
                             deduct_later=False, lump_sum=home_loan.LUMP_SUM).run()
    return years[-1], years[-2].sm_qc_carry_forward + home_loan._traced_interest(years[-1])


@STEPS
def test_the_gain_is_large_enough_to_deduct_all_of_the_interest(time_step):
    """Without this, the test below would prove nothing."""
    year, everything = the_sale_year(time_step)
    assert everything == pytest.approx(39_730, abs=1)
    assert year.realized_capital_gains / 2 > everything


@pytest.mark.xfail(strict=True, reason=(
    '#834, waiting for #329: Quebec deducts 16,278 of interest in the year of the sale. '
    'The return deducts 39,730.'))
@STEPS
def test_the_gain_of_a_sale_lets_quebec_deduct_the_waiting_interest(time_step):
    year, everything = the_sale_year(time_step)
    assert year.sm_qc_deductible == pytest.approx(everything)
