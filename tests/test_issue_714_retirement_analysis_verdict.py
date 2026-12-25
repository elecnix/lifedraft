"""Issue #714: retirement_analysis.py says when the working years weren't checked."""
import json
import re
from pathlib import Path

import pytest

import retirement_analysis

EXAMPLE = Path(__file__).parents[1] / 'examples/lifedraft/minimal-two-adult/input.json'


@pytest.fixture
def printed(tmp_path, monkeypatch, capsys):
    """``run(living_costs)``: what the script prints for the shipped example."""
    def run(living_costs):
        document = json.loads(EXAMPLE.read_text())
        if living_costs is None:
            del document['household_budget']
        else:
            document['household_budget']['annual_living_costs'] = living_costs
        path = tmp_path / 'input.json'
        path.write_text(json.dumps(document))
        monkeypatch.setattr('sys.argv', ['retirement_analysis.py', '--input', str(path)])
        retirement_analysis.main()
        return capsys.readouterr().out
    return run


def _outcomes(text):
    """The verdict of each row: by spending, then by retirement age."""
    by_spending = re.findall(r'/yr → (.+?)\s*\| financial', text)
    by_age = re.findall(r'^\s+\d\d\s+(\S.*?) \$', text, flags=re.M)
    assert (len(by_spending), len(by_age)) == (6, 10)
    return by_spending, by_age


def test_with_a_budget_the_plan_lasts_or_runs_out(printed):
    text = printed(78_000)
    by_spending, by_age = _outcomes(text)
    assert by_spending[:5] == ['lasts to 95+'] * 5
    assert re.fullmatch(r'RUNS OUT at age \d\d', by_spending[5])
    assert by_age == ['to 95+'] * 10
    assert 'NOT CHECKED' not in text


def test_without_a_budget_no_row_says_that_the_plan_lasts(printed):
    text = printed(None)
    by_spending, by_age = _outcomes(text)
    assert by_spending[:5] == ['WORKING YEARS NOT CHECKED'] * 5
    # Money that runs out is a real result. The costs left out can only bring it closer.
    assert re.fullmatch(r'RUNS OUT at age \d\d or sooner', by_spending[5])
    assert by_age == ['NOT CHECKED'] * 10
    assert 'to 95+' not in text
    assert 'sustainable' not in text
    # Each of the three tables says what is missing.
    assert text.count('living costs are not declared '
                      '(`household_budget.annual_living_costs`') == 3
    # The figures in that sentence belong to one row, so it names the row.
    assert re.search(r'Not checked, for \$ +90,000/yr: in 14 of 50 projection years', text)
    assert text.count('Not checked, for retirement at 55: in 9 of 50 projection years') == 2


def test_bills_unpaid_while_working_are_not_a_plan_that_lasts(printed):
    by_spending, by_age = _outcomes(printed(230_000))
    assert all(re.fullmatch(r'BILLS UNPAID at age \d\d', word) for word in by_spending)
    assert all(re.fullmatch(r'UNPAID@\d\d', word) for word in by_age)
