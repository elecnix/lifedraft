"""The income tax of retired adults: one return each, for the whole year (issue #329).

A retired adult owes tax on all their income together: QPP or CPP, OAS, employer pension,
withdrawals and the rest. The basic, age and pension amounts apply once to that total.
The cost of a withdrawal is the couple's tax with it, less the couple's tax without it.

Left out, and not guessed:
- the Guaranteed Income Supplement (#327) and Quebec's senior assistance (#336)
- pension splitting between spouses (#343): the caller fixes the share and its direction
  before it searches for a withdrawal, so the split never flips during the search
- the federal and Ontario credits that a spouse could transfer (#789)
- Quebec's shared age and retirement credit, when a spouse who isn't retired could use
  what the retired adult leaves (#797)
- a rental loss larger than the adult's other income: income stops at zero, and the rest of
  the loss isn't carried forward (#798)
- the health contributions: Quebec's fund (#330) and drug plan (#332), Ontario's premium (#795)
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import List, Optional, Sequence

from countries.canada.provinces.ontario.ontario_credits import ontario_surtax
from countries.canada.provinces.quebec.quebec_credits import (
    QC_RETIREMENT_INCOME_FACTOR, quebec_family_age_credit,
)
from countries.canada.retirement import OAS_CLAWBACK_RATE, get_oas_clawback_threshold
from countries.canada.tax_calc import (
    _provincial_tax, basic_personal_amount_credit, federal_tax_before_abatement,
    quebec_abatement_on_credits,
)
from tax_data import TaxDataProvider, TaxYearData

AGE_AMOUNT_FROM = 65

# The most cash that one more dollar of income can bring: the dollar, plus the tax it
# removes. A dollar of RRIF or employer pension adds 1.25 to Quebec's retirement amount,
# worth 14 cents each, so the tax can fall by 17.5 cents. It happens while an adult's own
# income is under Quebec's basic amount and their spouse uses the credit. The federal and
# Ontario credits can't do this, because the program doesn't transfer them (#789).
MAX_CASH_PER_DOLLAR = 1.0 + QC_RETIREMENT_INCOME_FACTOR * 0.14


@dataclass(frozen=True)
class RetiredAdult:
    """One adult's year. Amounts are yearly, before tax."""
    age: int                              # on December 31
    public_pension: float = 0.0           # QPP or CPP
    oas: float = 0.0                      # before any repayment
    employer_pension: float = 0.0
    rrsp_withdrawal: float = 0.0
    rrif_or_lif: float = 0.0
    # The taxable part, after the capital losses of past years. They only reduce gains, and
    # they do so on both returns, so the caller takes them off here.
    taxable_gains: float = 0.0
    other_income: float = 0.0             # rent, loan interest received, emergency FHSA
    # Interest on money borrowed to invest. Quebec limits it to investment income and carries
    # the rest forward, so the caller gives both amounts, already worked out: the
    # ``sm_interest`` rule's ``sm_interest_deduction`` and ``qc_deductible``. The limit is
    # not applied again here.
    investment_interest: float = 0.0
    quebec_investment_interest: Optional[float] = None
    other_deductions: float = 0.0         # outside that limit, such as a rental loss
    # Investment interest and fees of past years that were more than the income (#570). In
    # Quebec the same dollars are in the limit's own carry-forward, already counted in
    # ``quebec_investment_interest``, so they lower the federal taxable income only.
    federal_losses: float = 0.0
    lives_alone: Optional[bool] = None    # None: not declared, so the amount isn't given
    retired: bool = True                  # False: only their net income counts, for Quebec

    def __post_init__(self):
        for f in fields(self):
            value = getattr(self, f.name)
            if f.name in ('lives_alone', 'retired') or value is None:
                continue
            if not value >= 0:
                raise ValueError(f"{f.name} must be zero or more, got {value!r}")


@dataclass(frozen=True)
class RetirementReturn:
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


@dataclass(frozen=True)
class _Income:
    net: float
    oas_repaid: float
    taxable: float

    @property
    def net_after_repayment(self) -> float:
        return self.net - self.oas_repaid


def _gross(a: RetiredAdult) -> float:
    return (a.public_pension + a.oas + a.employer_pension + a.rrsp_withdrawal
            + a.rrif_or_lif + a.taxable_gains + a.other_income)


def _federal_income(a: RetiredAdult, oas_threshold: float) -> _Income:
    net = max(0.0, _gross(a) - a.investment_interest - a.other_deductions)
    repaid = min(a.oas, OAS_CLAWBACK_RATE * max(0.0, net - oas_threshold))
    return _Income(net, repaid, max(0.0, net - repaid - a.federal_losses))


def _quebec_income(a: RetiredAdult, oas_repaid: float) -> _Income:
    """Quebec's return deducts the same OAS repayment (line 250) and its own interest."""
    interest = a.quebec_investment_interest
    if interest is None:
        if a.investment_interest > 0:
            raise ValueError("quebec_investment_interest is required with "
                             "investment_interest: Quebec limits that deduction")
        interest = 0.0
    net = max(0.0, _gross(a) - interest - a.other_deductions)
    return _Income(net, oas_repaid, max(0.0, net - oas_repaid))


_FEDERAL_FORM = ('basic_personal_amount', 'age_amount', 'age_amount_threshold',
                 'age_amount_reduction_rate', 'pension_income_amount')
_REQUIRED = {
    'federal': _FEDERAL_FORM + ('bpa_phaseout_threshold', 'bpa_phaseout_end', 'bpa_minimum'),
    'ontario': _FEDERAL_FORM + ('on_surtax_threshold_1', 'on_surtax_rate_1',
                                'on_surtax_threshold_2', 'on_surtax_rate_2'),
    'quebec': ('basic_personal_amount', 'qc_age_amount', 'qc_living_alone_amount',
               'qc_retirement_income_amount', 'qc_age_credit_reduction_threshold',
               'qc_age_credit_reduction_rate', 'qc_non_refundable_credit_rate'),
}


def _year_record(provider: TaxDataProvider, year: int, government: str) -> TaxYearData:
    """The year's figures. None of these amounts is ever zero in law, so a zero means that
    the record lacks it, and the credit would vanish without a word."""
    data = provider.get_year_data(year, 'canada', government)
    missing = [name for name in _REQUIRED[government] if not getattr(data, name) > 0]
    if missing:
        raise ValueError(f"the {government} tax record for {year} lacks: {', '.join(missing)}")
    return data


def _credits(a: RetiredAdult, income: _Income, data: TaxYearData, rate: float) -> float:
    """Basic, age and pension amounts at the lowest rate: the federal rules, which Ontario
    follows with its own amounts."""
    net = income.net_after_repayment
    # The helper limits the claim to the income. The whole amount is wanted here, so that
    # an unused part shows as unused.
    basic = basic_personal_amount_credit(
        data.basic_personal_amount, 1.0, max(net, data.basic_personal_amount),
        data.bpa_phaseout_threshold, data.bpa_phaseout_end, data.bpa_minimum)
    age = 0.0
    if a.age >= AGE_AMOUNT_FROM:
        over = max(0.0, net - data.age_amount_threshold)
        age = max(0.0, data.age_amount - data.age_amount_reduction_rate * over)
    # RRIF and LIF income qualifies only from 65 (line 31400).
    eligible = a.employer_pension + (a.rrif_or_lif if a.age >= AGE_AMOUNT_FROM else 0.0)
    return rate * (basic + age + min(data.pension_income_amount, eligible))


def _quebec_shares(adults: Sequence[RetiredAdult], incomes: Sequence[_Income],
                   needs: Sequence[float], year: int, provider: TaxDataProvider) -> List[float]:
    """Each adult's share of the couple's age and retirement credit (Schedule B, part B).

    The couple splits it as they like, so it goes where tax is left to pay (``needs``): the
    first adult up to their need, then the second. What nobody needs stays with the first.
    A spouse who isn't retired adds their net income to the reduction and no amount.
    """
    pool = quebec_family_age_credit(
        sum(i.net_after_repayment for i in incomes),
        [(a.age, a.lives_alone is True, a.employer_pension + a.rrif_or_lif)
         for a in adults if a.retired],
        year, provider)
    shares = []
    for need in needs:
        shares.append(min(pool, need))
        pool -= shares[-1]
    first = next(i for i, a in enumerate(adults) if a.retired)
    shares[first] += pool
    return shares


def retired_returns(adults: Sequence[RetiredAdult], year: int, province: str,
                    provider: Optional[TaxDataProvider] = None,
                    oas_threshold: Optional[float] = None,
                    ) -> List[Optional[RetirementReturn]]:
    """The year's return of each retired adult of one household, in the order given.

    ``None`` stands for an adult who isn't retired: their tax is worked out elsewhere.
    ``oas_threshold`` replaces the year's published OAS threshold when the caller has its
    own. DP#3: pure.
    """
    if not 1 <= len(adults) <= 2:
        raise ValueError(f"a household has one or two adults, got {len(adults)}")
    if not any(a.retired for a in adults):
        return [None] * len(adults)
    if len(adults) == 2 and any(a.lives_alone for a in adults):
        raise ValueError("lives_alone can't be true for one of two adults of a household")
    province = province.lower()
    quebec = province in ('quebec', 'qc')
    ontario = province in ('ontario', 'on')
    if not (quebec or ontario):
        raise ValueError(f"no age and pension amounts for {province!r}: "
                         "only Quebec and Ontario are known")
    if provider is None:
        provider = TaxDataProvider()
    if oas_threshold is None:
        oas_threshold = get_oas_clawback_threshold(year)
    federal = _year_record(provider, year, 'federal')
    regional = _year_record(provider, year, 'quebec' if quebec else 'ontario')

    incomes = [_federal_income(a, oas_threshold) for a in adults]
    provincial = ([_quebec_income(a, i.oas_repaid) for a, i in zip(adults, incomes)]
                  if quebec else incomes)
    gross = [_provincial_tax(i.taxable, year, regional.province, provider)
             for i in provincial]
    if quebec:
        basic = regional.basic_personal_amount * regional.qc_non_refundable_credit_rate
        needs = [max(0.0, g - basic) if a.retired else 0.0 for a, g in zip(adults, gross)]
        credits = [basic + share
                   for share in _quebec_shares(adults, provincial, needs, year, provider)]
    else:
        rate = regional.provincial_brackets[0].rate
        credits = [_credits(a, i, regional, rate) for a, i in zip(adults, incomes)]

    returns: List[Optional[RetirementReturn]] = []
    for a, income, prov_income, prov_gross, prov_credits in zip(
            adults, incomes, provincial, gross, credits):
        if not a.retired:
            returns.append(None)
            continue
        fed_gross = federal_tax_before_abatement(income.taxable, year, province, provider)
        fed_credits = _credits(a, income, federal, federal.federal_brackets[0].rate)
        abatement = quebec_abatement_on_credits(
            fed_gross, fed_credits, year, province, provider)
        prov_tax = max(0.0, prov_gross - prov_credits)
        if ontario:
            prov_tax += ontario_surtax(prov_tax, year, provider)
        returns.append(RetirementReturn(
            net_income=income.net, oas_repaid=income.oas_repaid,
            taxable_income=income.taxable,
            quebec_net_income=prov_income.net if quebec else None,
            quebec_taxable_income=prov_income.taxable if quebec else None,
            federal_tax_before_credits=fed_gross, federal_credits=fed_credits,
            abatement=abatement,
            federal_tax=max(0.0, fed_gross - fed_credits) - abatement,
            provincial_tax_before_credits=prov_gross, provincial_credits=prov_credits,
            provincial_tax=prov_tax,
            unused_federal_credits=max(0.0, fed_credits - fed_gross),
            unused_provincial_credits=max(0.0, prov_credits - prov_gross)))
    return returns
