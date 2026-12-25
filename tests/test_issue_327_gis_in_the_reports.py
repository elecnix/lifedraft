"""Issue #327: a report says when a plan counts on the Guaranteed Income Supplement."""
import re

import pytest

from output_plugins import OutputFormat, create_report
from test_output_plugins import _fake_year_by_year

_ADULT = {"gross_income": 50_000, "rrsp_room_accumulated": 0, "tfsa_room_accumulated": 0}
CFG = {"assumptions": {"start_year": 2026, "investment_return": 0.05,
                       "resp_eap_taxable_portion": 0.6, "resp_eap_tax_rate": 0.15},
       "family": {"members": [{"role": "primary", **_ADULT}, {"role": "spouse", **_ADULT}]},
       "property": {"house_value": 500_000, "mortgage_balance": 0, "margin_available": 0},
       "accounts": {"resp_current_balance": 0}}
LINE = ("counts on $3,000 of Guaranteed Income Supplement, starting in 2028, when you hold "
        "$700,000 of savings. The supplement depends on income, not on savings, so it can change "
        "with the rules or with the order in which you draw your accounts.")
KNOWN = ("The income of the year before isn't in the file, so 2026 uses what is known in January, "
         "and 2027 settles the difference with the actual income of 2026.")


def _plan(label, benefit, paid, due=(0, 0, 0, 0, 0)):
    years = _fake_year_by_year(5)
    for year, gis, settled_later in zip(years, paid, due):
        year.update(gis_income=gis, savings_balance=700_000.0, gis_correction_due=settled_later)
    return {"label": label, "strategy": label, "cash_out": 0, "resp_cash_out": 0,
            "readvanceable_mortgage": False, "deduct_later": False, "ltv": 0.1,
            "net_benefit": benefit, "future_value": 750_000, "total_debt": 0,
            "year_by_year": years}


def _text(kind, *plans):
    text = create_report(kind, results=list(plans), base_cfg=CFG).render()
    return re.sub(r"\s+", " ", text.replace("&#x27;", "'").replace("\\", ""))


@pytest.mark.parametrize("kind", [OutputFormat.TEXT, OutputFormat.MARKDOWN, OutputFormat.HTML])
class TestTheLine:
    def test_the_best_plan_receives_it(self, kind):
        text = _text(kind, _plan("best", 2_000, [0, 0, 1_000, 2_000, 0]))
        assert "This plan " + LINE in text
        assert KNOWN not in text

    def test_only_a_lower_plan_receives_it(self, kind):
        text = _text(kind, _plan("best", 2_000, [0] * 5), _plan("next", 1_000, [0, 0, 3_000, 0, 0]))
        assert "Plan 2 " + LINE in text

    def test_no_plan_receives_it(self, kind):
        assert "Guaranteed Income Supplement" not in _text(kind, _plan("best", 2_000, [0] * 5))

    def test_the_first_year_is_named_as_an_estimate(self, kind):
        text = _text(kind, _plan("best", 2_000, [1_000, 0, 0, 0, 0], [-1_000, 0, 0, 0, 0]))
        assert KNOWN in text
        assert ("In 2027, once the income of 2026 is known, $1,000 of it has to be paid back."
                in text)

    def test_what_has_to_be_paid_back_is_a_second_amount(self, kind):
        """Issue #824."""
        text = _text(kind, _plan("best", 2_000, [0, 0, 1_000, 2_000, 0], [0, 0, -400, 0, 0]))
        assert LINE in text
        assert ("In 2029, once the income of 2028 is known, $400 of it has to be paid back."
                in text)

    def test_what_the_government_still_pays_is_a_second_amount(self, kind):
        text = _text(kind, _plan("best", 2_000, [0, 0, 1_000, 2_000, 0], [0, 0, 250, 0, 0]))
        assert LINE in text
        assert "In 2029, once the income of 2028 is known, the government pays $250 more." in text
        assert "paid back" not in text


def test_the_savings_leave_out_the_equity_in_properties():
    from simulation import FamilySimulation, SimulationConfig
    home = {"id": "second_home", "value_share": 200_000, "acb_share": 200_000,
            "secured_share": 0.0, "net_equity": 200_000}
    (year,) = FamilySimulation(SimulationConfig(
        projection_years=1, start_year=2025, investment_return=0.0, non_reg_yield_rate=0.0,
        savings_rate=0.0, house_value=0, mortgage_balance=0, margin_available=0, children=[],
        family_members=[{"role": "primary", "gross_income": 0, "birth_year": 1970}],
        portfolio_data={"accounts": {"non_reg": {"balance": 30_000, "cost_basis": 30_000}}},
        properties=[home]), use_readvanceable=False).run()
    assert year.total_assets == pytest.approx(230_000)
    assert year.savings_balance == pytest.approx(30_000)
