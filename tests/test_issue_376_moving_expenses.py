"""Issue #376: the moving-expense deduction (ITA s.62 / TA s.348).

## What is modelled

An individual who moves to start a job, a business, or full-time
post-secondary studies may deduct eligible moving costs against income
available to shelter them (CRA line 21900; Quebec TA s.348, TP-1 line 228).
The deduction is capped at that income and **the unused balance carries
forward** to later years.

The deduction rides the fold's existing ``(income_add, deduction)`` slot --
the same one private-loan interest (s.20(1)(c)) and rental interest use -- so it
reduces taxable income before `tax_on_income` through the one existing
mechanism rather than a new one (DP#9). The carry-forward lives in
``jurisdiction_state['canada']['moving_expense_carry_forward']``, keyed by
role, and is written onto `next_state` *outside* the fold because
`simulate_year_pure` is a pure function of explicit state (DP#26).

## Two places the engine knows less than the statute

Both are asserted in the tests rather than left for a reader to discover.

**The cap is the member's earned income, not their new-location income.** The
statute caps at employment and self-employment income earned *at the new
location*; this engine holds no locations. Earned income is an upper bound on
that, so the deduction can come out higher than the statute would allow. For a
student it can come out lower: the statute also allows the deduction against
taxable scholarships and research grants, which the engine does not count as
earned income.

**The 40 km test is the taxpayer's assertion.** Distance is not a quantity the
engine holds -- it knows neither endpoint's geography. Declaring an amount
asserts the move qualified; the schema says so in the field's description.

## What is NOT modelled

The issue's acceptance test also asks that income-tested credits (GST/HST,
solidarity, CWB, Quebec work premium) be recomputed on the reduced net income.
The projection does not price those credits (#745), so that half is not
claimed here. The family income that sets the CESG and QESI rates is gross
income in this engine, so the deduction does not lower it either.
"""
import pytest

from contract_errors import ContractAdaptationError
from countries.canada.moving_expenses import (
    claimed_moving_expenses, moving_expense_deduction,
)


class TestTheDeclaredAmountIsReadNotInferred:
    def test_a_declared_move_is_read_for_its_own_year(self):
        member = {'moving_expenses': [{'year': 2024, 'amount': 1500}]}
        assert claimed_moving_expenses(member, 2024) == 1500.0

    def test_another_year_claims_nothing(self):
        """The deduction belongs to the year of the MOVE. Carrying it forward
        as an expense every year would deduct the same cost repeatedly."""
        member = {'moving_expenses': [{'year': 2024, 'amount': 1500}]}
        assert claimed_moving_expenses(member, 2025) == 0.0

    def test_no_block_claims_nothing(self):
        assert claimed_moving_expenses({}, 2024) == 0.0

    def test_an_empty_list_claims_nothing(self):
        assert claimed_moving_expenses({'moving_expenses': []}, 2024) == 0.0

    def test_two_moves_in_one_year_sum(self):
        member = {'moving_expenses': [{'year': 2024, 'amount': 900},
                                      {'year': 2024, 'amount': 600},
                                      {'year': 2023, 'amount': 500}]}
        assert claimed_moving_expenses(member, 2024) == 1500.0

    def test_a_declared_zero_is_a_claim_of_zero_not_absence(self):
        """DP#32: 0 is a value. `amount: 0` must read as a claim of zero, which
        is the same answer here -- but the test pins that the key is READ, so
        a future `or` fallback cannot quietly turn it into something else."""
        member = {'moving_expenses': [{'year': 2024, 'amount': 0}]}
        assert claimed_moving_expenses(member, 2024) == 0.0

    def test_a_missing_amount_contributes_nothing(self):
        member = {'moving_expenses': [{'year': 2024}]}
        assert claimed_moving_expenses(member, 2024) == 0.0


class TestTheIncomeCapAndTheCarryForward:
    """CRA line 21900: capped at the available income, remainder carries."""

    def test_expenses_under_income_deduct_in_full(self):
        deduction, carry = moving_expense_deduction(1500.0, 25_000.0)
        assert deduction == 1500.0
        assert carry == 0.0

    def test_expenses_over_income_are_capped_and_the_rest_carries(self):
        """The issue's second case: $30,000 of expenses against $25,000 of
        income deducts $25,000 now and carries $5,000."""
        deduction, carry = moving_expense_deduction(30_000.0, 25_000.0)
        assert deduction == 25_000.0
        assert carry == 5_000.0

    def test_the_carried_balance_deducts_next_year(self):
        deduction, carry = moving_expense_deduction(0.0, 40_000.0,
                                                    carry_forward=5_000.0)
        assert deduction == 5_000.0
        assert carry == 0.0

    def test_a_carry_shrinks_with_the_income_available(self):
        deduction, carry = moving_expense_deduction(0.0, 2_000.0,
                                                    carry_forward=5_000.0)
        assert deduction == 2_000.0
        assert carry == 3_000.0

    def test_no_income_means_no_deduction_but_nothing_is_lost(self):
        """A retired year cannot shelter the expense, and the balance must
        SURVIVE it rather than evaporating."""
        deduction, carry = moving_expense_deduction(30_000.0, 0.0)
        assert deduction == 0.0
        assert carry == 30_000.0

    def test_nothing_claimed_and_nothing_carried_is_nothing(self):
        assert moving_expense_deduction(0.0, 50_000.0) == (0.0, 0.0)

    def test_a_claim_and_a_carry_are_pooled(self):
        """A second move adds to an outstanding balance, not alongside it."""
        deduction, carry = moving_expense_deduction(1_000.0, 40_000.0,
                                                    carry_forward=2_000.0)
        assert deduction == 3_000.0
        assert carry == 0.0

    def test_the_cap_binds_exactly_at_the_income(self):
        """Boundary: equal income and expenses deduct fully with nothing over."""
        deduction, carry = moving_expense_deduction(25_000.0, 25_000.0)
        assert deduction == 25_000.0
        assert carry == 0.0

    def test_one_dollar_over_the_income_carries_one_dollar(self):
        deduction, carry = moving_expense_deduction(25_000.01, 25_000.0)
        assert deduction == 25_000.0
        assert carry == pytest.approx(0.01)

    def test_a_negative_claim_never_creates_a_deduction(self):
        deduction, carry = moving_expense_deduction(-500.0, 25_000.0)
        assert deduction == 0.0
        assert carry == 0.0

    def test_negative_income_does_not_produce_a_negative_deduction(self):
        deduction, carry = moving_expense_deduction(1_000.0, -5_000.0)
        assert deduction == 0.0
        assert carry == 1_000.0


class TestTheContractCarriesTheDeclaration:
    """The schema leaf nothing reads would fail the schema-coverage guard; the
    mapper that drops it would make every test above vacuous."""

    def test_a_declared_move_reaches_the_member(self):
        from contract_people import _map_member
        person = {
            'id': 'primary', 'birth_date': '1985-05-05',
            'room': {'rrsp': None, 'tfsa': None, 'fhsa': None},
            'incomes': [], 'relationships': [],
            'moving_expenses': [{'year': 2026, 'amount': 1500}],
        }
        doc = {'as_of': '2026-01-01', 'people': [person],
               'decisions': {'retirement_age': [{'person': 'primary', 'candidate_ages': [65]}]}, 'family': {}}
        member = _map_member(doc, person['id'], 'primary', {})
        assert member.get('moving_expenses') == [{'year': 2026, 'amount': 1500}]

    def test_an_undeclared_move_leaves_no_key(self):
        """Absence stays absence -- a member with no move gets no key at all,
        so every pre-existing trajectory is untouched (DP#32)."""
        from contract_people import _map_member
        person = {
            'id': 'primary', 'birth_date': '1985-05-05',
            'room': {'rrsp': None, 'tfsa': None, 'fhsa': None},
            'incomes': [], 'relationships': [],
        }
        doc = {'as_of': '2026-01-01', 'people': [person],
               'decisions': {'retirement_age': [{'person': 'primary', 'candidate_ages': [65]}]}, 'family': {}}
        member = _map_member(doc, person['id'], 'primary', {})
        assert 'moving_expenses' not in member


    def test_a_move_before_the_projection_is_refused(self):
        """It would never be deducted: refused, not dropped (DP#32)."""
        from contract_people import _moving_expenses
        with pytest.raises(ContractAdaptationError, match='2025'):
            _moving_expenses(
                {'moving_expenses': [{'year': 2025, 'amount': 1500}]},
                'primary', '2026-06-01')

    def test_a_childs_move_is_refused(self):
        """A child is not taxed as an individual, so it would deduct nothing."""
        self._assert_refused(self._two_generations(), 'ca', 'dependent child')

    def test_an_additional_adults_move_is_refused(self):
        """Their tax is computed outside the deduction's reach."""
        from test_issue_899_nadult_accumulators import _add_accumulator_adult
        self._assert_refused(_add_accumulator_adult(self._two_generations()),
                             'ac', 'additional accumulating')

    @staticmethod
    def _two_generations():
        from test_issue_899_nadult_accumulators import (
            _load_example, _two_generation_subset)
        return _two_generation_subset(_load_example())

    @staticmethod
    def _assert_refused(doc, person_id, reason):
        import input_contract
        person = next(p for p in doc['people'] if p['id'] == person_id)
        person['moving_expenses'] = [{'year': 2030, 'amount': 1_500}]
        with pytest.raises(ContractAdaptationError, match=reason) as excinfo:
            input_contract.to_internal_config(doc)
        assert 'moving_expenses' in str(excinfo.value)


from simulation import FamilySimulation, SimulationConfig  # noqa: E402


def _simulate(time_step, moves=None, *, income=50_000, segments=None,
              retirement_age=95, role='primary', budget=10_000, lump_sum=0.0,
              rrsp_room=0.0):
    """Five flat years of one Quebec worker; the living costs are declared so
    ``after_tax_income`` -- what every solvency decision reads -- is filled."""
    member = {'role': 'primary', 'birth_year': 1985, 'gross_income': income,
              'retirement_age': retirement_age}
    if moves:
        member['moving_expenses'] = moves
    if segments:
        member['income_segments'] = segments
    member['rrsp_room_accumulated'] = rrsp_room
    members = [member]
    if role == 'spouse':
        member['role'] = 'spouse'
        members = [{'role': 'primary', 'birth_year': 1985,
                    'gross_income': 50_000, 'retirement_age': 95}, member]
    sim = FamilySimulation(SimulationConfig.from_dict({
        'assumptions': {'projection_years': 5, 'investment_return': 0.0,
                        'salary_growth': 0.0, 'inflation': 0.0,
                        'start_year': 2026, 'frozen_brackets': True,
                        'time_step': time_step},
        'savings': {'rate': 0.0},
        **({} if budget is None else
           {'household_budget': {'living_costs': budget}}),
        'property': {'house_value': 0, 'mortgage_balance': 0,
                     'mortgage_rate': 0.0, 'ltv_max': 0.80,
                     'current_payment_monthly': 0, 'amortization_years': 25,
                     'margin_available': 0},
        'family': {'members': members, 'children': []},
        'tax': {'province': 'quebec'}, 'accounts': {}, 'cash_flows': [],
    }), use_readvanceable=False, lump_sum=lump_sum)
    return sim, sim.run()


def _run(time_step, moves=None, **kwargs):
    sim, results = _simulate(time_step, moves, **kwargs)
    held = sim._state.jurisdiction_state.get('canada', {}).get(
        'moving_expense_carry_forward')
    return [r.after_tax_income for r in results], held


def _saving(time_step, moves, **kwargs):
    with_move, held = _run(time_step, moves, **kwargs)
    without, _ = _run(time_step, **kwargs)
    return [a - b for a, b in zip(with_move, without)], held


@pytest.mark.parametrize('time_step', ['yearly', 'monthly'])
class TestTheProjectionDeductsIt:
    """Through ``FamilySimulation.run()``, on both engines. An earlier version
    of this change wired the yearly engine only."""

    def test_a_small_move_saves_its_marginal_tax_once(self, time_step):
        """1,500 at the first combined Quebec bracket: 14% x 0.835 federal
        plus 14% provincial = 25.69%."""
        saving, held = _saving(time_step, [{'year': 2026, 'amount': 1_500}])
        assert saving == pytest.approx([1_500 * 0.2569, 0, 0, 0, 0], abs=0.01)
        assert held is None

    def test_the_excess_is_deducted_next_year_and_only_then(self, time_step):
        """60,000 against 50,000 of income: 10,000 is left for year 2, and
        nothing for year 3. A spent balance that stayed in the state used to
        be deducted again in every later year."""
        saving, held = _saving(time_step, [{'year': 2026, 'amount': 60_000}])
        assert saving[0] > 0
        assert saving[1:] == pytest.approx([10_000 * 0.2569, 0, 0, 0], abs=0.01)
        assert held is None

    def test_a_later_move_waits_for_its_year(self, time_step):
        saving, _ = _saving(time_step, [{'year': 2028, 'amount': 1_500}])
        assert saving == pytest.approx([0, 0, 1_500 * 0.2569, 0, 0], abs=0.01)

    def test_employment_insurance_cannot_absorb_it(self, time_step):
        """EI is taxed but it is not employment income: the year deducts
        nothing and the balance is kept."""
        ei = [{'from': '2026-01-01', 'to': '2031-01-01', 'amount': 30_000,
               'kind': 'ei'}]
        saving, held = _saving(time_step, [{'year': 2026, 'amount': 1_500}],
                               income=0, segments=ei)
        assert saving == pytest.approx([0] * 5)
        assert held == {'primary': 1_500}

    def test_an_undeclared_move_leaves_no_key(self, time_step):
        assert _run(time_step)[1] is None

    def test_a_spouses_move_is_deducted_from_their_own_tax(self, time_step):
        saving, _ = _saving(time_step, [{'year': 2026, 'amount': 1_500}],
                            role='spouse')
        assert saving == pytest.approx([1_500 * 0.2569, 0, 0, 0, 0], abs=0.01)

    def test_the_result_shows_what_was_deducted_and_what_is_left(self, time_step):
        _, results = _simulate(time_step, [{'year': 2026, 'amount': 60_000}])
        assert [r.moving_expenses_deducted for r in results] == [
            50_000, 10_000, 0, 0, 0]
        assert [r.moving_expenses_carried for r in results] == [
            10_000, 0, 0, 0, 0]

    def test_a_balance_left_at_the_end_is_reported(self, time_step, caplog):
        """Retired in 2026, so no earned income ever absorbs it."""
        _simulate(time_step, [{'year': 2026, 'amount': 1_500}], retirement_age=40)
        assert any('moving_expenses' in r.message and '1,500' in r.message
                   for r in caplog.records)

    @pytest.mark.parametrize('year', [2025, 2031])
    def test_a_move_outside_the_projection_is_refused(self, time_step, year):
        with pytest.raises(ValueError, match='moving_expenses.*2026-2030'):
            _simulate(time_step, [{'year': year, 'amount': 1_500}])

    def test_a_move_without_a_budget_is_refused(self, time_step):
        """Without living costs the engine keeps no after-tax income, so the
        tax saved would reach nothing."""
        for budget in (None, 0):
            with pytest.raises(
                    ValueError, match='household_budget.annual_living_costs'):
                _simulate(time_step, [{'year': 2026, 'amount': 1_500}],
                          budget=budget)

    @pytest.mark.parametrize('role', ['primary', 'spouse'])
    def test_a_very_large_move_owes_minimum_tax(self, time_step, role):
        """450,000 less a 400,000 move is taxed like 50,000, but half the
        deduction returns to the minimum-tax base: 250,000 is above the
        exemption, 50,000 would not be."""
        move = [{'year': 2026, 'amount': 400_000}]
        _, plain = _simulate(time_step, income=450_000, role=role)
        _, moved = _simulate(time_step, move, income=450_000, role=role)
        assert plain[0].amt_surcharge == 0
        assert moved[0].amt_surcharge > 0
        assert moved[1].amt_surcharge == 0


@pytest.mark.parametrize('role', ['primary', 'spouse'])
def test_the_monthly_lump_sum_refund_sees_the_deduction(role):
    """The RRSP refund on a year-0 lump sum is valued on the income the move
    leaves: 50,000 less 45,000 cannot save the tax of a full deduction."""
    def refund(moves):
        _, results = _simulate('monthly', moves, lump_sum=20_000,
                               rrsp_room=20_000, role=role)
        return results[0].total_assets
    assert refund([{'year': 2026, 'amount': 45_000}]) < refund(None)


class TestTheMinimumTaxSeesIt:
    """ITA s.127.52(1)(j): the deduction lowers regular taxable income, and
    half of it returns to the minimum-tax base."""

    @staticmethod
    def _assess(move):
        from rule_registry import RULES, YearWorkingState
        from test_issue_747_amt_parts import _amt_ctx
        ws = YearWorkingState(year=0)
        ws.drawdown_realized_capital_gain = 1_000_000.0
        ws.drawdown_taxable = 500_000.0
        ws.new_nonreg_bal = ws.new_nonreg_acb = 3_000_000.0
        RULES['amt'](ws, _amt_ctx(calendar_year=2026, primary_retired=False,
                                  primary_income_pre=150_000.0,
                                  moving_expenses_deducted=move))
        return ws

    def test_the_regular_base_drops_by_the_deduction(self):
        assert self._assess(0.0).amt_taxable_income - self._assess(
            100_000.0).amt_taxable_income == pytest.approx(100_000.0)

    def test_the_surcharge_rises(self):
        assert self._assess(100_000.0).amt_surcharge > self._assess(
            0.0).amt_surcharge > 0


def test_the_step_does_not_change_the_state_it_was_given():
    """``simulate_year`` is a pure step (DP#26): closing a balance must not
    clear it from the opening state another branch may still fold from."""
    from simulation import _set_moving_carry_forward, simulate_year
    member = {'role': 'primary', 'birth_year': 1985, 'gross_income': 50_000,
              'retirement_age': 95}
    sim = FamilySimulation(SimulationConfig.from_dict({
        'assumptions': {'projection_years': 1, 'start_year': 2026,
                        'salary_growth': 0.0, 'frozen_brackets': True},
        'family': {'members': [member], 'children': []},
        'tax': {'province': 'quebec'}, 'accounts': {}, 'cash_flows': [],
    }), use_readvanceable=False)
    sim.run()
    opening = sim._state
    _set_moving_carry_forward(opening, {'primary': 500.0})
    _, closing = simulate_year(opening, 0, sim._build_context())
    assert opening.jurisdiction_state['canada'][
        'moving_expense_carry_forward'] == {'primary': 500.0}
    assert 'moving_expense_carry_forward' not in closing.jurisdiction_state['canada']


@pytest.mark.parametrize('mode', ['grid', 'dp', 'monte_carlo', 'scipy'])
def test_every_optimizer_refuses_a_move_it_would_never_deduct(mode):
    """Two of them score a failed run as -inf, which would hide the refusal."""
    from dp_optimizer import DPOptimizer
    from monte_carlo_optimizer import MonteCarloOptimizer
    from optimizer import Optimizer
    from scipy_optimizer import ScipyOptimizer
    from countries.canada.strategies import STRATEGY_BALANCED
    sim, _ = _simulate('yearly')
    config = sim.config
    config.family_members[0]['moving_expenses'] = [{'year': 2050, 'amount': 1_500}]
    with pytest.raises(ValueError, match='moving_expenses.*2026-2030'):
        if mode == 'grid':
            Optimizer(config)._run_simulation(config, STRATEGY_BALANCED, False, False)
        elif mode == 'dp':
            DPOptimizer(config).optimize([STRATEGY_BALANCED])
        elif mode == 'monte_carlo':
            MonteCarloOptimizer(config, n_simulations=1).optimize([STRATEGY_BALANCED])
        else:
            ScipyOptimizer(config).optimize([STRATEGY_BALANCED])
