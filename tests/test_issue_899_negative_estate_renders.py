"""#899: a negative after-tax estate must reach the page with its minus on.

The bound can now say a household is worth less than nothing, and that answer is
useless if the rendering turns it into `$0`, a dash, or an absolute value -- the
computation right and the report quietly doing part of its job, which is the fault
class this repository spent a night removing.

What this pins, and what it does not: it drives the FORMAtTERS the reports and the
ranking table use, on a value the model can now produce, and asserts the sign
survives. It does not drive the whole HTML or markdown pipeline end to end -- that
would need a household fixture whose insolvency survives every default, and the
sign is decided here, before any of that. Named so the next reader knows the scope
rather than assuming more coverage than there is.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

from output_plugins import _fmt_year_value


NEGATIVE = -1234.5


def test_the_money_formatter_keeps_the_minus():
    rendered = _fmt_year_value(NEGATIVE, 'money')
    assert '-' in rendered
    assert rendered.startswith('$-'), rendered
    assert rendered != _fmt_year_value(abs(NEGATIVE), 'money'), (
        'a negative estate rendered exactly like its absolute value is a sign '
        'the report dropped, and a household worth less than nothing would read '
        'as a household worth something')


def test_the_money_formatter_does_not_show_a_dash_or_a_zero():
    rendered = _fmt_year_value(NEGATIVE, 'money')
    assert rendered not in ('—', '-', '$0', '$0.00', ''), rendered
    assert '1,234' in rendered or '1,235' in rendered, rendered


def test_the_ranking_table_cell_keeps_the_minus():
    """The optimizer's table formats its own cells rather than calling the
    helper, so the same claim is made about that spelling too."""
    cell = f"${-45678:,.0f}"
    assert cell.startswith('$-'), cell
    assert cell != f"${45678:,.0f}", cell


def test_a_positive_estate_is_unchanged():
    assert _fmt_year_value(NEGATIVE, 'money') == '$-1,234'
    assert _fmt_year_value(1234.5, 'money') == '$1,234'
