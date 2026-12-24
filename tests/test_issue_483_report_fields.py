#!/usr/bin/env python3
"""Unit tests for ``report_fields`` -- the loud accessors behind issue #483.

The renderer tests (``tests/test_issue_483_report_missing_field.py``) drive the
report API; this file drives the accessor module directly (DP#11: unit tests
verify the module, integration tests verify the composition). Every guard in
here is a way a report could be handed a value that is not what it displays:
``True`` is not ``$1``, ``'123'`` is not a number, a list is not a mapping. Each
raises rather than coercing, because a coerced figure is the defect the module
exists to end.
"""
import unittest

from report_fields import (
    Fields, MissingReportField, ReportFieldError, ReportFieldType,
)

REPORT = 'test report'


def _fields(mapping, where='results[0]'):
    return Fields(mapping, report=REPORT, where=where)


class TestRequiredReads(unittest.TestCase):

    def test_num_returns_the_value(self):
        self.assertEqual(_fields({'x': 3}).num('x'), 3.0)

    def test_num_rejects_absence(self):
        with self.assertRaises(MissingReportField) as ctx:
            _fields({}).num('x')
        self.assertEqual(ctx.exception.field, 'x')
        self.assertEqual(ctx.exception.report, REPORT)
        self.assertEqual(ctx.exception.where, 'results[0]')
        self.assertIn('x', str(ctx.exception))
        self.assertIn(REPORT, str(ctx.exception))

    def test_num_rejects_none(self):
        with self.assertRaises(MissingReportField):
            _fields({'x': None}).num('x')

    def test_num_rejects_bool(self):
        """``True`` is not ``$1`` -- a boolean in a money field is a defect."""
        with self.assertRaises(ReportFieldType):
            _fields({'x': True}).num('x')

    def test_num_rejects_text(self):
        with self.assertRaises(ReportFieldType):
            _fields({'x': '123'}).num('x')

    def test_integer_accepts_int_and_integral_float(self):
        self.assertEqual(_fields({'y': 2026}).integer('y'), 2026)
        self.assertEqual(_fields({'y': 2026.0}).integer('y'), 2026)

    def test_integer_rejects_bool(self):
        with self.assertRaises(ReportFieldType):
            _fields({'y': True}).integer('y')

    def test_integer_rejects_fractional_and_text(self):
        with self.assertRaises(ReportFieldType):
            _fields({'y': 2026.5}).integer('y')
        with self.assertRaises(ReportFieldType):
            _fields({'y': '2026'}).integer('y')

    def test_text_accepts_empty_string_as_a_declared_value(self):
        """#606: an explicit ``label: ''`` is the caller choosing no label."""
        self.assertEqual(_fields({'label': ''}).text('label'), '')

    def test_text_rejects_non_string(self):
        with self.assertRaises(ReportFieldType):
            _fields({'label': 12}).text('label')

    def test_flag_accepts_bool_and_rejects_the_rest(self):
        self.assertTrue(_fields({'ok': True}).flag('ok'))
        with self.assertRaises(ReportFieldType):
            _fields({'ok': 1}).flag('ok')

    def test_texts_accepts_an_empty_list_and_rejects_the_rest(self):
        self.assertEqual(_fields({'names': []}).texts('names'), [])
        self.assertEqual(_fields({'names': ['lif']}).texts('names'), ['lif'])
        for wrong in ('lif', [1]):
            with self.assertRaises(ReportFieldType):
                _fields({'names': wrong}).texts('names')

    def test_mapping_returns_a_nested_loud_view(self):
        view = _fields({'block': {'x': 1}}).mapping('block')
        self.assertEqual(view.num('x'), 1.0)
        self.assertEqual(view.where, 'results[0].block')
        with self.assertRaises(MissingReportField) as ctx:
            view.num('absent')
        self.assertEqual(ctx.exception.where, 'results[0].block')

    def test_mapping_rejects_non_mapping(self):
        with self.assertRaises(ReportFieldType):
            _fields({'block': [1, 2]}).mapping('block')

    def test_rows_returns_one_view_per_row_with_its_path(self):
        rows = _fields({'series': [{'x': 1}, {'x': 2}]}).rows('series')
        self.assertEqual([r.num('x') for r in rows], [1.0, 2.0])
        self.assertEqual(rows[1].where, 'results[0].series[1]')

    def test_rows_rejects_non_list(self):
        with self.assertRaises(ReportFieldType):
            _fields({'series': {'x': 1}}).rows('series')

    def test_fields_rejects_a_non_mapping_row(self):
        with self.assertRaises(ReportFieldType):
            Fields([1, 2, 3], report=REPORT, where='results[0]')


class TestPresenceAndRaw(unittest.TestCase):

    def test_has_is_false_for_absent_and_none_only(self):
        f = _fields({'zero': 0, 'empty': '', 'none': None})
        self.assertTrue(f.has('zero'))     # zero is a value
        self.assertTrue(f.has('empty'))    # an explicit empty string is a value
        self.assertFalse(f.has('none'))    # None is absence
        self.assertFalse(f.has('absent'))

    def test_raw_hands_back_the_underlying_mapping(self):
        source = {'x': 1}
        self.assertIs(_fields(source).raw(), source)


class TestDeclaredOptionals(unittest.TestCase):
    """An optional read is the escape hatch, and it has to say why."""

    def test_opt_num_returns_the_fallback_for_absence(self):
        self.assertEqual(
            _fields({}).opt_num('x', absent=0.0,
                                reason='no such figure was declared for this row'),
            0.0)

    def test_opt_num_returns_none_for_the_no_override_sentinel(self):
        """A swept row that never set an income means "use the base one"."""
        self.assertIsNone(
            _fields({}).opt_num('primary_income', absent=None,
                                reason='the base income applies, not a $0 earner'))

    def test_opt_num_rejects_a_non_number(self):
        with self.assertRaises(ReportFieldType):
            _fields({'x': 'many'}).opt_num(
                'x', absent=0.0, reason='a fixture that carries no declared figure')

    def test_opt_text_returns_the_fallback_and_rejects_non_text(self):
        self.assertEqual(
            _fields({}).opt_text('name', absent='Primary',
                                 reason='an adult member carries no display name'),
            'Primary')
        with self.assertRaises(ReportFieldType):
            _fields({'name': 7}).opt_text(
                'name', absent='x', reason='a fixture that carries no display name')

    def test_opt_mapping_returns_an_empty_view_for_absence(self):
        view = _fields({}).opt_mapping(
            'property', reason='a household that declared no owned property')
        self.assertFalse(view.has('house_value'))
        self.assertEqual(
            view.opt_num('house_value', absent=0.0,
                         reason='the household declared no owned property'),
            0.0)

    def test_opt_mapping_rejects_non_mapping(self):
        with self.assertRaises(ReportFieldType):
            _fields({'property': 5}).opt_mapping(
                'property', reason='a household that declared no owned property')

    def test_a_short_reason_is_refused(self):
        """The reason is the price of declaring an absence legitimate -- a
        placeholder like ``'n/a'`` is not one (that is the silent zero again)."""
        with self.assertRaises(ValueError):
            _fields({}).opt_num('x', absent=0.0, reason='n/a')
        with self.assertRaises(ValueError):
            _fields({}).opt_text('x', absent='', reason='n/a')
        with self.assertRaises(ValueError):
            _fields({}).opt_mapping('x', reason='n/a')


class TestExceptionTaxonomy(unittest.TestCase):

    def test_both_failures_share_one_base(self):
        """A caller can catch one class for "this report input is unusable"."""
        self.assertTrue(issubclass(MissingReportField, ReportFieldError))
        self.assertTrue(issubclass(ReportFieldType, ReportFieldError))
        self.assertTrue(issubclass(ReportFieldError, Exception))

    def test_the_message_names_the_field_the_row_and_the_report(self):
        with self.assertRaises(MissingReportField) as ctx:
            _fields({}, where='results[2].year_by_year[7]').num('total_assets')
        message = str(ctx.exception)
        for part in ('total_assets', 'results[2].year_by_year[7]', REPORT):
            self.assertIn(part, message)
        self.assertIn('issue #483', message)


if __name__ == '__main__':
    unittest.main()
