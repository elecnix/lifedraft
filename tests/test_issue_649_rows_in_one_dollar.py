"""Rows that change inflation are compared in dollars of the same date (#649)."""
import json
from pathlib import Path

import pytest

import sweep
import voi
from objective import OBJECTIVES, ObjectiveFunction
from simulation_config import SimulationConfig
from test_issue_649_presets import household

# 100,000 at 6% for ten years, in dollars of 2026.
LEFT = 100_000 * 1.06 ** 10


def _document(tmp_path, dollars='nominal', **sweeps):
    doc = household(dollars)
    doc['assumptions'].update(inflation=0.02, return_model={'type': 'fixed', 'rate': 0.06})
    doc['sensitivity'] = {'presets': {}, 'sweeps': {}, **sweeps}
    path = tmp_path / 'input.json'
    path.write_text(json.dumps(doc))
    return str(path)


def _printed(monkeypatch, capsys, path, *options):
    monkeypatch.setattr('sys.argv', ['sweep.py', '--input', path, *options])
    sweep._main()
    return capsys.readouterr().out


DECLARED = pytest.mark.parametrize('declared', [
    {'sweeps': {'assumptions.inflation': [0.01, 0.04]}},
    {'grids': [{'axes': ['assumptions.inflation', 'assumptions.salary_growth'],
                'values': [[0.01, 0.04], [0.0, 0.03]]}]}])


@DECLARED
def test_each_row_shows_what_its_money_buys_at_the_documents_date(declared, tmp_path, monkeypatch, capsys):
    """Every row leaves 179,085 in 2036. That buys 162,123 of 2026 at 1% and 120,983 at 4%."""
    out = _printed(monkeypatch, capsys, _document(tmp_path, **declared))
    for inflation in (0.01, 0.04):
        assert f'{LEFT / (1 + inflation) ** 10:,.0f}' in out
    assert f'{LEFT:,.0f}' not in out


@DECLARED
def test_the_sentence_above_the_rows_is_true_for_each(declared, tmp_path, monkeypatch, capsys):
    out = _printed(monkeypatch, capsys, _document(tmp_path, **declared))
    assert "grow with inflation, at each row's own rate" in out
    assert 'inflation, 2% a year' not in out
    assert ("Salaries grow at each row's own rate instead." in out) == ('grids' in declared)
    assert "Each objective and estate below is in dollars of the document's date." in out


def test_a_sweep_of_something_else_still_states_the_rates(tmp_path, monkeypatch, capsys):
    out = _printed(monkeypatch, capsys, _document(
        tmp_path, sweeps={'assumptions.return_model.rate': [0.04, 0.06]}))
    assert 'grow with inflation, 2% a year.' in out
    assert f'{LEFT / 1.02 ** 10:,.0f}' in out


def test_a_real_document_has_nothing_to_convert(tmp_path, monkeypatch, capsys):
    out = _printed(monkeypatch, capsys, _document(
        tmp_path, 'real', sweeps={'assumptions.inflation': [0.01, 0.04]}))
    assert out.count(f'{LEFT:,.0f}') == 4
    assert 'Each objective and estate below is in constant dollars of 2026.' in out


@pytest.mark.parametrize('objective, sentence', [
    ('max_after_tax_income', 'The objective adds up dollars of different years, and each estate below is in '),
    ('min_years_to_mortgage_free', 'Each estate below is in ')])
def test_the_sentence_claims_no_conversion_that_was_not_done(objective, sentence, tmp_path, monkeypatch, capsys):
    out = _printed(monkeypatch, capsys, _document(tmp_path, sweeps={'assumptions.inflation': [0.01, 0.04]}),
                   '--objective', objective)
    assert sentence + "dollars of the document's date." in out


@pytest.mark.parametrize('objective, score', [
    ('max_probability_success', 1), ('min_years_to_mortgage_free', -1)])
def test_years_and_probabilities_are_left_alone(objective, score, tmp_path, monkeypatch):
    path = _document(tmp_path, sweeps={'assumptions.inflation': [0.01, 0.04]})
    rows = sweep.run_sweeps(json.loads(Path(path).read_text()), objective=OBJECTIVES[objective])
    assert [row['plan_objective_score'] for row in rows['assumptions.inflation']] == [score, score]


def test_the_value_of_knowing_inflation_is_what_it_buys(tmp_path, capsys):
    """The final balance is the same whatever inflation is, so this read $0."""
    voi.main(['--input', _document(tmp_path), '--no-cross-objective'])
    out = capsys.readouterr().out
    assert '(/assumptions/inflation)' in out.split('IRREDUCIBLE')[1].split('NO EFFECT')[0]
    assert "Dollar scores are in dollars of the document's date." in out


def test_every_objective_says_what_its_score_counts():
    counted = {name: objective.unit for name, objective in OBJECTIVES.items()}
    assert {name for name, unit in counted.items() if unit == 'last_year_dollars'} == {
        'max_net_benefit', 'max_terminal_wealth', 'min_retirement_gap', 'max_after_tax_estate',
        'min_after_tax_estate', 'max_family_after_tax_networth', 'max_cvar_terminal', 'max_p10_terminal'}
    assert {name for name, unit in counted.items() if unit == 'each_years_dollars'} == {
        'max_tax_savings', 'max_sm_savings', 'max_after_tax_income'}
    assert counted['min_years_to_mortgage_free'] == 'years'
    assert counted['max_probability_success'] == 'probability'


def test_an_objective_without_a_unit_is_not_converted_in_silence():
    with pytest.raises(ValueError, match='mine'):
        ObjectiveFunction(name='mine', fn=lambda r, c: 1.0).at_document_date(1.0, SimulationConfig())
