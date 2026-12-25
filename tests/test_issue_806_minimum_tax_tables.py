"""Issue #806: the minimum tax reads the household's own tax tables, at its own
inflation rate, and the start year's when the household freezes its brackets.

A made-up retired couple lives on 600,000 a year from an account that is nearly
all gain, which makes the minimum tax apply. Each amount was worked out by hand:
83.5% x (minimum - basic federal tax). The account is the first adult's, and the
second adult's 8,908 of OAS is on their own return, which owes nothing (#610)."""

import pytest

from simulation import FamilySimulation
from simulation_config import SimulationConfig

STEPS = pytest.mark.parametrize('step', ['yearly', 'monthly'])


def _run(step, frozen, inflation=0.02, start_year=2026, years=10):
    return FamilySimulation(SimulationConfig.from_dict({
        'family': {'members': [
            {'role': role, 'birth_year': 1956, 'gross_income': 0, 'retirement_age': 65}
            for role in ('primary', 'spouse')], 'children': []},
        'accounts': {},
        'assumptions': {'start_year': start_year, 'projection_years': years,
                        'inflation': inflation, 'salary_growth': 0.0,
                        'investment_return': 0.05, 'frozen_brackets': frozen,
                        'time_step': step},
        'tax': {'province': 'quebec'},
        'portfolio': {'accounts': {'non_reg': {
            'balance': 10_000_000, 'cost_basis': 500_000}}},
        'retirement': {'spending_target': 600_000},
    })).run()


@STEPS
def test_frozen_brackets_keep_the_minimum_tax_of_the_start_year(step):
    """The same withdrawal on the same tables owes the same minimum tax every year."""
    years = _run(step, frozen=True)[1:]
    # 83.5% x (117,974.60 - 97,628.25)
    assert [y.amt_surcharge for y in years] == pytest.approx([16_989.21] * 9, abs=0.01)
    # Quebec: 19% x (761,989.44 - 183,680) - 87,640.60 of regular tax, + 50% of the
    # basic credit of 2,653.28 (#812)
    assert [y.qc_imr_surcharge for y in years] == pytest.approx([23_564.83] * 9, abs=0.01)


@STEPS
def test_the_minimum_tax_follows_the_household_inflation(step):
    """In 2030, the exemption is 181,440 x 1.04^4 = 212,259 instead of 196,397."""
    # 83.5% x (109,951.13 - 91,624.38)
    assert _run(step, frozen=False, inflation=0.04)[4].amt_surcharge == pytest.approx(
        15_302.84, abs=0.01)


@STEPS
def test_a_two_percent_household_does_not_move(step):
    # 83.5% x (114,080.82 - 94,714.57)
    assert _run(step, frozen=False)[4].amt_surcharge == pytest.approx(16_170.82, abs=0.01)


def test_a_run_frozen_at_2023_uses_the_exemption_of_2024():
    """The minimum tax changed by law in 2024. Freezing the brackets doesn't undo
    that, so the later years use 2024's exemption, 173,205, beside 2023's brackets."""
    years = _run('yearly', frozen=True, start_year=2023, years=2)
    # 83.5% x (120,793.72 - 101,397.11)
    assert years[1].amt_surcharge == pytest.approx(16_196.17, abs=0.01)


@pytest.mark.parametrize('frozen', [True, False])
def test_no_minimum_tax_is_worked_out_for_2023(frozen):
    years = _run('yearly', frozen=frozen, start_year=2023, years=1)
    assert years[0].realized_capital_gains > 600_000
    assert years[0].amt_surcharge == 0


def test_a_carried_credit_expires_by_calendar_year_with_frozen_brackets(monkeypatch):
    """Frozen brackets don't stop the seven years of the carry-forward."""
    import countries.canada.amt as amt
    seen = []
    carry = amt.carry_forward_amt_credit

    def record(credits, year, *rest):
        seen.append(year)
        return carry(credits, year, *rest)

    monkeypatch.setattr(amt, 'carry_forward_amt_credit', record)
    _run('yearly', frozen=True, years=4)
    # Eight calls a year: recover and book, for the federal tax and for Quebec's, for
    # each adult.
    assert seen == [year for year in (2026, 2027, 2028, 2029) for _ in range(8)]
