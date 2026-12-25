#!/usr/bin/env python3
"""Issue #483 (DP#32): a field missing from a report's input must FAIL the
report, naming the field and the report -- it must never render as "$0".

The report is the only thing a person actually reads. Pre-fix every renderer
read its numbers through ``row.get(key, 0)``, so a result dict (or a
``year_by_year`` row) that never carried ``net_benefit``/``total_assets``
produced a confident ``$0`` instead of an error. For a financial rehearsal
tool a plausible zero is worse than an exception: it looks like an answer.

These tests drive the PUBLIC report API (``create_report``/``render``) and
assert on what a reader would see. The fixtures are the reporting layer's
INPUT CONTRACT -- the serialized dicts ``optimize`` hands it (a result row
plus ``dataclasses.asdict(YearResult)`` per year) -- not engine state, so
fabricating them tests the renderer rather than the fold (DP#11).
"""
import unittest
from dataclasses import asdict

import pytest

from output_plugins import OutputFormat, create_report
from report_fields import MissingReportField
from year_result import YearResult


def _year_rows(n=3):
    """Per-year rows in the shape the engine serializes: every ``YearResult``
    field present, fabricated round numbers (DP#4/DP#15)."""
    rows = []
    for y in range(1, n + 1):
        row = asdict(YearResult())
        row.update({
            'year': y,
            'mortgage_payment': 24000.0,
            'mortgage_interest': 12000.0,
            'mortgage_principal': 12000.0,
            'mortgage_balance': 340000.0 - y * 12000.0,
            'heloc_balance': 50000.0,
            'sm_qc_deductible': 2000.0,
            'rrsp_tax_savings': 8000.0,
            'readvance_tax_savings': 1000.0,
            'primary_marginal': 0.45,
            'total_family_income': 240000.0,
            'annual_savings': 40000.0,
            'total_assets': 900000.0 + y * 50000.0,
            'total_debt': 390000.0 - y * 12000.0,
            'contributions': {
                'primary_rrsp': 10000.0,
                'primary_tfsa': 7000.0,
                'non_reg': 3000.0,
            },
        })
        rows.append(row)
    return rows


def _result(**overrides):
    """One ranked result row: the keys ``optimize.evaluate_strategy_with_simulation``
    emits, plus the labels/candidates the sweep adds (DP#9 one spelling)."""
    row = {
        'label': 'LTV 60%',
        'strategy': 'readvanceable',
        'cash_out': 50000.0,
        'ltv': 0.60,
        'resp_cash_out': 0.0,
        'readvanceable_mortgage': True,
        'deduct_later': False,
        'net_benefit': 1200000.0,
        'future_value': 1500000.0,
        'total_debt': 300000.0,
        'after_tax_estate': 1500000.0,
        'objective_name': 'max_net_benefit',
        'objective_score': 1200000.0,
        'solvency': {'engaged': True, 'ruined': False, 'first_ruin_year': None},
        'ruined': False,
        'drawdown_shortfall': {'exhausted': False, 'first_shortfall_year': None},
        'exhausted': False,
        'runway': {
            'engaged': True,
            'runway_months': 36.0,
            'runway_months_bracket': [30.0, 42.0],
            'stress_begins_months': 0.0,
            'survives_horizon_months': None,
            'interpolated': True,
            'method': 'year-step',
            'first_ruin_year': None,
            'first_shortfall_year': None,
            'relies_on_credit_facility': False,
            'drew_registered': False,
            'unengaged_reason': None,
        },
        'rrsp_refusal': {'refused': False},
        'rrsp_deduction_carry_forward': {'declared': 0.0},
        'year_by_year': _year_rows(),
    }
    row.update(overrides)
    return row


def _cfg():
    """A mapped-contract-shaped base config (round numbers, role-based names)."""
    return {
        'family': {'members': [
            {'role': 'primary', 'gross_income': 160000.0,
             'rrsp_room_accumulated': 60000.0, 'tfsa_room_accumulated': 20000.0},
            {'role': 'spouse', 'gross_income': 80000.0,
             'rrsp_room_accumulated': 40000.0, 'tfsa_room_accumulated': 20000.0},
        ]},
        'property': {'house_value': 650000.0, 'mortgage_balance': 340000.0,
                     'margin_available': 150000.0},
        'accounts': {'resp_current_balance': 46000.0},
        'assumptions': {'investment_return': 0.06},
        'savings': {'rate': 0.15},
    }


def _render(fmt, results, cfg=None):
    return create_report(fmt, results, cfg if cfg is not None else _cfg()).render()


class TestMissingResultFieldFailsTheReport(unittest.TestCase):
    """A ranked result row that never carried a money field must stop the
    report -- not print the field as $0."""

    def test_text_report_fails_on_missing_net_benefit(self):
        results = [_result(), _result()]
        for r in results:
            del r['net_benefit']
        with self.assertRaises(MissingReportField) as ctx:
            _render(OutputFormat.TEXT, results)
        self.assertIn('net_benefit', str(ctx.exception))
        self.assertIn('text', str(ctx.exception).lower())

    def test_html_report_fails_on_missing_future_value(self):
        results = [_result(), _result()]
        del results[0]['future_value']
        with self.assertRaises(MissingReportField) as ctx:
            _render(OutputFormat.HTML, results)
        self.assertIn('future_value', str(ctx.exception))
        self.assertIn('html', str(ctx.exception).lower())

    def test_markdown_report_fails_on_missing_total_debt(self):
        results = [_result(), _result()]
        del results[1]['total_debt']
        with self.assertRaises(MissingReportField) as ctx:
            _render(OutputFormat.MARKDOWN, results)
        self.assertIn('total_debt', str(ctx.exception))
        self.assertIn('markdown', str(ctx.exception).lower())

    def test_json_report_fails_on_missing_net_benefit(self):
        results = [_result(), _result()]
        del results[1]['net_benefit']
        with self.assertRaises(MissingReportField) as ctx:
            _render(OutputFormat.JSON, results)
        self.assertIn('net_benefit', str(ctx.exception))
        self.assertIn('json', str(ctx.exception).lower())

    def test_result_field_present_but_none_fails(self):
        """``None`` is absence, not a value: ``{'net_benefit': None}`` must
        fail exactly like a missing key (DP#32)."""
        results = [_result(), _result(net_benefit=None)]
        with self.assertRaises(MissingReportField) as ctx:
            _render(OutputFormat.TEXT, results)
        self.assertIn('net_benefit', str(ctx.exception))


@pytest.mark.parametrize("fmt", list(OutputFormat))
def test_every_report_fails_on_a_missing_score(fmt):
    """The score orders the plans. Net benefit never stands in for it (#822)."""
    results = [_result(), _result()]
    del results[1]['objective_score']
    with pytest.raises(MissingReportField, match="objective_score"):
        _render(fmt, results)


class TestMissingYearFieldFailsTheReport(unittest.TestCase):
    """The per-year series is where the report draws its whole breakdown; a
    dropped year field must fail the report, not draw a $0 column."""

    def test_html_report_fails_on_missing_total_assets(self):
        results = [_result()]
        del results[0]['year_by_year'][1]['total_assets']
        with self.assertRaises(MissingReportField) as ctx:
            _render(OutputFormat.HTML, results)
        self.assertIn('total_assets', str(ctx.exception))
        self.assertIn('html', str(ctx.exception).lower())

    def test_markdown_report_fails_on_missing_total_rrsp(self):
        results = [_result()]
        del results[0]['year_by_year'][0]['total_rrsp']
        with self.assertRaises(MissingReportField) as ctx:
            _render(OutputFormat.MARKDOWN, results)
        self.assertIn('total_rrsp', str(ctx.exception))
        self.assertIn('markdown', str(ctx.exception).lower())

    def test_text_report_fails_on_missing_annual_savings(self):
        results = [_result()]
        del results[0]['year_by_year'][2]['annual_savings']
        with self.assertRaises(MissingReportField) as ctx:
            _render(OutputFormat.TEXT, results)
        self.assertIn('annual_savings', str(ctx.exception))

    def test_error_names_the_field_path_and_the_report(self):
        results = [_result()]
        del results[0]['year_by_year'][2]['mortgage_balance']
        with self.assertRaises(MissingReportField) as ctx:
            _render(OutputFormat.HTML, results)
        message = str(ctx.exception)
        # A reader must be able to go and find the field: name it, say which
        # year row and which report.
        self.assertIn('mortgage_balance', message)
        self.assertIn('year_by_year[2]', message)
        self.assertIn('html', message.lower())


class TestZeroIsStillAValue(unittest.TestCase):
    """The fix must not turn a REAL zero into an error -- zero is a value
    (DP#32), only ABSENCE is a defect."""

    def test_real_zero_net_benefit_renders_as_zero(self):
        results = [_result(net_benefit=0.0, objective_score=0.0),
                   _result(net_benefit=1000.0, objective_score=1000.0)]
        out = _render(OutputFormat.TEXT, results)
        self.assertRegex(out, r'\$\s+0\b')

    def test_real_zero_year_value_renders_as_zero(self):
        results = [_result()]
        results[0]['year_by_year'][1]['annual_savings'] = 0.0
        out = _render(OutputFormat.MARKDOWN, results)
        self.assertRegex(out, r'\$0\b')

    def test_uncontributed_account_is_an_explicit_zero_not_an_error(self):
        """``contributions`` is a sparse per-year map: a year that contributed
        nothing to an account genuinely has no key for it. That is a declared
        optional, so the report renders $0 rather than failing."""
        results = [_result()]
        results[0]['year_by_year'][0]['contributions'] = {}
        out = _render(OutputFormat.MARKDOWN, results)
        self.assertRegex(out, r'\$0\b')


class TestExistingReportsStillBuild(unittest.TestCase):
    """A complete result row must keep rendering in every format."""

    def test_all_four_formats_render_a_complete_row(self):
        for fmt in (OutputFormat.TEXT, OutputFormat.JSON,
                    OutputFormat.HTML, OutputFormat.MARKDOWN):
            with self.subTest(fmt=fmt):
                out = _render(fmt, [_result(), _result(cash_out=0.0, ltv=0.0)])
                self.assertGreater(len(out), 200)

    def test_household_without_a_property_still_renders(self):
        """No declared property is a REAL absence -- a renter -- not an unread
        field, so it renders $0 and must not fail."""
        cfg = _cfg()
        del cfg['property']
        out = _render(OutputFormat.TEXT, [_result()], cfg)
        self.assertIn('House $0', out)


if __name__ == '__main__':
    unittest.main()
