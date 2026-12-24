"""Run from the root of a checkout, with no argument. How much debt does the
deduction-timing comparison of optimize.py leave out, and does that change its
answer?

"as is" is optimize.simulated_deduct_timing, untouched. "refinanced" is the same
function, but each plan it evaluates starts from the configuration refinanced to
the loan it invests, as run_optimization does. Every run goes through the real
engine. It writes no file."""
import copy
import json
import logging
import os
import sys

logging.disable(50)
sys.path.insert(0, os.getcwd())
import input_contract
import optimize
from charge_limits import ChargeLimitExceededError
from scenario_overlay import apply_ltv_overlay, refinance_amortization_fallback
from simulation_state import margin_draw_for_lump_sum

engine = optimize.evaluate_strategy_with_simulation


def example(name, mortgage=None, line=None):
    doc = json.load(open(f"examples/lifedraft/{name}/input.json"))
    debts = {x["kind"]: x for x in doc["liabilities"]}
    if mortgage is not None:
        debts["mortgage"]["balance"]["amount"] = mortgage
        debts["heloc"]["limit"], debts["heloc"]["balance"]["amount"] = line
        doc["decisions"]["mortgage"].pop("structure_options", None)
    return input_contract.to_internal_config(doc)


def timing(cfg, refinanced):
    seen = {}

    def evaluate(*, name, config, lump_sum, deduct_later, **rest):
        before = config.mortgage_balance
        if refinanced and lump_sum > 0:
            config = apply_ltv_overlay(
                config, (before + lump_sum) / config.house_value,
                refinance_amortization_years=refinance_amortization_fallback(cfg))
        seen["invested"] = lump_sum
        seen["new debt"] = (config.mortgage_balance - before
                            + margin_draw_for_lump_sum(lump_sum, config.margin_available))
        result = engine(name=name, config=config, lump_sum=lump_sum,
                        deduct_later=deduct_later, **rest)
        seen.setdefault("scores", {}).setdefault(name, {})[deduct_later] = result["objective_score"]
        return result

    optimize.evaluate_strategy_with_simulation = evaluate
    try:
        answer = optimize.simulated_deduct_timing(copy.deepcopy(cfg))
    finally:
        optimize.evaluate_strategy_with_simulation = engine
    return seen, answer


def side(advantage):
    return "neutral" if abs(advantage) < 1 else "later" if advantage > 0 else "now"


for title, cfg in (
        ("minimal-two-adult", example("minimal-two-adult")),
        ("single-run-two-adult", example("single-run-two-adult")),
        ("minimal, 100,000 mortgage, 350,000 drawn of 400,000",
         example("minimal-two-adult", 100_000, (400_000, 350_000))),
        ("minimal, 340,000 mortgage, 5,000 drawn of 150,000",
         example("minimal-two-adult", 340_000, (150_000, 5_000)))):
    print(f"== {title}")
    found = {}
    for refinanced in (False, True):
        name = "refinanced" if refinanced else "as is"
        try:
            seen, answer = timing(cfg, refinanced)
        except ChargeLimitExceededError as error:
            print(f"  {name}: refused: {' '.join(str(error).split())[:300]}")
            continue
        found[name] = seen["scores"]
        print(f"  {name}: invested {seen['invested']:,.0f}, new debt {seen['new debt']:,.0f}, "
              f"left out {seen['invested'] - seen['new debt']:,.0f}")
        print(f"    shown [{answer['strategy']}] now {answer['deduct_now']:,.0f} later "
              f"{answer['deduct_later']:,.0f} -> {side(answer['advantage_later'])} "
              f"by {abs(answer['advantage_later']):,.0f}")
    if len(found) == 2:
        for plan, was in found["as is"].items():
            now = found["refinanced"][plan]
            a, b = was[True] - was[False], now[True] - now[False]
            print(f"    {plan[:44]:<44} as is {side(a):>7} {a:>12,.0f} | refinanced "
                  f"{side(b):>7} {b:>12,.0f}{'  CHANGES' if side(a) != side(b) else ''}")
print("done")
