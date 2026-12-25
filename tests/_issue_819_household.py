"""Issue #819: a household whose best-scoring plan leaves a bill unpaid.

A retired couple needs 60,000 for one year and gets 17,816 of old age pension. They have
15,000 in a TFSA, and 30,000 of investments that their withdrawal order leaves out. A
personal loan of 24,000 is due that year, and the mortgage takes 811.59.

They can refinance their home for 100,000 or not. Without it, 60,000 - 17,816 + 24,000
+ 811.59 - 45,000 = 21,995.59 stays unpaid. With it, everything is paid.

Run from the root of the repository, to rank the choices in simulate.py and in optimize.py:

    PYTHONPATH=. python tests/_issue_819_household.py

All figures are invented.
"""
import copy
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT)]

from _example_doc import minimal_example  # noqa: E402
from test_input_contract import _load_example  # noqa: E402


def couple_with_an_unpaid_loan():
    """The input document. The refinance options are 'no_refi' and 'refi'."""
    doc = minimal_example()
    home, mortgage = copy.deepcopy(doc['properties'][0]), doc['liabilities'][0]
    adults = {'p1', 'p2'}
    doc['people'] = [p for p in doc['people'] if p['id'] in adults]
    for person, born in zip(doc['people'], ('1956-03-14', '1956-09-02')):
        person['relationships'] = [r for r in person['relationships'] if r['person'] in adults]
        person['birth_date'] = person['residency']['since'] = born
        person['incomes'] = []
    tfsa = next(a for a in doc['accounts'] if a['id'] == 'p1_tfsa')
    tfsa.update(balance={**tfsa['balance'], 'amount': 15_000}, holdings=[])
    investments = copy.deepcopy(next(a for a in _load_example()['accounts'] if a['id'] == 'joint_nonreg'))
    investments['balance']['amount'] = investments['acb'] = 30_000
    investments['holdings'] = []
    doc['accounts'] = [tfsa, investments]

    mortgage['balance']['amount'] = 10_000
    mortgage['amortization'] = {'years': 18, 'payment_monthly': 70}
    loan = {'id': 'personal_loan_a', 'owner': mortgage['owner'], 'kind': 'personal_loan', 'collateral': None,
            'balance': {**mortgage['balance'], 'amount': 24_000}, 'rate': 0.0, 'rate_type': 'fixed',
            'amortization': {'years': 1, 'payment_monthly': 2_000.0}}
    doc['liabilities'] = [mortgage, loan]
    doc['properties'] = [{**home, 'sale': None}]
    # Nothing else is owned, owed, given or saved.
    doc.update(cash_flows=[], gifts=[], private_loans=[], transaction_costs=[])
    doc['estate'].update(life_insurance=[], rollover_overrides=[])
    doc['household_budget'] = {'annual_living_costs': 60_000}
    beliefs = doc['assumptions']
    beliefs.update(savings_rate=0.0, salary_growth=0.0, inflation=0.0, return_model={'type': 'fixed', 'rate': 0.0})
    beliefs['mortality'] = [m for m in beliefs['mortality'] if m['person'] in adults]
    beliefs.pop('emergency_reserve', None)
    # The order leaves the investments out: only the yearly cash check sells them.
    beliefs['retirement'].update(spending_target=60_000, drawdown_order=['tfsa'])

    decisions = doc['decisions']
    decisions['horizon']['until_age'] = 70
    decisions['retirement_age'] = [{'person': p['id'], 'candidate_ages': [65]} for p in doc['people']]
    decisions['income'] = []
    decisions['mortgage'] = {'renewal_options': [], 'refinance_options': [
        {'id': 'no_refi', 'label': 'No refinance', 'cash_out': 0, 'amortization_years': 18},
        {'id': 'refi', 'label': 'Refinance', 'cash_out': 100_000, 'amortization_years': 25}]}
    return doc


def couple_with_an_unused_home_equity_line():
    """The same couple, with a home-equity line of 150,000 they owe nothing on.

    optimize.py shows its refinancing table (``LTV EXPLORATION``) only to a household
    that can still borrow on its home. The table lists the levels by loan-to-value. It
    shows "no refinance" with the highest net benefit, although 21,995.59 stays
    unpaid, and prints no warning."""
    doc = couple_with_an_unpaid_loan()
    line = copy.deepcopy(next(x for x in _load_example()['liabilities'] if x['id'] == 'heloc_main'))
    line['balance']['amount'] = 0
    line['owner'] = doc['liabilities'][0]['owner']
    doc['liabilities'].append(line)
    return doc


def refinancing_table(doc):
    """The plans behind optimize.py's refinancing table, best net benefit first.

    That order is this function's own: the table itself lists the levels by loan-to-value.

    Call it from a script with an ``if __name__ == '__main__'`` guard: optimize.py
    starts worker processes, and each one imports that script again."""
    import optimize
    from input_contract import load_and_map
    from objective import MAX_NET_BENEFIT

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'couple.json'
        path.write_text(json.dumps(doc), encoding='utf-8')
        plans = optimize.explore('ltv', load_and_map(str(path)), str(path), objective=MAX_NET_BENEFIT)
    return sorted((p for p in plans if not p.get('refinance_refused')), key=lambda p: -p['net_benefit'])


def couple_saving_in_a_tfsa_or_an_fhsa(payment=24_000):
    """A working couple without a home, for one year, with two ways to save 8,000.

    They earn 100,000 and spend 60,000. They have 10,000 in a TFSA and owe a loan
    ``payment``. The TFSA can pay it. An emergency never sells an FHSA, so with 24,000
    due the FHSA plan leaves 3,026.07 unpaid. At eb76a51a, optimize.py's main ranking
    put it first, 8,000.00 against 4,973.93 for the TFSA plan. Its score is 5,944.80
    from issue #774 on, which taxes an FHSA at death. Issue #822 ranks it last.

    Once an emergency can sell an FHSA (issue #720), that plan pays and ranks last."""
    doc = minimal_example()
    adults = ('p1', 'p2')
    doc['people'] = [p for p in doc['people'] if p['id'] in adults]
    for person, pay in zip(doc['people'], (60_000, 40_000)):
        person['birth_date'] = person['residency']['since'] = '1980-03-14'
        person['relationships'] = [r for r in person['relationships'] if r['person'] in adults]
        person['incomes'] = person['incomes'][:1]
        person['incomes'][0].update(amount=pay, employer_rrsp_match=None)
        person['room']['tfsa']['contribution_room'] = 50_000
        person['room']['rrsp']['contribution_room'] = 0
    first = doc['people'][0]
    first['room']['fhsa'] = {'contribution_room': 8_000, 'as_of': first['room']['tfsa']['as_of']}
    tfsa = next(a for a in doc['accounts'] if a['id'] == 'p1_tfsa')
    tfsa.update(balance={**tfsa['balance'], 'amount': 10_000}, holdings=[])
    fhsa = copy.deepcopy(next(a for a in doc['accounts'] if a['id'] == 'p2_fhsa'))
    fhsa.update(id='p1_fhsa', owner='p1', beneficiary='p2', holdings=[])
    fhsa['balance']['amount'] = 0
    doc['accounts'] = [tfsa, fhsa]
    # A loan payment, unlike a dated bill, isn't taken off the year's savings first.
    doc['liabilities'] = [{'id': 'personal_loan_a', 'owner': 'p1', 'kind': 'personal_loan', 'collateral': None,
                           'balance': {**tfsa['balance'], 'amount': payment}, 'rate': 0.0, 'rate_type': 'fixed',
                           'amortization': {'years': 1, 'payment_monthly': payment / 12}}]
    doc.update(properties=[], cash_flows=[], gifts=[], private_loans=[], transaction_costs=[])
    doc['household_budget'] = {'annual_living_costs': 60_000}
    doc['estate'].update(life_insurance=[], rollover_overrides=[])
    beliefs = doc['assumptions']
    beliefs.pop('emergency_reserve', None)
    beliefs['mortality'] = [m for m in beliefs['mortality'] if m['person'] in adults]
    beliefs.update(savings_rate=0.08, inflation=0.0, salary_growth=0.0, return_model={'type': 'fixed', 'rate': 0.0})
    decisions = doc['decisions']
    decisions['horizon']['until_age'] = 46
    decisions['retirement_age'] = [{'person': p, 'candidate_ages': [65]} for p in adults]
    decisions.update(income=[], mortgage={'renewal_options': [], 'refinance_options': []})
    shares = ('rrsp_pct', 'spousal_rrsp_pct', 'tfsa_pct', 'fhsa_pct', 'resp_pct', 'non_reg_pct')
    decisions['contribution_strategy'] = [
        {'id': kind, 'label': f'Save in the {kind.upper()}',
         'allocation': {**dict.fromkeys(shares, 0.0), f'{kind}_pct': 1.0},
         'use_smith': False, 'deduct_later': False, 'deduct_later_bracket_target': None}
        for kind in ('tfsa', 'fhsa')]
    return doc


def savers_with_a_home():
    """The couple above, with a home, a small mortgage and an unused line of 150,000.

    They can compare two mortgage structures, or draw 50,000 to invest. Without borrowing,
    the FHSA plan leaves bills unpaid and the TFSA plan pays: the mortgage only takes
    811.59 more, and the TFSA plan had 4,973.93 left."""
    doc = couple_saving_in_a_tfsa_or_an_fhsa()
    home = couple_with_an_unused_home_equity_line()
    doc['properties'] = home['properties']
    doc['liabilities'] += [x for x in home['liabilities'] if x['kind'] in ('mortgage', 'heloc')]
    line, = (x for x in doc['liabilities'] if x['kind'] == 'heloc')
    decisions = doc['decisions']
    decisions['mortgage'] = {
        'renewal_options': [],
        'refinance_options': [
            {'id': 'no_refi', 'label': 'No refinance', 'cash_out': 0, 'amortization_years': 18}],
        'structure_options': [
            {'id': 'all_mortgage', 'label': 'All mortgage', 'revolving_share': 0.0},
            {'id': 'readvanceable', 'label': 'Readvanceable', 'revolving_share': 0.0, 'readvanceable': True,
             'revolving_rate': 0.05, 'revolving_rate_type': 'variable'}]}
    decisions['borrow_to_invest'] = [
        {'id': 'draw', 'label': 'Draw 50,000', 'source': line['id'], 'amount': 50_000,
         'target_account': 'non_reg'}]
    return doc


def savers_with_a_fully_mortgaged_home():
    """The savers, with a home worth 12,500 and a mortgage of 10,000: 80% is already borrowed.

    So a refinance to the maximum brings no money, and without that money the FHSA plan
    leaves bills unpaid. They have two offers to renew their mortgage."""
    doc = savers_with_a_home()
    doc['properties'][0]['value']['amount'] = 12_500
    doc['liabilities'] = [x for x in doc['liabilities'] if x['kind'] != 'heloc']
    doc['decisions'].update(borrow_to_invest=[], mortgage={
        'refinance_options': [],
        'renewal_options': [
            {'id': 'three', 'label': '3-year fixed', 'rate': 0.03, 'type': 'fixed', 'term_years': 3},
            {'id': 'five', 'label': '5-year fixed', 'rate': 0.06, 'type': 'fixed', 'term_years': 5}]})
    return doc


def main_ranking(doc):
    """The plans of optimize.py's main ranking, in the order optimize.py returns them."""
    import optimize
    from input_contract import load_and_map
    from objective import MAX_NET_BENEFIT

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'couple.json'
        path.write_text(json.dumps(doc), encoding='utf-8')
        cfg = load_and_map(str(path))
        return optimize.explore('income_scenario', cfg, str(path),
                                ltv_max=optimize.max_refinance_ltv(cfg), objective=MAX_NET_BENEFIT)


def ranked_plans(doc):
    """The plans simulate.py builds for ``doc``, ranked by net benefit."""
    import simulate
    from input_contract import load_and_map
    from objective import MAX_NET_BENEFIT
    from ranking import rank_results
    from scenario_discovery import discover_anchors

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'couple.json'
        path.write_text(json.dumps(doc), encoding='utf-8')
        cfg = load_and_map(str(path))
        plans = [simulate.evaluate_overlay(cfg, plan['overlay'], plan['strategy_alloc'], objective=MAX_NET_BENEFIT)
                 for plan in simulate.build_all_overlays(cfg, discover_anchors(cfg))]
    return rank_results(plans, MAX_NET_BENEFIT).rows


def main():
    """The best plan of each refinance option in simulate.py, then of each amount
    borrowed in optimize.py's refinancing table, then optimize.py's main ranking."""
    shown = set()
    for row in ranked_plans(couple_with_an_unpaid_loan()):
        plan = row.result
        if plan['cash_out'] in shown:
            continue
        shown.add(plan['cash_out'])
        print({'rank': row.rank, 'cash_out': plan['cash_out'], 'score': round(row.score, 2),
               'ruined': plan['ruined'], 'exhausted': row.exhausted,
               'total_unmet': round(plan['drawdown_shortfall']['total_unmet'], 2),
               'uncovered_shortfall': round(plan['solvency']['uncovered_shortfall'], 2)})
    print("optimize.py, refinancing table:")
    shown = set()
    for plan in refinancing_table(couple_with_an_unused_home_equity_line()):
        if plan['ltv'] in shown:
            continue
        shown.add(plan['ltv'])
        print({'ltv': round(plan['ltv'], 3), 'score': round(plan['net_benefit'], 2),
               'ruined': plan['ruined'], 'exhausted': plan['exhausted'],
               'uncovered_shortfall': round(plan['solvency']['uncovered_shortfall'], 2)})
    print("optimize.py, main ranking:")
    for rank, plan in enumerate(main_ranking(couple_saving_in_a_tfsa_or_an_fhsa()), 1):
        print({'rank': rank, 'strategy': plan['strategy'], 'score': round(plan['net_benefit'], 2),
               'ruined': plan['ruined'], 'exhausted': plan['exhausted'],
               'uncovered_shortfall': round(plan['solvency']['uncovered_shortfall'], 2)})


if __name__ == '__main__':
    main()
