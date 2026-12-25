#!/usr/bin/env python3
"""Tests for Issue #114: ScenarioOverlay null-or-delta overlay pattern (DP#18).

Per DP#18: overlays modify a base config — they don't replace it.
Income fields default to None (meaning "no change from base") rather than 0.0
(which would silently zero out base income).

All test data uses round numbers per DP#13/DP#15.
"""

from member_income import member_year_income
from one_persons_pay import paid_instead
import unittest

from scenario_overlay import ScenarioOverlay, build_overlay_config


def _base_cfg():
    """Minimal base config for overlay tests. Round numbers per DP#13."""
    return {
        'family': {
            'members': [
                {'role': 'primary', 'gross_income': 150000},
                {'role': 'spouse', 'gross_income': 75000},
            ],
        },
        'property': {
            'house_value': 500000,
            'mortgage_balance': 200000,
            'margin_available': 100000,
            'mortgage_rate': 0.05,
        },
        'accounts': {
            'resp_current_balance': 30000,
        },
        'assumptions': {
            'investment_return': 0.07,
        },
    }


class TestScenarioOverlayNullDelta(unittest.TestCase):
    """Test that ScenarioOverlay uses None to mean 'no change from base'."""

    def test_income_defaults_to_none(self):
        """Per DP#18: income fields default to None, not 0.0."""
        overlay = ScenarioOverlay(label="test")
        self.assertIsNone(overlay.income_overrides)

    def test_none_income_preserves_base(self):
        """Per DP#18: None income means 'keep base', not 'set to zero'."""
        base = _base_cfg()
        overlay = ScenarioOverlay(label="test")
        derived = build_overlay_config(base, overlay)
        # Base incomes preserved, not zeroed
        self.assertEqual(derived['family']['members'][0]['gross_income'], 150000)
        self.assertEqual(derived['family']['members'][1]['gross_income'], 75000)

    def _paid(self, **overrides):
        """What each adult is paid in 2026, for overlays given by role."""
        derived = build_overlay_config(_base_cfg(), ScenarioOverlay(
            label="test", income_overrides=overrides))
        return [member_year_income(m, 2026, 0.0, 0).income
                for m in derived['family']['members']]

    def test_an_override_replaces_the_pay(self):
        self.assertEqual(self._paid(primary=[paid_instead(180000)],
                                    spouse=[paid_instead(90000)]), [180000, 90000])

    def test_partial_income_override(self):
        """Can override just primary income while preserving spouse income."""
        self.assertEqual(self._paid(primary=[paid_instead(200000)]), [200000, 75000])

    def test_zero_income_is_explicit(self):
        """An override that pays 0 isn't confused with no override."""
        self.assertEqual(self._paid(primary=[paid_instead(0)], spouse=[paid_instead(0)]),
                         [0, 0])

    def test_an_override_for_a_role_nobody_has_is_refused(self):
        with self.assertRaisesRegex(ValueError, "'child_a'"):
            self._paid(child_a=[paid_instead(1)])

    def test_overlay_does_not_mutate_base(self):
        """Per DP#18: overlay produces derived config without mutating base."""
        base = _base_cfg()
        overlay = ScenarioOverlay(
            label="test", income_overrides={'primary': [paid_instead(180000)]})
        build_overlay_config(base, overlay)
        # Base should not be mutated
        self.assertEqual(base, _base_cfg())

    def test_mortgage_rate_override_with_none_income(self):
        """Can override mortgage rate while keeping base incomes."""
        base = _base_cfg()
        overlay = ScenarioOverlay(label="test", mortgage_rate=0.06)
        derived = build_overlay_config(base, overlay)
        self.assertEqual(derived['property']['mortgage_rate'], 0.06)
        # Incomes preserved
        self.assertEqual(derived['family']['members'][0]['gross_income'], 150000)
        self.assertEqual(derived['family']['members'][1]['gross_income'], 75000)


if __name__ == '__main__':
    unittest.main()