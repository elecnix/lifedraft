"""The tax tables of one run (issue #303).

A bracket table depends on the household's province, its start year, whether it
keeps that year's brackets, and the rate that indexes them. ``SimulationConfig``
builds the schedule from those four facts, and every lookup goes through it.
"""

from dataclasses import dataclass
from typing import Dict, List, Tuple

from tax_data import TaxDataProvider, _current_registry_generation

# One provider for each indexation rate. A provider's rate never changes.
_providers: Dict[Tuple[int, float], TaxDataProvider] = {}


def _provider_at(indexation_rate: float) -> TaxDataProvider:
    key = (_current_registry_generation(), indexation_rate)
    if key not in _providers:
        provider = TaxDataProvider()
        provider.indexation_rate = indexation_rate
        if not provider._registration_complete:
            # Built while the countries package was still loading: some tables
            # are missing, so the next lookup builds another one.
            return provider
        _providers[key] = provider
    return _providers[key]


@dataclass(frozen=True)
class TaxSchedule:
    """The brackets that a run uses in each calendar year."""

    province: str
    start_year: int
    frozen: bool
    indexation_rate: float

    @property
    def provider(self) -> TaxDataProvider:
        return _provider_at(self.indexation_rate)

    def tax_year(self, calendar_year: int) -> int:
        """The year whose tables apply: the start year when frozen."""
        return self.start_year if self.frozen else calendar_year

    def brackets(self, calendar_year: int) -> List[dict]:
        """Federal and provincial brackets, combined."""
        return self.provider.get_combined_brackets(
            self._published(calendar_year), self.province)

    def split(self, calendar_year: int) -> Tuple[List[dict], List[dict]]:
        """The federal and provincial brackets, separately."""
        return self.provider.get_split_brackets(
            self._published(calendar_year), self.province)

    def _published(self, calendar_year: int) -> int:
        """The year to look up. The provider answers a year before its first
        table with that table (#346), so refuse one here."""
        year = self.tax_year(calendar_year)
        found = self.provider.get_year_data(year, province=self.province).year
        if found != year:
            raise ValueError(f"No tax data for {self.province} in {year}: "
                             f"the first year available is {found}.")
        return year
