"""The program's own presets mean the same thing in a nominal and in a real document (#649)."""
import copy
import json

import pytest

import optimize
from dollars import price_growth
from simulation import FamilySimulation
from simulation_config import SimulationConfig
from test_tutorial_documents import DOCUMENTS

AS_OF = '2026-07-12'
OPTIONS = pytest.mark.parametrize('option', ['--overlay', '--preset'])


def household(dollars, **presets):
    """The tutorial's first adult, paid 60,000 for ten years, who has 100,000 in a TFSA and saves nothing."""
    doc = {**copy.deepcopy(DOCUMENTS[0].values[0]), 'properties': [], 'liabilities': [], 'dollars': dollars}
    if dollars == 'real':
        doc['real_base_year'] = 2026
    doc['people'][0]['incomes'] = [
        {'id': 'job', 'kind': 'employment', 'amount': 60_000, 'from': '2020-01-01', 'to': None}]
    doc['accounts'] = [{'id': 'pot', 'kind': 'tfsa', 'owner': 'p1', 'balance': {'amount': 100_000, 'as_of': AS_OF},
                        'acb': None, 'beneficiary': None, 'successor_holder': None, 'holdings': []}]
    doc['decisions']['horizon']['until_age'] = 55
    doc['assumptions']['savings_rate'] = 0
    doc['sensitivity'] = {**doc.get('sensitivity', {}), 'presets': presets}
    return doc


def after(option, doc, tmp_path, monkeypatch, name='conservative'):
    """What the command itself hands to the engine with this option."""
    source, exported = tmp_path / 'input.json', tmp_path / 'exported.json'
    source.write_text(json.dumps(doc))
    monkeypatch.setattr('sys.argv', ['optimize.py', '--input', str(source), option, name,
                                     '--export-config', str(exported)])
    optimize.main()
    return SimulationConfig.from_dict(json.loads(exported.read_text()))


@OPTIONS
@pytest.mark.parametrize('name', ['conservative', 'moderate', 'aggressive'])
def test_a_preset_buys_the_same_in_both_documents(option, name, tmp_path, monkeypatch):
    """"5% return, 1% raises, 3% inflation" leaves 1.94% and -1.94% above prices, in either kind of document."""
    lives = {}
    for dollars in ('nominal', 'real'):
        config = after(option, household(dollars), tmp_path, monkeypatch, name)
        growth = {'conservative': 0.03, 'moderate': 0.025, 'aggressive': 0.02}[name] if dollars == 'nominal' else 0
        lives[dollars] = [(year.total_family_income / (1 + growth) ** i, year.total_tfsa / (1 + growth) ** (i + 1))
                          for i, year in enumerate(FamilySimulation(config).run())]
    assert len(lives['real']) == 10 and lives['real'][-1][1] > 0
    for nominal, real in zip(lives['nominal'], lives['real']):
        assert nominal == pytest.approx(real)


@pytest.mark.parametrize('dollars, prices', [('nominal', 0.03), ('real', 0.0)])
def test_a_declared_preset_stays_in_the_unit_of_its_document(dollars, prices, tmp_path, monkeypatch):
    mine = {'investment_return': 0.04, 'salary_growth': 0.01, 'inflation': 0.03, 'label': 'Mine'}
    config = after('--overlay', household(dollars, conservative=mine), tmp_path, monkeypatch)
    first, second = FamilySimulation(config).run()[:2]
    assert first.total_tfsa == pytest.approx(104_000)
    assert second.total_family_income == pytest.approx(60_600)
    assert price_growth(config) == prices


@OPTIONS
@pytest.mark.parametrize('dollars, said', [
    ('nominal', 'This run uses a return of 5%, raises of 1% and inflation of 3% a year.'),
    ('real', 'This run uses a return of 1.94% and raises of -1.94% a year, both above inflation.')])
def test_the_command_says_what_it_really_uses(option, dollars, said, tmp_path, monkeypatch, capsys):
    """The label of the preset says "3% inflation" in both, and --preset kept the document's 2%."""
    source = tmp_path / 'input.json'
    source.write_text(json.dumps(household(dollars)))
    monkeypatch.setattr('sys.argv', ['optimize.py', '--input', str(source), option, 'conservative'])
    monkeypatch.setattr(optimize, 'run_optimization', lambda *a, **k: (_ for _ in ()).throw(InterruptedError))
    with pytest.raises(InterruptedError):
        optimize.main()
    printed = capsys.readouterr().out
    assert said in printed and '3% inflation' in printed
