"""``plan_drawdown_net`` from plain numbers, for the tests that call the planner directly."""
from countries.canada.retirement_transition import plan_drawdown_net
from countries.canada.withdrawal_tax import BracketTax, Income


def plan_from_numbers(net_need, drawdown_order, canada, non_reg_balance, non_reg_acb,
                      marginal_rate=None, *, brackets=None, other_taxable_income=0.0, oas_gross=0.0,
                      oas_taken_back=0.0, bracket_target=None, bracket_fill_base=None,
                      per_member=None, oas_clawback_threshold=None, **options):
    """``marginal_rate`` is one rate for every dollar, for a test that gives no ``brackets``.
    ``per_member`` gives each adult's numbers. Without it, one person owns everything."""
    if brackets is None:
        brackets = [{'min': 0, 'max': None, 'rate': marginal_rate}]
    adults = per_member or {'household': {
        'other_taxable_income': other_taxable_income, 'oas_gross': oas_gross,
        'oas_taken_back': oas_taken_back, 'bracket_target': bracket_target,
        'bracket_fill_base': bracket_fill_base}}
    room = {}
    for who, numbers in adults.items():
        if numbers.get('bracket_target') is not None:
            base = numbers.get('bracket_fill_base')
            base = numbers['other_taxable_income'] if base is None else base
            room[who] = max(0.0, numbers['bracket_target'] - base)
    return plan_drawdown_net(
        net_need, drawdown_order, canada, non_reg_balance, non_reg_acb,
        BracketTax(2026, brackets, oas_clawback_threshold),
        {who: Income(qpp_cpp=numbers['other_taxable_income'], oas=numbers.get('oas_gross', 0.0))
         for who, numbers in adults.items()},
        bracket_room=room,
        oas_booked={who: numbers.get('oas_taken_back', 0.0) for who, numbers in adults.items()},
        **options)
