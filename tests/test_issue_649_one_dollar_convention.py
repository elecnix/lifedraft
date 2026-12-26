"""Issue #649: every amount of a nominal document is in dollars of its ``as_of`` date.

Returns, salaries and tax brackets rose with inflation, while the budget, the
retirement target, CPP/QPP, OAS and employer pensions kept the same number of dollars
for decades. A long projection then looked richer than the household would be.
"""
import copy
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import input_contract
import model_fidelity
import sensitivity
import tax_data
from _example_doc import minimal_example
from countries.canada.adapter import CanadaAdapter
from dollars import amounts_of_the_year
from scenario_overlay import ScenarioOverlay
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from strategy import AllocationStrategy, StrategyType
from tax_calculator import tax_on_income

START = 2026
INFLATION = 0.02
MODES = pytest.mark.parametrize("mode", ["yearly", "monthly"])


def _couple(mode, *, inflation, real_return=0.04, years=25, retirement=None,
            strategy=None, **over):
    """A couple of 60: one salary for five years, then pensions and registered savings.
    No debt and no taxable account, so nothing here is fixed in dollars."""
    settings = dict(
        projection_years=years, start_year=START, time_step=mode,
        investment_return=(1 + real_return) * (1 + inflation) - 1,
        non_reg_yield_rate=0.0, inflation=inflation, salary_growth=inflation,
        savings_rate=0.0, living_costs=45_000, house_value=0, mortgage_balance=0,
        mortgage_rate=0.0, margin_available=0, children=[], portfolio_data={},
        retirement_data={"spending_target": 70_000, **(retirement or {})},
        family_members=[
            {"role": "primary", "id": "primary", "gross_income": 80_000,
             "birth_year": 1966, "retirement_age": 65, "cpp_monthly_estimated": 1_200,
             "cpp_start_age": 65,
             "rrsp_balance": 700_000, "tfsa_balance": 100_000},
            {"role": "spouse", "id": "spouse", "gross_income": 0, "birth_year": 1966,
             "retirement_age": 65, "cpp_monthly_estimated": 800, "cpp_start_age": 65,
             "tfsa_balance": 80_000}])
    settings.update(over)
    config = SimulationConfig(**settings)
    return FamilySimulation(
        config, strategy, use_readvanceable=False,
        line_draw=config.line_draw(0.0)).run()


# ── The proof: one household, stated in nominal and in real dollars ──────────
#
# Once converted, the two runs agree to the cent. The households are simple on purpose,
# and these are the things they leave out:
#
# - A taxable account. Tax is paid on the gain in nominal dollars, inflation included,
#   so the household with inflation really is poorer. The last test of this group checks
#   that direction. It is the law, not a fault of the conversion.
# - A second account to sell from. The balances of the two runs differ a little (see the
#   test on balances), so one run empties the first account before the other does, and
#   that year's withdrawals are taxed differently.
# - Debts and other amounts fixed by a contract: inflation makes them lighter.
# - The rounding of the projected tax tables to the cent.

@pytest.fixture
def tables_not_rounded(monkeypatch):
    """The projected tax tables are rounded to the cent. Two households an inflation
    rate apart then differ by a few cents of tax, which would hide a real difference
    of that size: here the tables keep every decimal."""
    monkeypatch.setattr(tax_data, "round", lambda value, _digits=None: value, raising=False)
    monkeypatch.setattr(tax_data, "_DEFAULT_PROVIDER", None)


def _same_in_real_dollars(nominal, real, names):
    for name in names:
        converted = [getattr(r, name) / (1 + INFLATION) ** i
                     for i, r in enumerate(nominal)]
        assert converted == pytest.approx(
            [getattr(r, name) for r in real], abs=0.01), name


def _inflation_of_the_year(real, name):
    """For each year, 2 / 102 of every amount ``name`` so far, with the return since."""
    return [sum(getattr(r, name) * INFLATION / (1 + INFLATION) * 1.04 ** (last - year)
                for year, r in enumerate(real[:last + 1])) for last in range(len(real))]


def _in_dollars_of_the_next_year(results):
    """The balance at the end of each year, as a document of the next year states it."""
    return [r.total_assets / (1 + INFLATION) ** (i + 1) for i, r in enumerate(results)]


def _savers(mode, second_pay, second_rrsp_room, **shares):
    """A couple that saves 10% of its pay for 20 years, in nominal and in real dollars."""
    members = [{"role": role, "id": role, "gross_income": pay, "birth_year": 1986,
                "retirement_age": 65, "cpp_monthly_estimated": 1_000, "cpp_start_age": 65,
                "rrsp_balance": 100_000, "tfsa_balance": 50_000,
                "rrsp_room_accumulated": room, "tfsa_room_accumulated": 400_000}
               for role, pay, room in (("primary", 90_000, 200_000),
                                       ("spouse", second_pay, second_rrsp_room))]
    strategy = AllocationStrategy("savers", StrategyType.CUSTOM, spousal_rrsp_pct=0.0,
                                  resp_pct=0.0, non_reg_pct=0.0, **shares)
    return [_couple(mode, inflation=inflation, years=20, savings_rate=0.10,
                    family_members=members, strategy=strategy)
            for inflation in (INFLATION, 0.0)]


def _only_saved(results):
    """Nothing was sold and nothing went to a taxable account."""
    return not any(r.drawdown_income or r.solvency_shortfall or r.non_reg_balance
                   for r in results)


@MODES
def test_savings_are_the_same_household_in_nominal_and_in_real_dollars(
        mode, tables_not_rounded):
    """A couple that saves and never withdraws: the balances agree with no correction.

    The second adult has no pay and no RRSP room because of #605: whatever the plan says,
    30% of the savings left at that step goes to their RRSP while they have room, and its
    refund comes in after the year's growth. Once #605 is fixed, both can save here."""
    nominal, real = _savers(mode, 0, 0, rrsp_pct=0.0, tfsa_pct=1.0)
    _same_in_real_dollars(nominal, real, ("living_costs", "after_tax_income"))
    assert _in_dollars_of_the_next_year(nominal) == pytest.approx(
        [r.total_assets for r in real], abs=0.01)
    assert real[-1].total_assets > 300_000 * 1.04 ** 20 + 100_000
    assert _only_saved(nominal + real)
    # A refund comes in after the year's growth: the next test.
    assert [r.rrsp_tax_savings for r in nominal + real] == [0] * 40


@MODES
def test_a_refund_saved_at_the_end_of_the_year_loses_the_inflation_of_that_year(
        mode, tables_not_rounded):
    """The mirror of a withdrawal. The refund of an RRSP contribution is in dollars of
    the start of the year and is saved at its end, so 2 / 102 of it is missing."""
    nominal, real = _savers(mode, 60_000, 200_000, rrsp_pct=0.5, tfsa_pct=0.5)
    _same_in_real_dollars(nominal, real, ("living_costs", "after_tax_income",
                                          "rrsp_tax_savings"))
    assert all(r.rrsp_tax_savings > 1_000 for r in real)
    lost = _inflation_of_the_year(real, "rrsp_tax_savings")
    for last, (balance, r) in enumerate(zip(_in_dollars_of_the_next_year(nominal), real)):
        assert r.total_assets - balance == pytest.approx(lost[last], abs=0.01), last
    assert _only_saved(nominal + real)


def _retired(mode):
    """The couple in nominal and in real dollars, over years its money lasts. All of it
    is in one RRSP, so both runs sell from the same account every year. They need more
    than its forced minimum, so nothing goes to a taxable account (``_only_sold``)."""
    members = [{"role": "primary", "id": "primary", "gross_income": 80_000,
                "birth_year": 1966, "retirement_age": 65, "cpp_monthly_estimated": 1_200,
                "cpp_start_age": 65,
                "rrsp_balance": 1_200_000},
               {"role": "spouse", "id": "spouse", "gross_income": 0, "birth_year": 1966,
                "retirement_age": 65, "cpp_monthly_estimated": 800, "cpp_start_age": 65}]
    return [_couple(mode, inflation=inflation, years=20, family_members=members,
                    retirement={"spending_target": 100_000})
            for inflation in (INFLATION, 0.0)]


def _only_sold(results):
    """The RRSP paid for retirement every year, and nothing went to a taxable account."""
    return (all(r.drawdown_taxable > 0 for r in results[5:])
            and not any(r.non_reg_balance or r.drawdown_shortfall for r in results))


@MODES
def test_retirement_is_the_same_in_nominal_and_in_real_dollars(mode, tables_not_rounded):
    """Every yearly amount agrees with no correction."""
    nominal, real = _retired(mode)
    _same_in_real_dollars(nominal, real, (
        "cpp_income", "oas_income", "retirement_spending_target", "living_costs",
        "after_tax_income", "drawdown_income"))
    assert _only_sold(nominal) and _only_sold(real)


@MODES
def test_a_nominal_balance_keeps_the_inflation_of_the_year_of_each_withdrawal(
        mode, tables_not_rounded):
    """A yearly step takes the year's withdrawal at the end of the year, in dollars of
    its start. Inflation over that year, 2 / 102 of the withdrawal, stays in the account
    and earns the return. Nothing else separates the two balances."""
    nominal, real = _retired(mode)
    kept = _inflation_of_the_year(real, "drawdown_income")
    for last, (balance, r) in enumerate(zip(_in_dollars_of_the_next_year(nominal), real)):
        assert balance - r.total_assets == pytest.approx(kept[last], abs=0.01), last
    assert _only_sold(nominal) and _only_sold(real)


@MODES
def test_inflation_costs_tax_on_a_taxable_account(mode, tables_not_rounded):
    """The same couple with its money in a taxable account. Part of its gain is only
    inflation and is taxed all the same, so it must sell more for the same spending
    and it ends poorer than in real dollars."""
    account = {"accounts": {"non_reg": {"balance": 1_200_000, "cost_basis": 1_200_000}}}
    members = [{"role": role, "id": role, "gross_income": pay, "birth_year": 1966,
                "retirement_age": 65, "cpp_monthly_estimated": cpp,
                "cpp_start_age": 65}
               for role, pay, cpp in (("primary", 80_000, 1_200), ("spouse", 0, 800))]
    nominal, real = (_couple(mode, inflation=inflation, years=20, family_members=members,
                             portfolio_data=account, retirement={"spending_target": 100_000})
                     for inflation in (INFLATION, 0.0))
    assert not any(r.drawdown_shortfall for r in nominal + real)
    sold = [year for year, r in enumerate(real) if r.drawdown_income > 0]
    assert sold == list(range(5, 20))
    balances = _in_dollars_of_the_next_year(nominal)
    kept = _inflation_of_the_year(real, "drawdown_income")
    for year in sold:
        assert nominal[year].drawdown_income / (1 + INFLATION) ** year > real[year].drawdown_income
        assert balances[year] - real[year].total_assets < kept[year]


@MODES
def test_an_oas_amount_from_the_household_grows_once(mode):
    """The override already grew in the rule. It must not grow a second time."""
    results = _couple(mode, inflation=INFLATION, retirement={"oas_annual_max": 8_000})
    year = 10
    assert results[year].oas_income == pytest.approx(
        2 * 8_000 * (1 + INFLATION) ** year, abs=0.01)


@MODES
def test_frozen_brackets_do_not_freeze_the_budget_or_the_benefits(mode):
    results = _couple(mode, inflation=INFLATION, frozen_brackets=True)
    assert results[3].living_costs == pytest.approx(45_000 * (1 + INFLATION) ** 3)
    assert results[10].retirement_spending_target == pytest.approx(
        70_000 * (1 + INFLATION) ** 10)
    assert results[10].cpp_income == pytest.approx(
        (1_200 + 800) * 12 * (1 + INFLATION) ** 10)


@MODES
@pytest.mark.parametrize("frozen", [False, True])
def test_a_target_set_as_a_share_of_pay_keeps_its_buying_power(mode, frozen):
    """65% of the net pay of 2026, frozen brackets or not. On a grown pay and frozen
    brackets, the tax took more of it each year and the target fell behind prices."""
    results = _couple(mode, inflation=INFLATION, frozen_brackets=frozen,
                      retirement={"spending_target": None, "net_replacement_rate": 0.65})
    brackets = tax_data.default_tax_provider().get_combined_brackets(START, "quebec")
    first = 0.65 * (80_000 - tax_on_income(80_000, brackets))
    assert 35_000 < first < 45_000
    for year in (6, 10, 20):
        assert results[year].retirement_spending_target == pytest.approx(
            first * (1 + INFLATION) ** year, abs=0.01)


@MODES
def test_a_deduction_threshold_and_tuition_rise_with_prices(mode, tables_not_rounded):
    """One adult earns 130,000, deducts RRSP contributions down to 100,000 and studies in
    the first ten years. Stated in 2026 dollars or with inflation, the tax is the same."""
    def run(inflation):
        members = [
            {"role": "primary", "id": "primary", "gross_income": 130_000, "birth_year": 1986,
             "retirement_age": 65, "cpp_monthly_estimated": 1_000, "cpp_start_age": 65,
             "rrsp_balance": 100_000, "rrsp_room_accumulated": 200_000,
             "tfsa_room_accumulated": 400_000,
             "tuition_by_year": {year: 4_000.0 for year in range(START, START + 10)}},
            {"role": "spouse", "id": "spouse", "gross_income": 0, "birth_year": 1986,
             "retirement_age": 65, "cpp_monthly_estimated": 1_000, "cpp_start_age": 65,
             "tfsa_room_accumulated": 400_000}]
        strategy = AllocationStrategy(
            "later", StrategyType.CUSTOM, spousal_rrsp_pct=0.0, resp_pct=0.0,
            non_reg_pct=0.0, rrsp_pct=0.9, tfsa_pct=0.1)
        return _couple(mode, inflation=inflation, years=15, savings_rate=0.30,
                       living_costs=30_000, family_members=members, strategy=strategy,
                       deduct_later_bracket_target=100_000)
    nominal, real = run(INFLATION), run(0.0)
    _same_in_real_dollars(nominal, real, ("after_tax_income", "rrsp_tax_savings"))
    # 35,100 goes to the RRSP and only the 30,000 above the threshold is deducted.
    brackets = tax_data.default_tax_provider().get_combined_brackets(START, "quebec")
    assert real[1].rrsp_tax_savings == pytest.approx(
        tax_on_income(130_000, brackets) - tax_on_income(100_000, brackets), abs=0.01)
    # Tuition lowers the tax while it is paid.
    assert real[9].after_tax_income > real[10].after_tax_income + 500


@MODES
def test_only_the_pension_declared_indexed_grows(tmp_path, mode):
    """Two employer pensions in one couple: 12,000 indexed and 9,000 that isn't. Each
    amount is what it pays when it starts, and the indexed one rises from there."""
    doc = copy.deepcopy(minimal_example())
    doc["assumptions"]["time_step"] = mode
    doc["assumptions"]["inflation"] = INFLATION
    people = {p["id"]: p for p in doc["people"]}
    retires = {c["person"]: c["candidate_ages"][0] for c in doc["decisions"]["retirement_age"]}
    for person, amount, indexed in (("p1", 12_000, True), ("p2", 9_000, False)):
        born = people[person]["birth_date"]
        people[person].setdefault("benefits", {})["employer_pension"] = {
            "start_date": f"{int(born[:4]) + retires[person]}{born[4:]}",
            "annual_amount": amount, "indexed": indexed}
    path = tmp_path / "input.json"
    path.write_text(json.dumps(doc))
    config = SimulationConfig.from_dict(input_contract.load_and_map(str(path)))
    results = FamilySimulation(
        config, adapter=CanadaAdapter(config), line_draw=0.0).run()
    starts = [member["birth_year"] + member["retirement_age"] - START
              for member in config.family_members[:2]]
    assert min(starts) > 0 and max(starts) + 10 < len(results)
    for i, result in enumerate(results):
        indexed = 12_000 * (1 + INFLATION) ** (i - starts[0]) if i >= starts[0] else 0
        level = 9_000 if i >= starts[1] else 0
        assert result.pension_income == pytest.approx(indexed + level, abs=0.01), i


def test_each_kind_of_amount_follows_its_own_rule():
    """A dated expense, a gift, a rent and a carrying cost grow. A contract payment, an
    insurance premium and an amount with its own date stay as written."""
    config = SimulationConfig(
        inflation=INFLATION, living_costs=50_000,
        expense_segments=[{"amount": 10_000, "from": "2030-01-01", "to": None}],
        gifts=[{"id": "gift", "amount": 1_000}],
        properties=[{"value": 300_000, "rental": {"gross_rent_annual": 20_000,
                                                  "expenses_annual": 5_000,
                                                  "mortgage_interest_annual": 3_000},
                     "carrying_costs": {"annual_amount": 4_000, "fraction_of_value": 0.01},
                     "net_equity": 60_000,
                     "purchase": {"year": 2036, "closing_costs": 5_000,
                                  "financing": {"mortgage_amount": 240_000}}}],
        cash_flows=[{"amount": -620, "year": 2036}],
        installments=[{"monthly_amount": 100}])
    before = copy.deepcopy(config)
    later = amounts_of_the_year(config, 10)
    grown = (1 + INFLATION) ** 10
    [prop] = later.properties
    assert later.living_costs == pytest.approx(50_000 * grown)
    assert later.expense_segments[0]["amount"] == pytest.approx(10_000 * grown)
    assert later.gifts[0]["amount"] == pytest.approx(1_000 * grown)
    assert prop["rental"]["gross_rent_annual"] == pytest.approx(20_000 * grown)
    assert prop["rental"]["expenses_annual"] == pytest.approx(5_000 * grown)
    assert prop["carrying_costs"]["annual_amount"] == pytest.approx(4_000 * grown)
    assert prop["rental"]["mortgage_interest_annual"] == 3_000
    assert prop["purchase"] == before.properties[0]["purchase"]
    assert (prop["value"], prop["net_equity"]) == (300_000, 60_000)
    assert later.cash_flows == before.cash_flows
    assert later.installments == before.installments
    assert config == before


@MODES
def test_the_engine_charges_and_pays_the_converted_amounts(tmp_path, mode):
    """The four amounts of a document, through the whole engine, in 2036: a dated expense
    of 10,000, a cottage that costs 4,000 a year, a rent of 20,000 less 5,000 of
    expenses, and a gift of 1,000 to a child. Returns are zero, so the child's accounts
    rise by the gift alone."""
    shared = {"joint": [{"person": "p1", "pct": 0.5}, {"person": "p2", "pct": 0.5}]}

    def place(name, kind, **facts):
        return {"id": name, "kind": kind, "owner": shared, "acb": 300_000,
                "value": {"amount": 300_000, "as_of": "2026-06-30"},
                "designated_principal_residence_years": [], **facts}

    def run(change=None):
        doc = copy.deepcopy(minimal_example())
        doc["assumptions"].update(time_step=mode, inflation=INFLATION,
                                  salary_growth=INFLATION,
                                  return_model={"type": "fixed", "rate": 0.0})
        [child] = [person for person in doc["people"] if person["id"] == "ca"]
        child["room"]["tfsa"] = {"contribution_room": 50_000, "as_of": doc["as_of"]}
        doc["gifts"] = []  # the example has one of its own
        if change:
            change(doc)
        return _run_document(doc, tmp_path)

    grown = (1 + INFLATION) ** 10
    plain = run()
    expense = run(lambda doc: doc["household_budget"].update(expense_segments=[{
        "description": "daycare", "amount": 10_000, "from": "2030-01-01", "to": None,
        "non_discretionary": True}]))
    assert expense[10].expense_segment_outflow == pytest.approx(10_000 * grown, abs=0.01)
    cottage = run(lambda doc: doc["properties"].append(
        place("cottage", "recreational", carrying_costs={"annual_amount": 4_000})))
    assert (cottage[10].solvency_spending_outflow - plain[10].solvency_spending_outflow
            == pytest.approx(4_000 * grown, abs=0.01))
    rented = run(lambda doc: doc["properties"].append(place("flat", "rental", rental={
        "gross_rent_annual": 20_000, "expenses_annual": 5_000, "as_of": "2026-06-30"})))
    kept = [after.after_tax_income - before.after_tax_income
            for after, before in zip(rented, plain)]
    assert 7_000 < kept[0] < 11_000
    assert kept[10] == pytest.approx(kept[0] * grown, rel=1e-3)
    given = run(lambda doc: doc.update(gifts=[
        {"id": "gift", "from": "p1", "to": "ca", "amount": 1_000}]))

    def held(results, year):
        return sum(value for child in results[year].child_accounts
                   for name, value in child.items() if name.endswith("_balance"))
    assert held(plain, 10) == 0
    assert held(given, 10) - held(given, 9) == pytest.approx(1_000 * grown, abs=0.01)


def _run_document(doc, tmp_path):
    path = tmp_path / "input.json"
    path.write_text(json.dumps(doc))
    config = SimulationConfig.from_dict(input_contract.load_and_map(str(path)))
    return FamilySimulation(config, adapter=CanadaAdapter(config), line_draw=0.0).run()


@MODES
def test_nothing_grows_in_a_real_document(tmp_path, mode):
    """The inflation that a real document declares is there to convert other figures."""
    results = []
    for inflation in (INFLATION, 0.0):
        doc = copy.deepcopy(minimal_example())
        doc.update(dollars="real", real_base_year=2026)
        doc["assumptions"].update(time_step=mode, inflation=inflation, salary_growth=0.0)
        results.append(_run_document(doc, tmp_path))
    for name in ("living_costs", "retirement_spending_target", "cpp_income",
                 "oas_income", "after_tax_income", "total_assets"):
        declared, none = ([getattr(r, name) for r in run] for run in results)
        assert declared == none, name
        if name in ("living_costs", "retirement_spending_target", "cpp_income"):
            # Not only the same in both runs: the same from the first year it is paid.
            paid = [amount for amount in declared if amount]
            full = paid[1:-1] if name == "living_costs" else paid[-10:]
            assert full and full == pytest.approx([full[0]] * len(full), abs=0.01), name


@pytest.mark.parametrize("basis, projected, final", [
    # 100,000 earning 5% above prices that rise 4% a year, for ten years.
    ("nominal", 0.092, 100_000 * 1.092 ** 10), ("real", 0.05, 100_000 * 1.05 ** 10)])
def test_the_sensitivity_analysis_counts_inflation_once(monkeypatch, basis, projected, final):
    """9.2% with inflation at 4% is 5% above it, and leaves 162,889 in dollars of the
    document's date. The return used to lose inflation, on amounts that now grow with it."""
    config, seen = _sensitivity(monkeypatch, basis, final, inflation=0.03)
    result = sensitivity.run_scenario(config, ScenarioOverlay(
        label="one", mortgage_rate=0.05, inflation=0.04,
        investment_return=sensitivity.nominal_return(0.05, 0.04)))
    assert result["investment_return"] == pytest.approx(0.092)
    assert seen["return_model"]["rate"] == pytest.approx(projected)
    assert seen["assumptions"]["inflation"] == 0.04
    assert result["net_benefit"] == pytest.approx(162_889, abs=1)
    # The savings add up dollars of several years, so the saved table can't hold them.
    assert set(result) == {"investment_return", "heloc_rate", "inflation", "real_return",
                           "net_benefit", "strategy", "sm_worth"}
    assert result["sm_worth"] is True
    assert result["real_return"] == pytest.approx(0.05)


def _sensitivity(monkeypatch, basis, final, **settings):
    """A household, and what the optimizer is given instead of being run."""
    seen = {}

    def optimize(cfg, **_):
        seen.clear()
        seen.update(cfg)
        return [{"net_benefit": final, "strategy": "any", "sm_10yr_savings": 1_000.0,
                 "rrsp_total_savings": 2_000.0}]
    monkeypatch.setattr(sensitivity, "run_optimization", optimize)
    return SimulationConfig(projection_years=10, dollar_basis=basis, **settings), seen


@pytest.mark.parametrize("basis, before_inflation", [("nominal", 0.06), ("real", 1.06 * 1.02 - 1)])
def test_the_sensitivity_analysis_starts_from_the_declared_return(basis, before_inflation):
    """The shipped example declares 6%, with inflation at 2%. The analysis started from 7%, a
    default of the program, because a document's return never lands in `investment_return`."""
    doc = minimal_example()
    if basis == "real":
        doc.update(dollars="real", real_base_year=int(doc["as_of"][:4]))
    config = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    assert sensitivity.base_return(config) == pytest.approx(before_inflation)


@pytest.mark.parametrize("basis, own, at_five_percent", [
    # The return stays at 8.15% when inflation goes from 3% to 5%: 1.0815 / 1.05 - 1.
    ("real", 0.05, 0.03), ("nominal", 0.0815, 0.0815)])
def test_a_real_document_loses_buying_power_when_inflation_rises(
        monkeypatch, basis, own, at_five_percent):
    """A real document states 5% above inflation of 3%. Its own case must project at 5%,
    and a return drawn by the module, such as 7%, must lose the inflation drawn with it."""
    config, seen = _sensitivity(monkeypatch, basis, 1.0, inflation=0.03,
                                return_model_data={"type": "fixed", "rate": own})
    before = sensitivity.base_return(config)
    assert before == pytest.approx(0.0815)

    def projected(investment_return, inflation):
        sensitivity.run_scenario(config, ScenarioOverlay(
            label="one", mortgage_rate=0.05, inflation=inflation,
            investment_return=investment_return))
        return seen["return_model"]["rate"]
    assert projected(before, 0.03) == pytest.approx(own)
    assert projected(before, 0.05) == pytest.approx(at_five_percent)
    drawn = {"real": 1.07 / 1.025 - 1, "nominal": 0.07}[basis]
    assert projected(0.07, 0.025) == pytest.approx(drawn)


@pytest.mark.parametrize("basis", ["nominal", "real"])
def test_each_report_says_what_its_amounts_mean(tmp_path, monkeypatch, capsys, basis):
    """The two commands beside the main one: the sweeps, and the retirement ages."""
    import retirement_analysis
    import sweep
    doc = _document()
    if basis == "real":
        doc.update(dollars="real", real_base_year=2026)
    doc["sensitivity"] = {"presets": {}, "sweeps": {}}
    path = tmp_path / "input.json"
    path.write_text(json.dumps(doc))
    meaning = {"nominal": "grow with inflation, 2% a year.",
               "real": "constant dollars of 2026, and nothing grows with inflation. A loan keeps "
                       "its bank rate, balance and payments: inflation makes none of them lighter "
                       "here (issue #892)."}[basis]
    monkeypatch.setattr("sys.argv", ["sweep.py", "--input", str(path)])
    sweep._main()
    assert meaning in capsys.readouterr().out
    config = SimulationConfig.from_dict(input_contract.load_and_map(str(path)))
    config.projection_years = 1
    one_year = FamilySimulation(config, adapter=CanadaAdapter(config), line_draw=0.0).run()
    monkeypatch.setattr(retirement_analysis, "run_sim", lambda *_, **__: (one_year, config))
    monkeypatch.setattr("sys.argv", ["retirement_analysis.py", "--input", str(path)])
    retirement_analysis.main()
    said = " ".join(capsys.readouterr().out.split())
    assert meaning in said
    assert ("Each balance, estate and net benefit is in dollars of the year it is counted in"
            in said) == (basis == "nominal")


def test_the_sensitivity_report_says_what_its_amounts_mean(tmp_path, monkeypatch, capsys):
    import output_paths
    doc = _document()
    path = tmp_path / "input.json"
    path.write_text(json.dumps(doc))
    cfg = input_contract.load_and_map(str(path))
    monkeypatch.setattr(output_paths, "output_path", lambda name: tmp_path / name)
    monkeypatch.setattr(sensitivity, "run_optimization", lambda *_, **__: [
        {"net_benefit": 1_000.0, "strategy": "any"}])
    draw = sensitivity.monte_carlo
    monkeypatch.setattr(sensitivity, "monte_carlo",
                        lambda config, n_simulations: draw(config, n_simulations=5))
    sensitivity.print_sensitivity_report(SimulationConfig.from_dict(cfg), cfg)
    said = capsys.readouterr().out
    assert f"in dollars of {doc['as_of']}, the document's date, and grow with" in said
    assert "Every return below is before inflation is taken off" in said


def _document(**changes):
    doc = copy.deepcopy(minimal_example())
    doc["assumptions"].update(inflation=INFLATION, salary_growth=0.03)
    doc.update(changes)
    return doc


def _said(doc, tmp_path):
    import model_fidelity
    path = tmp_path / "input.json"
    path.write_text(json.dumps(doc))
    return "\n".join(model_fidelity.render_text(input_contract.load_and_map(str(path))))


def test_the_report_says_what_an_amount_means(tmp_path):
    doc = _document()
    said = _said(doc, tmp_path)
    assert (f"are in dollars of {doc['as_of']}, the document's date, and grow with "
            f"inflation, 2% a year. Salaries grow by 3% a year instead.") in said
    assert ("A one-time amount with its own date is in dollars of that date, but a yearly "
            "expense or tuition that starts later is in dollars of the document's date.") in said
    assert "Tax brackets are frozen" not in said
    assert "taken in dollars of the document's date" not in said
    doc["assumptions"]["tax_law_overrides"]["frozen_brackets"] = True
    assert "Tax brackets are frozen at their 2026 level, so tax takes" in _said(doc, tmp_path)


@pytest.mark.parametrize("raises, also", [(0.0, False), (0.01, True)])
def test_the_report_of_a_real_document_says_what_still_grows(tmp_path, raises, also):
    doc = _document(dollars="real", real_base_year=2026)
    doc["assumptions"]["salary_growth"] = raises
    said = _said(doc, tmp_path)
    assert "constant dollars of 2026, and nothing grows with inflation." in said
    assert ("Salaries still grow by 1% a year." in said) is also
    doc["assumptions"]["tax_law_overrides"]["frozen_brackets"] = True
    said = _said(doc, tmp_path)
    assert "Tax brackets are frozen at their 2026 level" in said
    assert ("so tax takes a larger share as income grows" in said) is also


@pytest.mark.parametrize("statement, said", [("2026-07-12", False), ("2024-03-01", True)])
def test_a_real_document_also_says_when_a_statement_has_another_date(
        tmp_path, statement, said):
    doc = _document(dollars="real", real_base_year=2026)
    doc["people"][0]["entitlements"] = {"cpp": {
        "estimated_monthly_at_65": 1_200, "claim_age": 65, "as_of": statement}}
    assert ("The amount on the CPP statement is taken in constant dollars of 2026."
            in _said(doc, tmp_path)) == said


@MODES
def test_every_year_is_converted_from_the_document_and_not_from_the_year_before(mode):
    results = _couple(mode, inflation=INFLATION, years=11)
    # The couple works for five years, then the target replaces the budget.
    assert [results[i].living_costs for i in (0, 1, 2, 10)] == pytest.approx(
        [45_000, 45_900, 46_818, 45_000 * 1.02 ** 10])
    assert results[10].retirement_spending_target == pytest.approx(85_329.61, abs=0.01)
    assert results[10].cpp_income == pytest.approx(29_255.87, abs=0.01)


@MODES
def test_a_projection_writes_nothing_into_the_household(tmp_path, mode):
    """A rule that wrote into the household would lose it: each year reads a new copy."""
    doc = _document()
    doc["assumptions"]["time_step"] = mode
    path = tmp_path / "input.json"
    path.write_text(json.dumps(doc))
    config = SimulationConfig.from_dict(input_contract.load_and_map(str(path)))
    before = copy.deepcopy(config.to_dict())
    run = FamilySimulation(config, adapter=CanadaAdapter(config), line_draw=0.0)
    first = [r.total_assets for r in run.run()]
    assert config.to_dict() == before
    again = FamilySimulation(config, adapter=CanadaAdapter(config), line_draw=0.0)
    assert [r.total_assets for r in again.run()] == first


@MODES
def test_the_supplement_for_low_incomes_follows_the_oas(mode):
    """A couple with 200 a month of CPP each stays under the exemption, so it receives
    the whole supplement: 10,384 in 2026, and as much in dollars of that year later."""
    poor = [{"role": role, "id": role, "gross_income": 0, "birth_year": 1958,
             "retirement_age": 65, "cpp_monthly_estimated": 100, "cpp_start_age": 65}
            for role in ("primary", "spouse")]
    results = _couple(mode, inflation=INFLATION, years=12, living_costs=0,
                      retirement={"spending_target": 0}, family_members=poor)
    for year in (1, 2, 10):
        assert results[year].gis_income == pytest.approx(
            10_384 * (1 + INFLATION) ** year, abs=0.01)
        assert results[year].oas_income == pytest.approx(
            2 * 8_908 * (1 + INFLATION) ** year, abs=0.02)
    # In a real document they are the same number every year.
    results = _couple(mode, inflation=INFLATION, years=12, living_costs=0, dollar_basis="real",
                      retirement={"spending_target": 0}, family_members=poor)
    for year in (1, 2, 10):
        assert results[year].gis_income == pytest.approx(10_384, abs=0.01)
        assert results[year].oas_income == pytest.approx(2 * 8_908, abs=0.02)


@MODES
def test_a_purchase_and_the_mortgage_beside_it_stay_paired(tmp_path, mode):
    """A cottage bought in 2031 for 300,000 with a mortgage of 200,000: the household
    pays 100,000 down and 10,000 of closing costs, whatever inflation is."""
    paid = {}
    for bought in (False, True):
        doc = copy.deepcopy(minimal_example())
        doc["assumptions"].update(time_step=mode, inflation=INFLATION)
        if bought:
            doc["properties"].append({
                "id": "cottage", "kind": "recreational", "acb": 300_000,
                "owner": {"joint": [{"person": "p1", "pct": 0.5},
                                    {"person": "p2", "pct": 0.5}]},
                "value": {"amount": 300_000, "as_of": "2026-06-30"},
                "designated_principal_residence_years": [],
                "purchase": {"year": 2031, "closing_costs": 10_000, "financing": {
                    "mortgage_amount": 200_000, "rate": 0.05, "rate_type": "fixed",
                    "amortization_years": 20}}})
        paid[bought] = _run_document(doc, tmp_path)[5]
    assert (paid[True].solvency_spending_outflow - paid[False].solvency_spending_outflow
            == pytest.approx(110_000, abs=0.01))
    assert paid[True].second_property_mortgage_originated == pytest.approx(200_000, abs=0.01)


@pytest.mark.parametrize("statement, said", [("2026-07-12", False), ("2024-03-01", True)])
@pytest.mark.parametrize("block, amount, when", [
    ("entitlements", "estimated_monthly_at_65", {"claim_age": 65}),
    ("benefits", "monthly_amount", {"start_date": "2045-04-01"})])
def test_the_report_says_when_the_cpp_statement_has_another_date(
        tmp_path, statement, said, block, amount, when):
    """The amount is used as if it were in dollars of the document's date, so the rule
    for an amount with its own date is not true of this one."""
    doc = _document()
    assert doc["as_of"] == "2026-07-12"
    doc["people"][0][block] = {"cpp": {amount: 1_200, "as_of": statement, **when}}
    assert ("The amount on the CPP statement is taken in dollars of the document's date."
            in _said(doc, tmp_path)) == said


@pytest.mark.parametrize("statement", ["2026-07-12", "2024-03-01"])
@pytest.mark.parametrize("rented", ["2026-07-12", "2025-12-31"])
def test_the_report_names_a_rental_and_a_cpp_statement_in_one_sentence(
        tmp_path, statement, rented):
    doc = _document()
    doc["people"][0]["entitlements"] = {"cpp": {
        "estimated_monthly_at_65": 1_200, "claim_age": 65, "as_of": statement}}
    doc["properties"].append({
        "id": "flat", "kind": "rental", "acb": 300_000,
        "owner": {"joint": [{"person": "p1", "pct": 0.5}, {"person": "p2", "pct": 0.5}]},
        "value": {"amount": 300_000, "as_of": "2026-06-30"},
        "designated_principal_residence_years": [],
        "rental": {"gross_rent_annual": 20_000, "expenses_annual": 5_000, "as_of": rented}})
    other_cpp, other_rent = statement != doc["as_of"], rented != doc["as_of"]
    said = _said(doc, tmp_path)
    assert ("The amount on the CPP statement and a rental's rent and expenses are taken in "
            "dollars of the document's date." in said) == (other_cpp and other_rent)
    assert ("The amount on the CPP statement is taken in dollars of the document's date."
            in said) == (other_cpp and not other_rent)
    assert ("A rental's rent and expenses are taken in dollars of the document's date."
            in said) == (other_rent and not other_cpp)
    assert said.count("taken in dollars of the document's date") == (other_cpp or other_rent)


@pytest.mark.parametrize("dollars, said", [
    ({"dollars": "nominal"}, "in dollars of 2026-06-30, the document's date"),
    ({"dollars": "real", "real_base_year": 2024}, "constant dollars of 2024")])
def test_a_saved_household_still_says_which_dollars_it_uses(dollars, said):
    """A sweep saves the household and loads it again, and the sentence lost its dates on the way (DP#24)."""
    doc = _document(as_of="2026-06-30", **dollars)
    config = SimulationConfig.from_dict(input_contract.to_internal_config(doc))
    saved = SimulationConfig.from_dict(config.to_dict()).to_dict()
    assert said in model_fidelity.amounts_lines(saved)[0]


@pytest.mark.parametrize("basis, inflation, said", [
    ("nominal", 0.02, True), ("nominal", 0.0, False), ("real", 0.02, False)])
def test_the_main_reports_say_in_which_dollars_their_totals_are(basis, inflation, said):
    """The sweeps convert their totals to the document's date, and the main reports don't."""
    doc = minimal_example()
    doc["assumptions"]["inflation"] = inflation
    if basis == "real":
        doc.update(dollars="real", real_base_year=2026)
    cfg = input_contract.to_internal_config(doc)
    sentence = ("Each balance, estate and net benefit is in dollars of the year it is counted in, "
                "so the last year's buy less than today's.")
    assert (sentence in "\n".join(model_fidelity.render_text(cfg))) == said
    assert (sentence in model_fidelity.to_dict(cfg)["amounts"]) == said
