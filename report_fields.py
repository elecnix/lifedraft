#!/usr/bin/env python3
"""Typed, loud accessors for the reporting layer (issue #483, DP#32).

A report is the only thing a person actually reads. For a financial rehearsal
tool a plausible zero is worse than an exception, because it *looks like an
answer*: an absent ``net_benefit`` printed as ``$0`` reads as "this strategy
produces nothing", and an absent ``total_assets`` printed as ``$0`` reads as
"you are broke". Issue #483 measured 153 such reads in ``output_plugins.py``,
every one spelled ``row.get(key, 0)``.

The rule this module makes enforceable:

    A field the report must DISPLAY is read through an accessor that raises
    when the field is absent. Absence is only ever rendered as a value when a
    site says, in words, why that absence IS a value (``opt_num(... reason=)``)
    -- a declared optional, never an inferred one.

So there are exactly two ways to read a value here, and the second one has to
explain itself at the call site:

* ``num``/``integer``/``text``/``flag``/``mapping``/``rows`` -- the field must
  be present and of the right type; otherwise :class:`MissingReportField`
  (absent/None) or :class:`ReportFieldType` (present, wrong type) is raised.
* ``opt_num``/``opt_text`` -- the field may be absent and a stated fallback is
  correct (a household with no property has no house value; a year that
  contributed nothing to an account has no key for it). ``reason`` is required
  and the guard test ``tests/test_issue_483_no_zero_fallback_guard.py`` scans
  for it, so the escape hatch cannot be taken silently.

DP#3: ``Fields`` is a pure view over the caller's mapping -- it never mutates
the input and holds no state beyond the path it is reading from.
"""
from __future__ import annotations

from typing import Any, Dict, List, Mapping

__all__ = [
    'ReportFieldError', 'MissingReportField', 'ReportFieldType', 'Fields',
]


class ReportFieldError(Exception):
    """A report could not read a field it must display.

    Carries ``report``, ``where`` (the path to the row that should have held
    it) and ``field`` as attributes, so a test can assert on the parts rather
    than on the prose.
    """

    def __init__(self, report: str, where: str, field: str, problem: str):
        self.report = report
        self.where = where
        self.field = field
        self.problem = problem
        super().__init__(
            f"{report}: cannot read field {field!r} at {where} -- {problem}. "
            "A report must fail loudly on absent data rather than print a "
            "plausible $0 (issue #483, DP#32)."
        )


class MissingReportField(ReportFieldError):
    """The field is absent from the input, or present as ``None``."""


class ReportFieldType(ReportFieldError):
    """The field is present but is not the type the report must display."""


class Fields:
    """Typed reads of ONE mapping a report is rendering.

    ``report`` names the artifact the reader was looking at ("HTML report"),
    ``where`` is the path to this row ("results[0].year_by_year[2]"). Both
    travel into every error, so the message says which field, which row, and
    which report -- the three things a person needs to go and fix it.
    """

    __slots__ = ('_source', '_report', '_where')

    def __init__(self, source: Mapping, *, report: str, where: str):
        if not isinstance(source, Mapping):
            raise ReportFieldType(report, where, '<row>',
                                  f'expected a mapping, got {type(source).__name__}')
        self._source = source
        self._report = report
        self._where = where

    @property
    def where(self) -> str:
        """The path this view reads from ('results[0].year_by_year[2]')."""
        return self._where

    # -- presence ------------------------------------------------------------
    def has(self, key: str) -> bool:
        """True when the field is present AND non-None. For the branches that
        legitimately test for a value at all (``if f.has('x'):``), never for
        reading one."""
        return self._source.get(key) is not None

    def raw(self) -> Mapping:
        """The underlying mapping, for HANDOFF to a seam that is not a value
        read -- e.g. ``member_config.find_member_by_role``, the one #699 role
        lookup (DP#25).

        Reading a value the report DISPLAYS through this defeats #483; the
        guard test still flags any numeric ``.get(key, 0)`` in the reporting
        module, so the handoff cannot quietly become a silent zero.
        """
        return self._source

    def _present(self, key: str) -> Any:
        if key not in self._source:
            raise MissingReportField(self._report, self._where, key,
                                     'the field is absent from the input')
        value = self._source[key]
        if value is None:
            raise MissingReportField(
                self._report, self._where, key,
                'the field is present but null -- null is absence, not $0')
        return value

    # -- required, typed -----------------------------------------------------
    def _reject(self, key: str, expected: str, value: Any):
        """The ONE spelling of "present, but not what this report displays"
        (DP#9), so every typed read reports a wrong type identically."""
        raise ReportFieldType(self._report, self._where, key,
                              f'expected {expected}, got {type(value).__name__}')

    def num(self, key: str) -> float:
        """A money/rate figure. Rejects ``bool`` (True is not $1) and strings."""
        value = self._present(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            self._reject(key, 'a number', value)
        return float(value)

    def integer(self, key: str) -> int:
        """A whole number (a year, a count)."""
        value = self._present(key)
        if isinstance(value, bool):
            self._reject(key, 'an integer', value)
        if isinstance(value, int):
            return value
        if isinstance(value, float) and value.is_integer():
            return int(value)
        self._reject(key, 'an integer', value)

    def text(self, key: str) -> str:
        """Text the report DISPLAYS.

        An empty string is a legitimate declared value, not an absence (#606:
        an explicit ``label: ''`` is the household choosing no label, and it
        must not be overridden by a fallback). What raises is an absent key, a
        ``None``, or a non-string -- a value that would render as a blank cell
        the reader cannot trace back to anything.
        """
        value = self._present(key)
        if not isinstance(value, str):
            self._reject(key, 'text', value)
        return value

    def flag(self, key: str) -> bool:
        value = self._present(key)
        if not isinstance(value, bool):
            self._reject(key, 'a boolean', value)
        return value

    def mapping(self, key: str) -> 'Fields':
        """A nested block, itself read through this same loud API."""
        value = self._present(key)
        if not isinstance(value, Mapping):
            self._reject(key, 'a mapping', value)
        return Fields(value, report=self._report,
                      where=f'{self._where}.{key}')

    def rows(self, key: str) -> List['Fields']:
        """A list of rows (e.g. ``year_by_year``), each read loudly."""
        value = self._present(key)
        if not isinstance(value, (list, tuple)):
            self._reject(key, 'a list', value)
        return [Fields(row, report=self._report, where=f'{self._where}.{key}[{i}]')
                for i, row in enumerate(value)]

    def texts(self, key: str) -> List[str]:
        """A list of names. An empty list says that there are none."""
        value = self._present(key)
        if (not isinstance(value, (list, tuple))
                or not all(isinstance(item, str) for item in value)):
            self._reject(key, 'a list of text', value)
        return list(value)

    # -- declared optionals --------------------------------------------------
    def opt_num(self, key: str, *, absent, reason: str):
        """A number whose ABSENCE is a legitimate value, with the reason
        stated at the call site.

        ``reason`` must be a full sentence naming the household situation in
        which this field is genuinely absent -- "a household that declared no
        property has no house value". A silent default is the defect #483
        exists to end; an explained one is a modelling decision.
        """
        _require_reason(self._report, self._where, key, reason)
        value = self._source.get(key)
        if value is None:
            # ``absent=None`` is the "no override" sentinel some callers need
            # (a swept row that never set an income means "use the base one").
            return None if absent is None else float(absent)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            self._reject(key, 'a number', value)
        return float(value)

    def opt_mapping(self, key: str, *, reason: str) -> 'Fields':
        """A nested block whose ABSENCE is legitimate (a household that
        declared no owned property), read through this same loud API.

        The returned view is over an empty mapping when the block is absent,
        so its own reads still have to declare their optionality -- the
        absence of the block never licenses a silent zero for a field inside
        it.
        """
        _require_reason(self._report, self._where, key, reason)
        value = self._source.get(key)
        if value is None:
            return Fields({}, report=self._report,
                          where=f'{self._where}.{key} [not declared]')
        if not isinstance(value, Mapping):
            self._reject(key, 'a mapping', value)
        return Fields(value, report=self._report, where=f'{self._where}.{key}')

    def opt_text(self, key: str, *, absent: str, reason: str) -> str:
        _require_reason(self._report, self._where, key, reason)
        value = self._source.get(key)
        if value is None:
            return absent
        if not isinstance(value, str):
            self._reject(key, 'text', value)
        return value


_MIN_REASON = 20


def _require_reason(report: str, where: str, key: str, reason: str) -> None:
    """An optional read must say WHY absence is a value. Enforced here so the
    escape hatch cannot be used as a synonym for ``.get(key, 0)``."""
    if not isinstance(reason, str) or len(reason.strip()) < _MIN_REASON:
        raise ValueError(
            f"{report}: opt read of {key!r} at {where} needs a `reason` of at "
            f"least {_MIN_REASON} characters saying why absence is a value, "
            f"got {reason!r} (issue #483)")
