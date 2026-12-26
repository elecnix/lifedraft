"""The income tax of the adults of one household: one return each, for the whole year (#329).

An adult owes tax on all their income together: pay, QPP or CPP, OAS, employer pension,
withdrawals and the rest. The basic, age and pension amounts apply once to that total.
The cost of a withdrawal is the couple's tax with it, less the couple's tax without it.

``TaxReturn`` is a ``CoupleTax`` (``withdrawal_tax.py``), so a sale can be priced with it.
A year of work is taxed with it (#325). ``tax_of_the_year``, which prices the sales, still
answers with ``BracketTax``.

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
    _taxes: Dict[Tuple[Income, ...], Dict[str, Tax]] = field(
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
        """What each adult owes, in the form that prices a sale: the total of ``lines``, by the
        same calculation, without writing the lines down."""
        key = self._key(incomes)
        if key not in self._taxes:
            taxes = {}
            for role, part, prov_credits in self._parts_and_credits(key):
                federal_tax, _, prov_tax = self._taxes_of(part, prov_credits)
                taxes[role] = Tax(federal_tax + prov_tax, part.federal.oas_repaid)
            self._taxes[key] = taxes
        return dict(self._taxes[key])

    def lines(self, incomes: Dict[str, Income]) -> Dict[str, ReturnLines]:
        """Every line of each adult's return."""
        key = self._key(incomes)
        if key not in self._answers:
            self._answers[key] = {role: self._lines_of(part, prov_credits)
                                  for role, part, prov_credits in self._parts_and_credits(key)}
        return dict(self._answers[key])

    def _key(self, incomes: Dict[str, Income]) -> Tuple[Income, ...]:
        if incomes.keys() != self.adults.keys():
            raise ValueError(f"incomes of {sorted(incomes)} for a return of "
                             f"{sorted(self.adults)}")
        return tuple([incomes[role] for role in self.adults])

    def _own_part(self, role: str, income: Income) -> _OwnPart:
        if (role, income) not in self._own_parts:
            _refuse_negative(role, self.adults[role], income)
            self._own_parts[role, income] = self._work_out_own_part(role, income)
        return self._own_parts[role, income]

    def _work_out_own_part(self, role: str, income: Income) -> _OwnPart:
        """The caller has refused negative amounts."""
        adult, federal, regional = self.adults[role], self._federal, self._regional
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

    def _parts_and_credits(self, incomes: Tuple[Income, ...]):
        """For each adult: the role, what they owe on their own, and their provincial credits."""
        regional = self._regional
        quebec = self.province == 'quebec'
        parts = [self._own_part(role, income) for role, income in zip(self.adults, incomes)]
        if quebec:
            basic = self._quebec_basic
            needs = [max(0.0, part.provincial_gross - basic) for part in parts]
            shares = _quebec_shares(
                list(self.adults.values()), incomes, [part.provincial for part in parts],
                needs, regional) if self.whole_household else [0.0] * len(parts)
            credits = [basic + share for share in shares]
        else:
            credits = [part.provincial_credits for part in parts]
        return zip(self.adults, parts, credits)

    def _taxes_of(self, part: _OwnPart, prov_credits: float) -> Tuple[float, float, float]:
        """The federal tax, the abatement it leaves out, and the provincial tax."""
        basic_tax = max(0.0, part.federal_gross - part.federal_credits)
        abatement = self._regional.provincial_abatement * basic_tax
        prov_tax = max(0.0, part.provincial_gross - prov_credits)
        if self.province != 'quebec':
            prov_tax += ontario_surtax(prov_tax, self.year, self.provider)
        return basic_tax - abatement, abatement, prov_tax

    def _lines_of(self, part: _OwnPart, prov_credits: float) -> ReturnLines:
        quebec = self.province == 'quebec'
        fed, prov = part.federal, part.provincial
        federal_tax, abatement, prov_tax = self._taxes_of(part, prov_credits)
        return ReturnLines(
            net_income=fed.net, oas_repaid=fed.oas_repaid, taxable_income=fed.taxable,
            quebec_net_income=prov.net if quebec else None,
            quebec_taxable_income=prov.taxable if quebec else None,
            federal_tax_before_credits=part.federal_gross,
            federal_credits=part.federal_credits,
            abatement=abatement, federal_tax=federal_tax,
            provincial_tax_before_credits=part.provincial_gross,
            provincial_credits=prov_credits, provincial_tax=prov_tax,
            unused_federal_credits=max(0.0, part.federal_credits - part.federal_gross),
            unused_provincial_credits=max(0.0, prov_credits - part.provincial_gross))

    def share_a_credit(self, incomes: Mapping[str, Income]) -> bool:
        """Whether an adult's tax can depend on the income of the other one. Only Quebec's age
        and retirement credit does that, and this household may have no right to it."""
        if self.province != 'quebec' or not self.whole_household:
            return False
        return family_age_credit(
            0.0, [(adult.age, adult.lives_alone is True,
                   incomes[role].employer_pension + incomes[role].rrif_or_lif)
                  for role, adult in self.adults.items()], self._regional) > 0

    def tax_of_one(self, role: str, income: Income) -> float:
        """One adult's tax, when ``share_a_credit`` is false. It isn't remembered, and negative
        amounts aren't refused here: ``FiledYear.scale`` asks for hundreds of deductions of one
        income, and checks it once."""
        part = self._work_out_own_part(role, income)
        credits = part.provincial_credits
        federal_tax, _, prov_tax = self._taxes_of(
            part, self._quebec_basic if credits is None else credits)
        return federal_tax + prov_tax

    @property
    def _quebec_basic(self) -> float:
        return (self._regional.basic_personal_amount
                * self._regional.qc_non_refundable_credit_rate)


# To find the rate on each side of an income, the tax is asked this many dollars away.
_STEP = 0.05
# Two rates closer than this are the same rate.
_SAME_RATE = 1e-7
# A search that divides an income in two 60 times is lost: 20 times bring any income under
# ``_STEP``.
_MOST_DIVISIONS = 60


def _bands(tax, low: float, high: float) -> List[Tuple[float, float, float]]:
    """The bands of income between ``low`` and ``high`` on which ``tax`` rises at one rate: where
    each one starts, where it ends, and its rate.

    Every line of a return is a straight line between two incomes, so the tax is one too. The
    rate just above ``low`` and the rate just below ``high`` give two lines. If they are the
    same line, it's one band. If not, a band can end where they cross. It does when the tax
    there rises at the first rate on one side and at the second on the other. If it doesn't,
    there are more bands, and each side is searched the same way. No threshold of the law is
    written here.
    """
    asked = {}

    def at(income):
        if income not in asked:
            asked[income] = tax(income)
        return asked[income]

    def above(income):
        end = min(high, income + _STEP)
        return (at(end) - at(income)) / (end - income)

    def below(income):
        start = max(low, income - _STEP)
        return (at(income) - at(start)) / (income - start)

    def search(a, b, rate_a, rate_b, divisions=0):
        if divisions > _MOST_DIVISIONS:
            raise ValueError(f"no end of a tax band found between {a!r} and {b!r}")
        width, gap = b - a, abs(rate_a - rate_b)
        if width <= 4 * _STEP or (
                gap <= _SAME_RATE and abs(at(a) + rate_a * width - at(b)) <= 1e-4):
            return [a]
        c = a + width / 2
        if gap > _SAME_RATE:
            crossing = a + (at(b) - at(a) - rate_b * width) / (rate_a - rate_b)
            if a + _STEP / 2 < crossing < b - _STEP / 2:
                c = crossing
                if (abs(at(a) + rate_a * (c - a) - at(c)) <= 1e-4
                        and abs(below(c) - rate_a) < gap / 4 and abs(above(c) - rate_b) < gap / 4):
                    return [a, c]
        return (search(a, c, rate_a, below(c), divisions + 1)
                + search(c, b, above(c), rate_b, divisions + 1))

    if high <= low:
        return []
    starts = [low] if high - low <= 4 * _STEP else search(low, high, above(low), below(high))
    bands = []
    for a, b in zip(starts, starts[1:] + [high]):
        rate = (at(b) - at(a)) / (b - a)
        # A search that divided a band in two gives its two halves the same rate.
        if bands and abs(bands[-1][2] - rate) <= 1e-6:
            a = bands.pop()[0]
            rate = (at(b) - at(a)) / (b - a)
        bands.append((a, b, rate))
    return bands


@dataclass(frozen=True)
class FiledYear:
    """The return of the year's workers of one household, before any RRSP deduction."""
    tax_return: TaxReturn
    incomes: Mapping[str, Income]

    def taxes(self) -> Dict[str, float]:
        """What each of them owes."""
        return {role: line.total_tax for role, line in
                self.tax_return.lines(dict(self.incomes)).items()}

    def lowered_by(self, deducted: Mapping[str, float]) -> Dict[str, float]:
        """How much less each of them owes once these deductions are made. One adult's
        deduction can lower the other one's tax, through the credit that they share."""
        before = self.tax_return(dict(self.incomes))
        after = self.tax_return({role: self._with_deduction(role, deducted.get(role, 0.0))
                                 for role in self.incomes})
        return {role: before[role].income_tax - after[role].income_tax for role in before}

    def with_lif(self, minimums: Mapping[str, float]) -> 'FiledYear':
        """The same year with the LIF minimum that a rule adds to a worker's income."""
        if not any(minimums.get(role) for role in self.incomes):
            return self
        return FiledYear(self.tax_return, {
            role: income._replace(rrif_or_lif=income.rrif_or_lif + minimums.get(role, 0.0))
            for role, income in self.incomes.items()})

    def _with_deduction(self, role: str, deducted: float) -> Income:
        income = self.incomes[role]
        return income._replace(other_deductions=income.other_deductions + deducted)

    def scale(self, role: str, income: float, deducted: Mapping[str, float],
              most: float) -> List[Dict]:
        """What each dollar that ``role`` deducts saves the household, as tax brackets.

        ``income`` is what they are taxed on before any deduction, ``deducted`` what each
        adult has already deducted this year, and ``most`` the largest deduction to price. The
        brackets cover the income between the two, plus a dollar. A band where a deduction
        saves nothing has a rate of 0. No rule of either return makes a deduction raise the
        tax, or makes the tax jump at an income, so a rate below 0 or above 1 is refused.
        """
        already = deducted.get(role, 0.0)
        top = max(0.0, income - already)
        low = max(0.0, top - most - 1.0)

        if self.tax_return.share_a_credit(self.incomes):
            fixed = {other: self._with_deduction(other, deducted.get(other, 0.0))
                     for other in self.incomes}

            def tax(left):
                taxes = self.tax_return(
                    {**fixed, role: self._with_deduction(role, already + top - left)})
                return sum(tax.income_tax for tax in taxes.values())
        else:
            # The other adult's tax doesn't move, so only this one is asked for. No deduction
            # below is smaller than the one already made.
            _refuse_negative(role, self.tax_return.adults[role],
                             self._with_deduction(role, already))

            def tax(left):
                return self.tax_return.tax_of_one(
                    role, self._with_deduction(role, already + top - left))

        brackets = []
        for a, b, rate in _bands(tax, low, top):
            if not -_SAME_RATE <= rate <= 1.0:
                raise ValueError(f"an RRSP deduction of {role} between {a:,.2f} and {b:,.2f} "
                                 f"of income saves {rate:.4%} of it, which no tax rule does")
            brackets.append({'min': a, 'max': b, 'rate': rate if rate > _SAME_RATE else 0.0})
        # A deduction starts at the income, so no dollar is ever priced above it. The band
        # is there because the ledger looks for the lowest band that is taxed.
        return brackets + [{'min': top, 'max': None, 'rate': 1.0}]


def file_a_year_of_work(schedule, calendar_year: int, people: Dict[str, tuple],
                        whole_household: bool = True) -> FiledYear:
    """The return of the workers of one household for the year's income, before what their own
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
    return FiledYear(
        TaxReturn(schedule.tax_year(calendar_year), schedule.province, adults,
                  schedule.provider, whole_household=whole_household),
        {role: income for role, (_member, income, _allowed) in people.items()})


def tax_alone(schedule, calendar_year: int, member: dict, income: Income) -> float:
    """The year's tax of someone who files without a spouse, such as a child."""
    return file_a_year_of_work(
        schedule, calendar_year, {'alone': (member, income, 0.0)}).taxes()['alone']
