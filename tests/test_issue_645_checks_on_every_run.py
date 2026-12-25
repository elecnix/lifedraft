"""Issue #645: every run stops on an amount that isn't a number, or an account below zero.

Both checks existed, but only tests ran them.
"""
import dataclasses
import json
import logging
import math
import re

import pytest

import input_contract
from countries.canada.adapter import CanadaAdapter
from optimizer import Optimizer
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import list_strategies
from test_golden_trajectory_581 import _run, golden_household_config
from test_issue_645_sale_below_its_debt import EXAMPLE, household, run
from test_issue_899_nadult_accumulators import _add_accumulator_adult
from trajectory_invariants import (
    _BALANCE_FIELDS, InvariantBreachedError, RUN_PATH_INVARIANTS, assert_run_invariants)
from year_result import YearResult

MONEY = [f.name for f in dataclasses.fields(YearResult) if isinstance(f.default, float)]


@pytest.fixture(scope="module")
def config():
    return SimulationConfig.from_dict(golden_household_config())


@pytest.fixture(scope="module")
def results():
    logging.disable(logging.ERROR)
    yield _run(golden_household_config())
    logging.disable(logging.NOTSET)


@pytest.fixture(scope="module")
def with_another_adult():
    """The shipped couple with their two children, and an adult child who works. Every id
    of a person starts with "private"."""
    text = json.dumps(_add_accumulator_adult(json.loads(EXAMPLE.read_text(encoding="utf-8"))))
    for old, new in (("p1", "a"), ("p2", "b"), ("ac", "c"), ("ca", "d"), ("cb", "e")):
        text = text.replace(f'"{old}"', f'"private_{new}"')
    doc = json.loads(text)
    config = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    config.projection_years = 3
    return config, FamilySimulation(config, adapter=CanadaAdapter(config)).run()


def changed(results, year, **amounts):
    return [dataclasses.replace(r, **amounts) if i == year else r
            for i, r in enumerate(results)]


def stop(results, config, plan=None):
    with pytest.raises(InvariantBreachedError) as error:
        assert_run_invariants(results, config, plan)
    return error.value


def test_the_checks_come_before_the_ones_that_compare_amounts():
    """A comparison with NaN is always false, so it finds nothing wrong."""
    assert RUN_PATH_INVARIANTS[:2] == ('no_nan_or_inf', 'no_negative_balances')


@pytest.mark.parametrize("wrong", [math.nan, math.inf, -math.inf])
def test_the_forced_cash_must_be_a_number(results, config, wrong):
    error = stop(changed(results, 3, forced_rrif_withdrawal=wrong), config)
    assert error.invariant_name == 'no_nan_or_inf'


def test_every_amount_of_a_year_must_be_a_number(results, config):
    """Read from the results themselves, so a new amount is checked too."""
    assert {'sale_bill', 'lif_withdrawal', 'forced_withdrawal_tax',
            'forced_withdrawal_to_spending', 'forced_withdrawal_reinvested'} < set(MONEY)
    for name in MONEY:
        assert name in str(stop(changed(results, 3, **{name: math.nan}), config))


def test_the_message_names_the_household_the_plan_the_year_and_the_field(results, config):
    message = str(stop(changed(results, 3, lif_withdrawal=math.nan), config, 'Balanced'))
    assert message == (
        "invariant 'no_nan_or_inf' failed in 1/46 year(s):\n"
        f"  - year {config.start_year + 3}: lif_withdrawal is NaN/inf "
        "(household of primary and spouse, plan 'Balanced') (value=nan)")


def test_the_message_names_the_household_the_plan_the_year_and_the_account(results, config):
    message = str(stop(changed(results, 3, non_reg_balance=-3830.68), config, 'Balanced'))
    assert message == (
        "invariant 'no_negative_balances' failed in 1/46 year(s):\n"
        f"  - year {config.start_year + 3}: non_reg_balance (the non-registered account) "
        "is negative (household of primary and spouse, plan 'Balanced') (value=-3830.68)")


def test_an_account_that_is_not_a_number_has_its_plain_name_too(results, config):
    message = str(stop(changed(results, 3, credit_facility_balance=math.inf), config))
    assert "credit_facility_balance (the line of credit) is NaN/inf" in message


def test_the_message_has_nothing_that_the_document_says_about_a_person(with_another_adult):
    """The loader gives an adult beyond the couple their id as a role."""
    config, results = with_another_adult
    assert [m['role'] for m in config.family_members] == ['primary', 'spouse', 'private_c']
    for amounts in ({'lif_withdrawal': math.nan}, {'total_tfsa': -500.0}):
        message = str(stop(changed(results, 1, **amounts), config))
        assert 'household of primary and spouse and another adult' in message
        assert 'private' not in message


def unsold(doc):
    del doc["properties"][-1]["sale"]


@pytest.mark.parametrize("savings, budget, size, allowed", [
    (1e13, 0, 'total_assets', 1.0), (1e16, 0, 'total_assets', 100.0),
    (0, 1e16, 'total_debt', 200.0)], ids=['$10 trillion', 'large savings', 'large debts'])
def test_the_rounding_allowed_follows_the_size_of_the_amounts(savings, budget, size, allowed):
    """$1 up to $100 trillion of assets or debts, then 1e-14 of them (as #717). The line of
    credit pays the budget of the two years."""
    doc = household(100_000, savings=savings, budget=budget, line=1e17, change=unsold)
    config = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    config.projection_years = 2
    results = FamilySimulation(config, adapter=CanadaAdapter(config)).run()
    assert getattr(results[1], size) == pytest.approx(savings or 2 * budget, rel=0.05)
    assert_run_invariants(changed(results, 1, non_reg_acb=-0.9 * allowed), config)
    error = stop(changed(results, 1, non_reg_acb=-1.1 * allowed), config)
    assert error.invariant_name == 'no_negative_balances'


def test_a_property_worth_less_than_its_debt_does_not_stop_the_run():
    """A cottage worth 100,000 owes 280,000 and isn't sold, and savings are small. The total
    counts the cottage less its mortgage, so it is below zero. No account is."""
    results = run(household(280_000, savings=20_000, line=900_000, change=unsold))
    assert all(r.total_assets < 0 for r in results.values())


BALANCE = re.compile(
    r"(balance|_acb|cost_basis|_rrsp|_tfsa|_fhsa|_lira|_lif|_debt|_loan|_mortgage)$")
# Names that match without being an account or a debt that a year ends with.
FLOWS = {'principal_sale_discharged_debt'}  # what the year of a sale repaid


def test_every_balance_of_the_results_is_checked():
    """A new account or debt fails here until the check covers it."""
    balances = {name for name in MONEY if BALANCE.search(name)} - FLOWS
    assert len(balances) > 25
    assert balances - set(_BALANCE_FIELDS) == set()


@pytest.mark.parametrize("name", list(_BALANCE_FIELDS))
def test_an_account_or_a_debt_below_zero_stops_the_run(results, config, name):
    """A debt below zero would be money that somebody owes to the household."""
    error = stop(changed(results, 3, **{name: -500.0}), config)
    assert error.invariant_name == 'no_negative_balances'
    assert f"{name} ({_BALANCE_FIELDS[name]}) is negative" in str(error)


@pytest.mark.parametrize("field, person, accounts", [
    ('child_accounts', 'a child', {
        'rrsp_balance', 'tfsa_balance', 'fhsa_balance', 'non_reg_balance', 'non_reg_acb',
        'loan_funded_principal'}),
    ('extra_adult_accounts', 'another adult', {'rrsp_balance', 'tfsa_balance'})])
@pytest.mark.parametrize("amount, check, said", [
    (-500.0, 'no_negative_balances', 'is negative'), (math.nan, 'no_nan_or_inf', 'is NaN/inf')])
def test_the_accounts_of_everyone_else_are_checked(
        with_another_adult, field, person, accounts, amount, check, said):
    """Each amount is changed in the record that the engine wrote."""
    config, results = with_another_adult
    *others, last = getattr(results[1], field)
    assert {key for key in last if BALANCE.search(key) or 'principal' in key} == accounts
    for account in accounts:
        error = stop(changed(results, 1, **{
            field: [*others, {**last, account: amount}]}), config)
        assert error.invariant_name == check
        assert f"{field}[{len(others)}].{account} (of {person}) {said}" in str(error)
        assert 'private' not in str(error)


@pytest.mark.parametrize("name, amount", [
    ('no_nan_or_inf', math.nan), ('no_negative_balances', -5_000.0)])
@pytest.mark.parametrize("engine", ["yearly", "monthly", "optimizer"])
def test_each_engine_stops_and_says_which_plan(monkeypatch, config, engine, name, amount):
    import optimizer
    import simulation
    step = 'monthly' if engine == 'monthly' else 'yearly'
    config = dataclasses.replace(config, projection_years=2, time_step=step)
    module = optimizer if engine == 'optimizer' else simulation
    real = module.assert_run_invariants
    monkeypatch.setattr(module, 'assert_run_invariants', lambda results, *rest: real(
        changed(results, 1, total_tfsa=amount), *rest))
    strategy = list_strategies()['balanced']
    with pytest.raises(InvariantBreachedError) as error:
        if engine == 'optimizer':
            Optimizer(config)._run_simulation(config, strategy)
        else:
            FamilySimulation(config, strategy=strategy).run()
    assert error.value.invariant_name == name
    assert f"plan {strategy.name!r}" in str(error.value)
