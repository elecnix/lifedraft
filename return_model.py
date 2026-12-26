#!/usr/bin/env python3
"""
Return Model — Pluggable investment return models (DP#21).

Per DP#8: ReturnModel is a single dataclass with a type field.
ReturnEngine is a stateless dispatch engine that computes returns
from the data. This makes return models serializable, comparable,
and composable without subclass coupling.

Models:
    fixed: Constant rate every year
    variable: Explicit sequence of per-year rates
    stochastic: Random returns from a distribution with reproducible seeds (DP#23)
    mean_reverting: Ornstein-Uhlenbeck mean-reverting process
    stressed: Market crash followed by recovery

Usage:
    from return_model import ReturnModel, ReturnEngine

    # Simple: 7% fixed
    model = ReturnModel(type="fixed", rate=0.07)
    ret = ReturnEngine.return_for_year(model, year=0)

    # Monte Carlo: lognormal with seed
    model = ReturnModel(type="stochastic", mean=0.07, sigma=0.15, seed=42,
                        n_years=50)
    ret = ReturnEngine.return_for_year(model, year=0)

Convenience factories:
    FixedReturn(rate) → ReturnModel(type="fixed", rate=rate)
    StochasticReturn(mean, sigma, seed, n_years) → ReturnModel(type="stochastic", ...)
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Union
import math


@dataclass
class ReturnModel:
    """Investment return model data (DP#8: data, not inheritance).

    All return model types are represented by a single dataclass.
    The `type` field determines which dispatch path the engine uses.
    Unused fields for a given type are ignored.

    Fields are grouped by model type. Each type requires its own values and
    ignores the others.
    """
    type: str = "fixed"  # "fixed", "variable", "stochastic", "mean_reverting", "stressed"
    name: str = ""

    # None means "not given". Each type requires its values (_REQUIRED_KEYS):
    # a missing one is refused, never filled in (issue #604). 0 is a value.

    # fixed / stressed baseline
    rate: Optional[float] = None

    # variable
    rates: Optional[List[float]] = None
    fallback: Optional[float] = None

    # stochastic
    mean: Optional[float] = None
    sigma: Optional[float] = None
    seed: Optional[int] = None
    n_years: Optional[int] = None

    # mean_reverting
    long_term_mean: Optional[float] = None
    reversion_speed: Optional[float] = None
    volatility: Optional[float] = None
    initial: Optional[float] = None

    # stressed. crash_pct is the SIZE of the fall, from 0 to 1: 0.40 means a
    # year at -40% (issue #604).
    crash_year: Optional[int] = None
    crash_pct: Optional[float] = None
    recovery_years: Optional[int] = None

    # internal: pre-generated rates for stochastic/mean_reverting
    _generated_rates: Optional[List[float]] = field(default=None, repr=False)

    def __post_init__(self):
        if not self.name:
            self.name = self.type

        missing = [
            key for key in _REQUIRED_KEYS.get(self.type, ())
            if getattr(self, "rate" if key == "baseline_rate" else key) is None
        ]
        if missing:
            raise ValueError(
                f"return_model of type {self.type!r} does not declare "
                f"{', '.join(missing)}")
        # The schema leaves a mean-reverting horizon optional.
        if self.type == "mean_reverting" and self.n_years is None:
            self.n_years = 50

        if self.type == "stressed" and not 0 <= self.crash_pct < 1:
            raise ValueError(
                "crash_pct is the size of the market fall, from 0 to 1 with 1 "
                f"excluded (0.40 means a year at -40%); got {self.crash_pct!r}")

        if self.type == "stochastic":
            self._generated_rates = _generate_stochastic_rates(
                mean=self.mean, sigma=self.sigma, seed=self.seed, n_years=self.n_years
            )
        elif self.type == "mean_reverting":
            self._generated_rates = _generate_mean_reverting_rates(
                long_term_mean=self.long_term_mean,
                reversion_speed=self.reversion_speed,
                volatility=self.volatility,
                initial=self.initial,
                seed=self.seed,
                n_years=self.n_years,
            )

    def return_for_year(self, year: int) -> float:
        """Convenience: delegates to ReturnEngine."""
        return ReturnEngine.return_for_year(self, year)

    def to_dict(self) -> dict:
        """Serialize to dict. DP#24: round-trip."""
        d = {"type": self.type}
        if self.type == "fixed":
            d["rate"] = self.rate
        elif self.type == "variable":
            d["rates"] = self.rates
            d["fallback"] = self.fallback
        elif self.type == "stochastic":
            d["mean"] = self.mean
            d["sigma"] = self.sigma
            d["seed"] = self.seed
            d["n_years"] = self.n_years
        elif self.type == "mean_reverting":
            d.update({
                "long_term_mean": self.long_term_mean,
                "reversion_speed": self.reversion_speed,
                "volatility": self.volatility,
                "initial": self.initial,
                "seed": self.seed,
                "n_years": self.n_years,
            })
        elif self.type == "stressed":
            d.update({
                "baseline_rate": self.rate,
                "crash_year": self.crash_year,
                "crash_pct": self.crash_pct,
                "recovery_years": self.recovery_years,
            })
        return d

    @classmethod
    def from_dict(cls, data: dict) -> 'ReturnModel':
        """Read the document's ``return_model`` block (DP#24: round-trip).

        The one parser, for the engine and the sweeps alike (issue #604). The
        constructor refuses a missing required value by name. ``type`` alone
        reads as "fixed" when absent, for the internal writers that set only a
        rate.
        """
        rtype = data.get("type", "fixed")
        if rtype not in _REQUIRED_KEYS:
            raise ValueError(f"Unknown return model type: {rtype}")
        values = {key: data.get(key) for key in _REQUIRED_KEYS[rtype]}
        if rtype == "stressed":
            values["rate"] = values.pop("baseline_rate")
        if rtype == "mean_reverting":
            values["n_years"] = data.get("n_years")
        return cls(type=rtype, **values)


# What schema/defs/assumptions.json requires of each return model type.
_REQUIRED_KEYS = {
    "fixed": ("rate",),
    "variable": ("rates", "fallback"),
    "stochastic": ("mean", "sigma", "seed", "n_years"),
    "mean_reverting": ("long_term_mean", "reversion_speed", "volatility",
                       "initial", "seed"),
    "stressed": ("baseline_rate", "crash_year", "crash_pct", "recovery_years"),
}


def _generate_stochastic_rates(mean: float, sigma: float, seed: int,
                                n_years: int) -> List[float]:
    """Pre-generate stochastic return sequence for reproducibility (DP#23)."""
    import numpy as np
    rng = np.random.default_rng(seed)
    raw = rng.normal(loc=mean, scale=sigma, size=n_years)
    clipped = np.clip(raw, -0.30, 0.50)
    return [float(r) for r in clipped]


def _generate_mean_reverting_rates(long_term_mean: float, reversion_speed: float,
                                    volatility: float, initial: float,
                                    seed: int, n_years: int) -> List[float]:
    """Pre-generate mean-reverting return sequence for reproducibility (DP#23)."""
    import numpy as np
    rng = np.random.default_rng(seed)
    rates = [initial]
    for t in range(1, n_years):
        deviation = rates[-1] - long_term_mean
        shock = rng.normal(0, volatility)
        new_rate = rates[-1] - reversion_speed * deviation + shock
        rates.append(max(-0.15, min(0.40, new_rate)))
    return rates


class ReturnEngine:
    """Stateless dispatch engine for return models (DP#8).

    Pure functions that take (model, year) and return the rate.
    No state, no side effects. Same inputs → same outputs.
    """

    @staticmethod
    def return_for_year(model: ReturnModel, year: int) -> float:
        """Return the investment return rate for a given year index."""
        if model.type == "fixed":
            return model.rate
        elif model.type == "variable":
            if year < len(model.rates):
                return model.rates[year]
            return model.fallback
        elif model.type == "stochastic":
            if model._generated_rates is not None and year < len(model._generated_rates):
                return model._generated_rates[year]
            return model.mean
        elif model.type == "mean_reverting":
            if model._generated_rates is not None and year < len(model._generated_rates):
                return model._generated_rates[year]
            return model.long_term_mean
        elif model.type == "stressed":
            return _stressed_return(
                year, model.rate, model.crash_year,
                model.crash_pct, model.recovery_years
            )
        else:
            raise ValueError(f"Unknown return model type: {model.type}")


def _stressed_return(year: int, baseline_rate: float, crash_year: int,
                      crash_pct: float, recovery_years: int) -> float:
    """Compute stressed return for a single year."""
    if year == crash_year:
        return -crash_pct
    elif year > crash_year and year <= crash_year + recovery_years:
        recovery_progress = (year - crash_year) / recovery_years
        recovery_rate = baseline_rate + (1 - recovery_progress) * 0.05
        return min(recovery_rate, baseline_rate * 1.2)
    else:
        return baseline_rate


# ─── Return model factory functions ───
# None of them fills a value in: the constructor refuses what is missing.

def FixedReturn(rate: float = None) -> ReturnModel:
    """Create a fixed return model."""
    return ReturnModel(type="fixed", rate=rate, name="fixed")


def VariableReturn(rates: List[float] = None,
                   fallback: float = None) -> ReturnModel:
    """Create a variable return model."""
    return ReturnModel(type="variable", rates=rates, fallback=fallback,
                       name="variable")


def StochasticReturn(mean: float = None, sigma: float = None,
                     seed: int = None, n_years: int = None) -> ReturnModel:
    """Create a stochastic return model."""
    return ReturnModel(type="stochastic", mean=mean, sigma=sigma,
                        seed=seed, n_years=n_years, name="stochastic")


def MeanRevertingReturn(long_term_mean: float = None,
                        reversion_speed: float = None,
                        volatility: float = None, initial: float = None,
                        seed: int = None, n_years: int = None) -> ReturnModel:
    """Create a mean-reverting return model (50 years unless said)."""
    return ReturnModel(type="mean_reverting", long_term_mean=long_term_mean,
                        reversion_speed=reversion_speed, volatility=volatility,
                        initial=initial, seed=seed, n_years=n_years,
                        name="mean_reverting")


def StressedReturn(baseline_rate: float = None, crash_year: int = None,
                   crash_pct: float = None,
                   recovery_years: int = None) -> ReturnModel:
    """Create a stressed return model."""
    return ReturnModel(type="stressed", rate=baseline_rate,
                        crash_year=crash_year, crash_pct=crash_pct,
                        recovery_years=recovery_years, name="stressed")


# ─── DEAD CODE REMOVED (epic #603 Track C Phase 2, DP#9) ───
#
# RateScenarioPath / RateScenarioConfig used to live here, parsing the
# rate_scenarios.scenarios[] input block. Neither class had a production
# caller -- RateScenarioConfig.from_dict was exercised only by tests, and
# SimulationConfig.rate_scenario_data (the field it fed) was read nowhere
# outside the loader and tests (#593, DEAD_ALLOWLIST). Deleted rather than
# kept as an unwired feature (DP#9: a feature that has never run is not a
# feature, it's a liability).
