"""The income tax of the adults of one household: one return each, for the whole year (#329).

An adult owes tax on all their income together: pay, QPP or CPP, OAS, employer pension,
withdrawals and the rest. The basic, age and pension amounts apply once to that total.
The cost of a withdrawal is the couple's tax with it, less the couple's tax without it.

``TaxReturn`` is a ``CoupleTax`` (``withdrawal_tax.py``), so a sale can be priced with it.
No rule uses it yet. ``tax_of_the_year`` still answers with ``BracketTax``.

Left out, and not guessed:
- dividends. ``Income`` has no field for them, because the taxable account pays the tax on
  what it distributes inside its own growth (#412). A return with dividends also needs
  their gross-up and their credit (#792).
- employees' premiums and the credit and deduction they give (#289)
- medical expenses, gifts and tuition, which their own rules take off the tax afterwards
- Quebec's credit for working from 65 on (#365) and its deduction for workers (#341)
- the Guaranteed Income Supplement (#327) and Quebec's senior assistance (#336)
- pension splitting between spouses (#343): the caller fixes the share and its direction
  before it searches for a withdrawal, so the split never flips during the search
- the federal and Ontario credits that a spouse could transfer (#789)
- a rental loss larger than the adult's other income: income stops at zero, and the rest of
  the loss isn't carried forward (#798)
- the health contributions: Quebec's fund (#330) and drug plan (#332), Ontario's premium (#795)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Dict, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from countries.canada.provinces.ontario.ontario_credits import ontario_surtax
from countries.canada.provinces.quebec.quebec_credits import (
    QC_RETIREMENT_INCOME_FACTOR, family_age_credit,
)
from countries.canada.retirement import get_oas_clawback_threshold, oas_given_back
from countries.canada.tax_calc import _tax_on_brackets, basic_personal_amount_credit
from countries.canada.withdrawal_tax import Income, Tax
from tax_data import TaxDataProvider, TaxYearData, default_tax_provider

AGE_AMOUNT_FROM = 65

# The most cash that one more dollar of income can bring: the dollar, plus the tax it
# removes. A dollar of RRIF or employer pension adds 1.25 to Quebec's retirement amount,
# worth 14 cents each, so the tax can fall by 17.5 cents. It happens while an adult's own
# income is under Quebec's basic amount and their spouse uses the credit. The federal and
# Ontario credits can't do this, because the program doesn't transfer them (#789).
MAX_CASH_PER_DOLLAR = 1.0 + QC_RETIREMENT_INCOME_FACTOR * 0.14

# An amount worked out by subtraction can fall this far under zero by rounding alone.
_ROUNDING = 1e-6


@dataclass(frozen=True)
class Adult:
    """What the return needs to know about an adult, besides their income. None of it
    changes while a sale of the year is searched."""
    age: int                              # on December 31
    lives_alone: Optional[bool] = None    # None: not declared, so the amount isn't given
    # What Quebec lets this adult deduct this year for interest on money borrowed to invest.
    # It limits it to investment income and carries the rest forward, so it can be less than
    # ``Income.interest_paid``, or more. The caller works it out: the limit isn't applied here.
    quebec_interest_allowed: Optional[float] = None


class ReturnLines(NamedTuple):
    """The lines of one adult's return. Credits are in dollars of tax."""
    net_income: float                     # before the OAS repayment is deducted
    oas_repaid: float
    taxable_income: float
    quebec_net_income: Optional[float]    # None outside Quebec
    quebec_taxable_income: Optional[float]
    federal_tax_before_credits: float
    federal_credits: float
    abatement: float
    federal_tax: float
    provincial_tax_before_credits: float
    provincial_credits: float
    provincial_tax: float
    unused_federal_credits: float
    unused_provincial_credits: float

    @property
    def total_tax(self) -> float:
        """Income tax only: ``oas_repaid`` is apart."""
        return self.federal_tax + self.provincial_tax


class _Totals(NamedTuple):
    net: float
    oas_repaid: float
    taxable: float

    @property
    def net_after_repayment(self) -> float:
        return self.net - self.oas_repaid


class _OwnPart(NamedTuple):
    """What an adult's return owes to their own income alone."""
    federal: _Totals
    provincial: _Totals
    federal_gross: float
    federal_credits: float
    provincial_gross: float
    provincial_credits: Optional[float]   # None in Quebec, where the couple shares a part


def _refuse_negative(role: str, adult: Adult, income: Income) -> None:
    if (min(income) >= -_ROUNDING and not math.isnan(sum(income))
            and adult.quebec_interest_allowed is None):
        return
    amounts = income._asdict()
    if adult.quebec_interest_allowed is not None:
        amounts['quebec_interest_allowed'] = adult.quebec_interest_allowed
    for name, value in amounts.items():
        if not value >= -_ROUNDING:       # also refuses a value that isn't a number
            raise ValueError(f"{name} of {role} must be zero or more, got {value!r}")


def _gross(income: Income) -> float:
    return (income.pay + income.self_employment + income.rent + income.interest
            + income.qpp_cpp + income.oas + income.employer_pension + income.rrsp
            + income.rrif_or_lif + income.taxable_gains + income.other)


def _federal_totals(income: Income, oas_threshold: float) -> _Totals:
    net = max(0.0, _gross(income) - income.interest_paid - income.other_deductions)
    repaid = oas_given_back(income.oas, net, oas_threshold)
    return _Totals(net, repaid, max(0.0, net - repaid - income.losses_carried_forward))


def _quebec_totals(adult: Adult, income: Income, oas_repaid: float) -> _Totals:
    """Quebec's return deducts the same OAS repayment (line 250) and its own interest."""
    interest = adult.quebec_interest_allowed
    if interest is None:
        if income.interest_paid > 0:
            raise ValueError("quebec_interest_allowed is required with interest_paid: "
                             "Quebec limits that deduction")
        interest = 0.0
    net = max(0.0, _gross(income) - interest - income.other_deductions)
    return _Totals(net, oas_repaid, max(0.0, net - oas_repaid))


_FEDERAL_FORM = ('basic_personal_amount', 'age_amount', 'age_amount_threshold',
                 'age_amount_reduction_rate', 'pension_income_amount')
_REQUIRED = {
    'federal': _FEDERAL_FORM + ('canada_employment_amount', 'bpa_phaseout_threshold',
                                'bpa_phaseout_end', 'bpa_minimum'),
    'ontario': _FEDERAL_FORM + ('on_surtax_threshold_1', 'on_surtax_rate_1',
                                'on_surtax_threshold_2', 'on_surtax_rate_2'),
    'quebec': ('basic_personal_amount', 'qc_age_amount', 'qc_living_alone_amount',
               'qc_retirement_income_amount', 'qc_age_credit_reduction_threshold',
               'qc_age_credit_reduction_rate', 'qc_non_refundable_credit_rate',
               'provincial_abatement'),
}


def _year_record(provider: TaxDataProvider, year: int, government: str) -> TaxYearData:
    """The year's figures. None of these amounts is ever zero in law, so a zero means that
    the record lacks it, and the credit would vanish without a word."""
    data = provider.get_year_data(year, 'canada', government)
    missing = [name for name in _REQUIRED[government] if not getattr(data, name) > 0]
    if missing:
        raise ValueError(f"the {government} tax record for {year} lacks: {', '.join(missing)}")
    return data


def _credits(adult: Adult, income: Income, totals: _Totals, data: TaxYearData,
             rate: float) -> float:
    """Basic, age and pension amounts at the lowest rate: the federal rules, which Ontario
    follows with its own amounts."""
    net = totals.net_after_repayment
    # The helper limits the claim to the income. The whole amount is wanted here, so that
    # an unused part shows as unused.
    basic = basic_personal_amount_credit(
        data.basic_personal_amount, 1.0, max(net, data.basic_personal_amount),
        data.bpa_phaseout_threshold, data.bpa_phaseout_end, data.bpa_minimum)
    age = 0.0
    if adult.age >= AGE_AMOUNT_FROM:
        over = max(0.0, net - data.age_amount_threshold)
        age = max(0.0, data.age_amount - data.age_amount_reduction_rate * over)
    # RRIF and LIF income qualifies only from 65 (line 31400).
    eligible = income.employer_pension + (
        income.rrif_or_lif if adult.age >= AGE_AMOUNT_FROM else 0.0)
    return rate * (basic + age + min(data.pension_income_amount, eligible))


def _quebec_shares(adults: Sequence[Adult], incomes: Sequence[Income],
                   totals: Sequence[_Totals], needs: Sequence[float],
                   data: TaxYearData) -> List[float]:
    """Each adult's share of the household's age and retirement credit (Schedule B, part B).

    A couple splits it as they like, so it goes where tax is left to pay (``needs``): the
    first adult up to their need, then the second. What nobody needs stays with the first.
    Someone who works adds their net income to the reduction, and uses a share like anyone.
    """
    pool = family_age_credit(
        sum(t.net_after_repayment for t in totals),
        [(a.age, a.lives_alone is True, i.employer_pension + i.rrif_or_lif)
         for a, i in zip(adults, incomes)],
        data)
    shares = []
    for need in needs:
        shares.append(min(pool, need))
        pool -= shares[-1]
    shares[0] += pool
    return shares


@dataclass(frozen=True)
class TaxReturn:
    """The year's return of each adult of one household. ``adults`` and the incomes are by
    role, and the first of two adults is the first one named in ``adults``.

    ``year`` is the year of the tax tables. ``oas_threshold`` replaces that year's published
    OAS threshold when the caller has its own. DP#3: pure.
    """
    year: int
    province: str
    adults: Mapping[str, Adult]
    provider: TaxDataProvider = field(default_factory=default_tax_provider, repr=False)
    oas_threshold: Optional[float] = None
    # False when a spouse's income of the year isn't in ``adults``. Quebec's age and retirement
    # credit shrinks with the income of both, so it can't be worked out, and isn't given.
    whole_household: bool = True
    # The year's records, looked up once: a sale's search asks for the tax many times.
    _federal: TaxYearData = field(init=False, repr=False, compare=False)
    _regional: TaxYearData = field(init=False, repr=False, compare=False)
    # What this return has already worked out. A search asks again for the same incomes, or
    # changes those of one adult only. The keys are whole ``Income`` tuples, so they hold
    # every field, one added later included. Nothing is ever dropped: build a return for one
    # sale or one search, and don't keep it for a whole projection, or it only grows.
    _answers: Dict[Tuple[Income, ...], Dict[str, ReturnLines]] = field(
        default_factory=dict, init=False, repr=False, compare=False)
    _own_parts: Dict[Tuple[str, Income], _OwnPart] = field(
        default_factory=dict, init=False, repr=False, compare=False)

    def __post_init__(self):
        # A copy, read-only: the answers remembered below are those of these adults.
        object.__setattr__(self, 'adults', MappingProxyType(dict(self.adults)))
        if not 1 <= len(self.adults) <= 2:
            raise ValueError(f"a household has one or two adults, got {len(self.adults)}")
        if len(self.adults) == 2 and any(a.lives_alone for a in self.adults.values()):
            raise ValueError("lives_alone can't be true for one of two adults of a household")
        name = {'quebec': 'quebec', 'qc': 'quebec', 'ontario': 'ontario', 'on': 'ontario'}
        if self.province.lower() not in name:
            raise ValueError(f"no age and pension amounts for {self.province!r}: "
                             "only Quebec and Ontario are known")
        object.__setattr__(self, 'province', name[self.province.lower()])
        if self.oas_threshold is None:
            object.__setattr__(self, 'oas_threshold', get_oas_clawback_threshold(self.year))
        object.__setattr__(self, '_federal', _year_record(self.provider, self.year, 'federal'))
        object.__setattr__(self, '_regional',
                           _year_record(self.provider, self.year, self.province))

    @property
    def most_cash_per_dollar(self) -> float:
        return MAX_CASH_PER_DOLLAR if self.province == 'quebec' else 1.0

    def __call__(self, incomes: Dict[str, Income]) -> Dict[str, Tax]:
        """What each adult owes, in the form that prices a sale."""
        return {role: Tax(r.total_tax, r.oas_repaid) for role, r in self.lines(incomes).items()}

    def lines(self, incomes: Dict[str, Income]) -> Dict[str, ReturnLines]:
        """Every line of each adult's return."""
        if incomes.keys() != self.adults.keys():
            raise ValueError(f"incomes of {sorted(incomes)} for a return of "
                             f"{sorted(self.adults)}")
        key = tuple([incomes[role] for role in self.adults])
        if key not in self._answers:
            self._answers[key] = self._work_out(key)
        return dict(self._answers[key])

    def _own_part(self, role: str, income: Income) -> _OwnPart:
        if (role, income) not in self._own_parts:
            self._own_parts[role, income] = self._work_out_own_part(role, income)
        return self._own_parts[role, income]

    def _work_out_own_part(self, role: str, income: Income) -> _OwnPart:
        adult, federal, regional = self.adults[role], self._federal, self._regional
        _refuse_negative(role, adult, income)
        totals = _federal_totals(income, self.oas_threshold)
        lowest = federal.federal_brackets[0].rate
        federal_credits = (_credits(adult, income, totals, federal, lowest)
                           + lowest * min(income.pay, federal.canada_employment_amount))
        if self.province == 'quebec':
            provincial, provincial_credits = _quebec_totals(adult, income, totals.oas_repaid), None
        else:
            provincial = totals
            provincial_credits = _credits(adult, income, totals, regional,
                                          regional.provincial_brackets[0].rate)
        return _OwnPart(totals, provincial,
                        _tax_on_brackets(totals.taxable, federal.federal_brackets),
                        federal_credits,
                        _tax_on_brackets(provincial.taxable, regional.provincial_brackets),
                        provincial_credits)

    def _work_out(self, incomes: Tuple[Income, ...]) -> Dict[str, ReturnLines]:
        regional = self._regional
        quebec = self.province == 'quebec'
        parts = [self._own_part(role, income) for role, income in zip(self.adults, incomes)]
        if quebec:
            basic = regional.basic_personal_amount * regional.qc_non_refundable_credit_rate
            needs = [max(0.0, part.provincial_gross - basic) for part in parts]
            shares = _quebec_shares(
                list(self.adults.values()), incomes, [part.provincial for part in parts],
                needs, regional) if self.whole_household else [0.0] * len(parts)
            credits = [basic + share for share in shares]
        else:
            credits = [part.provincial_credits for part in parts]

        returns = {}
        for role, part, prov_credits in zip(self.adults, parts, credits):
            fed, prov = part.federal, part.provincial
            basic_tax = max(0.0, part.federal_gross - part.federal_credits)
            abatement = regional.provincial_abatement * basic_tax
            prov_tax = max(0.0, part.provincial_gross - prov_credits)
            if not quebec:
                prov_tax += ontario_surtax(prov_tax, self.year, self.provider)
            returns[role] = ReturnLines(
                net_income=fed.net, oas_repaid=fed.oas_repaid, taxable_income=fed.taxable,
                quebec_net_income=prov.net if quebec else None,
                quebec_taxable_income=prov.taxable if quebec else None,
                federal_tax_before_credits=part.federal_gross,
                federal_credits=part.federal_credits,
                abatement=abatement, federal_tax=basic_tax - abatement,
                provincial_tax_before_credits=part.provincial_gross,
                provincial_credits=prov_credits, provincial_tax=prov_tax,
                unused_federal_credits=max(0.0, part.federal_credits - part.federal_gross),
                unused_provincial_credits=max(0.0, prov_credits - part.provincial_gross))
        return returns


def taxes_of_a_year_of_work(schedule, calendar_year: int, people: Dict[str, tuple],
                            whole_household: bool = True) -> Dict[str, float]:
    """The tax each worker of one household owes on the year's income, before what their own
    rules take off: the minimum tax, tuition, medical expenses and gifts.

    ``people`` gives, by role, the member's own record, their ``Income``, and the interest
    that Quebec lets them deduct. ``schedule`` is the household's ``TaxSchedule``. A member
    without a birth year gets no age amount, and ``is_retired`` never retires them either.
    """
    adults = {}
    for role, (member, _income, interest_allowed) in people.items():
        born = member.get('birth_year')
        adults[role] = Adult(calendar_year - born if born else 0,
                             quebec_interest_allowed=interest_allowed)
    lines = TaxReturn(schedule.tax_year(calendar_year), schedule.province, adults,
                      schedule.provider, whole_household=whole_household).lines(
        {role: income for role, (_member, income, _allowed) in people.items()})
    return {role: line.total_tax for role, line in lines.items()}


def tax_alone(schedule, calendar_year: int, member: dict, income: Income) -> float:
    """``taxes_of_a_year_of_work`` for someone who files without a spouse, such as a child."""
    return taxes_of_a_year_of_work(
        schedule, calendar_year, {'alone': (member, income, 0.0)})['alone']
