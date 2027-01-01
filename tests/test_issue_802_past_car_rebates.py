"""The rebates of an electric car count only if the car is bought from the document's
date on (#802). Those of an older car are already in the declared balances.

The expected 12,000 is 5,000 from Ottawa and 7,000 from Quebec, in 2024.
https://tc.canada.ca/en/road-transportation/innovative-technologies/electric-vehicles/incentives-zero-emission-vehicles-izev
https://www.quebec.ca/en/transports/electric-transportation/financial-assistance-electric-vehicle/new-vehicle/amount-financial-assistance
"""

import pytest

from model_fidelity import active_approximations
from objective import compute_net_benefit, objective_cfg
from simulation import FamilySimulation
from test_issue_765_optimizer_estate import config, household, written_on

DAY = '2024-06-01'
CAR = {'id': 'car', 'acquisition_date': DAY, 'base_msrp': 45_000, 'trim_msrp': 50_000,
       'vehicle_class': 'car', 'propulsion': 'battery_electric', 'is_lease': False}
PAST, PRICE = 'past_car_rebate_not_counted', 'car_price_not_counted'


def dated(day, *cars, cash_flows=(), rate=0.0):
    """The household of #765, with everything declared on this day."""
    doc = written_on(household(), day)
    doc['zev_purchases'] = list(cars)
    doc['assumptions']['return_model']['rate'] = rate
    doc['cash_flows'] = list(cash_flows)
    cfg = config(doc)
    assert cfg.start_year == int(day[:4])
    return cfg


def net_benefit(cfg):
    settings = {**objective_cfg(cfg), 'zev_purchases': cfg.zev_purchases}
    return compute_net_benefit(FamilySimulation(cfg).run(), settings)


def notes(cfg):
    shown = [limit.id for limit in active_approximations(cfg.to_dict())]
    return [name for name in (PAST, PRICE) if name in shown]


@pytest.mark.parametrize('written, rebates, said', [
    ('2024-05-31', 12_000, [PRICE]),
    ('2024-06-01', 12_000, [PRICE]),
    ('2024-06-02', 0, [PAST]),
    ('2026-06-30', 0, [PAST]),
], ids=['the day before', 'the same day', 'the day after', 'two years after'])
def test_the_date_of_the_document_decides(written, rebates, said):
    cfg = dated(written, CAR)
    assert net_benefit(cfg) - net_benefit(dated(written)) == pytest.approx(rebates, abs=0.01)
    assert notes(cfg) == said


def test_each_car_has_its_own_date():
    cfg = dated('2024-06-02', CAR, {**CAR, 'id': 'next', 'acquisition_date': '2024-07-01'})
    assert net_benefit(cfg) - net_benefit(dated('2024-06-02')) == pytest.approx(
        12_000, abs=0.01)
    assert notes(cfg) == [PAST, PRICE]


def test_a_later_car_without_a_rebate_has_the_note_on_its_price():
    """Both programs are over in 2027, and its price isn't counted either."""
    late = {**CAR, 'acquisition_date': '2027-06-01'}
    assert notes(dated('2026-06-30', late)) == [PRICE]
    assert notes(dated('2026-06-30')) == []


@pytest.mark.parametrize('rate', [0.0, 0.05])
def test_the_price_can_be_declared_as_a_dated_cash_flow(rate):
    """What the note tells the household to do lowers the score by the price, and by
    what that money would have earned in the nine years that follow."""
    price = {'id': 'car_price', 'owner': None, 'date': DAY, 'amount': -50_000,
             'tax_treatment': 'not_applicable', 'description': 'Price of the car'}
    paid = net_benefit(dated('2024-01-15', CAR, cash_flows=[price], rate=rate))
    assert paid - net_benefit(dated('2024-01-15', CAR, rate=rate)) == pytest.approx(
        -50_000 * (1 + rate) ** 9, abs=0.01)
