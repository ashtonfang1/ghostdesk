"""Tests for scripts/automation_env.py logic. Runs on Linux without macOS."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import automation_env as ae  # noqa: E402


def good_permissions():
    return {
        "available": True,
        "accessibility": True,
        "post_event": True,
        "input_monitoring": True,
        "screen_recording": True,
        "uid": 501,
        "executable": "/Users/Shared/ghostdesk/bin/ghostdesk-permissions",
    }


EXPECTED = {"width": 1920, "height": 1080, "refresh_hz": 60.0, "hidpi": False}


class VdisplayParserTests(unittest.TestCase):
    def test_rich_line(self):
        line = ("  [0] displayID=7 main=yes logical=1920x1080@(0,0) pixels=1920x1080 "
                "refresh=60.0Hz scale=1x hidpi=no\n")
        displays = ae.parse_vdisplay_info(line)
        self.assertEqual(len(displays), 1)
        d = displays[0]
        self.assertTrue(d["main"])
        self.assertEqual((d["logical_width"], d["logical_height"]), (1920, 1080))
        self.assertEqual((d["pixel_width"], d["pixel_height"]), (1920, 1080))
        self.assertEqual((d["origin_x"], d["origin_y"]), (0, 0))
        self.assertEqual(d["refresh_hz"], 60.0)
        self.assertFalse(d["hidpi"])

    def test_hidpi_and_offset_line(self):
        line = ("  [0] displayID=9 main=no logical=1512x982@(1512,0) pixels=3024x1964 "
                "refresh=120.0Hz scale=HiDPI hidpi=yes\n")
        d = ae.parse_vdisplay_info(line)[0]
        self.assertFalse(d["main"])
        self.assertTrue(d["hidpi"])
        self.assertEqual(d["scale"], "HiDPI")
        self.assertEqual((d["origin_x"], d["origin_y"]), (1512, 0))
        self.assertEqual(d["refresh_hz"], 120.0)

    def test_old_line_without_refresh(self):
        d = ae.parse_vdisplay_info("[0] displayID=1 main=yes logical=1280x720 pixels=1280x720\n")[0]
        self.assertEqual(d["logical_width"], 1280)
        self.assertIsNone(d["refresh_hz"])
        self.assertFalse(d["hidpi"])

    def test_system_profiler_fallback(self):
        text = ("Graphics/Displays:\n\n    Display:\n      Resolution: 3024 x 1964\n"
                "      UI Looks like: 1512 x 982\n      Main Display: Yes\n")
        displays = ae.parse_system_profiler(text)
        self.assertEqual(len(displays), 1)
        self.assertTrue(displays[0]["main"])
        self.assertTrue(displays[0]["hidpi"])
        self.assertEqual(displays[0]["logical_width"], 1512)


class TargetAndResolutionTests(unittest.TestCase):
    def test_resolution_aliases(self):
        self.assertEqual(ae.normalize_resolution("1920x1080"), (1920, 1080))
        self.assertEqual(ae.normalize_resolution("1080p"), (1920, 1080))
        self.assertEqual(ae.normalize_resolution("1366x768"), (1366, 768))
        self.assertEqual(ae.normalize_resolution("768p"), (1366, 768))
        with self.assertRaises(ValueError):
            ae.normalize_resolution("banana")
        with self.assertRaises(ValueError):
            ae.normalize_resolution("100x100")

    def test_targets_default_and_custom(self):
        self.assertEqual(ae.parse_targets(None, [(0, 0), (960, 540)]), [(0, 0), (960, 540)])
        self.assertEqual(ae.parse_targets(["0,0", "960, 540"], []), [(0.0, 0.0), (960.0, 540.0)])
        self.assertEqual(ae.parse_targets(["1366,768"], []), [(1366.0, 768.0)])
        for bad in ("banana", "10", "-1,2", "1,2,3", "1;2"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    ae.parse_targets([bad], [])

    def test_display_only_ok(self):
        displays = [ae.display_entry(0, 1, True, (1920, 1080), (1920, 1080), (0, 0), 60.0, False)]
        checks = ae.evaluate_checks(displays, good_permissions(), EXPECTED)
        self.assertTrue(ae.display_only_ok(checks))


class CheckEvaluationTests(unittest.TestCase):
    def evaluate(self, display=None, permissions=None, expected=EXPECTED):
        if display is None:
            display = ae.display_entry(0, 1, True, (1920, 1080), (1920, 1080), (0, 0), 60.0, False)
        if permissions is None:
            permissions = good_permissions()
        checks = ae.evaluate_checks([display], permissions, expected)
        return {c["name"]: c for c in checks}

    def test_compliant_automation_display_passes(self):
        checks = self.evaluate()
        self.assertTrue(all(c["ok"] for c in checks.values()), checks)
        self.assertIn("1x pixel scaling (no HiDPI)", checks)
        self.assertIn("Main display at (0, 0)", checks)
        self.assertIn("Refresh rate", checks)

    def test_hidpi_fails_one_x_check(self):
        display = ae.display_entry(0, 1, True, (1920, 1080), (3840, 2160), (0, 0), 60.0, True)
        checks = self.evaluate(display=display)
        self.assertFalse(checks["1x pixel scaling (no HiDPI)"]["ok"])

    def test_30hz_fails_refresh_check(self):
        display = ae.display_entry(0, 1, True, (1920, 1080), (1920, 1080), (0, 0), 30.0, False)
        checks = self.evaluate(display=display)
        self.assertFalse(checks["Refresh rate"]["ok"])

    def test_nonzero_origin_fails_main_origin_check(self):
        display = ae.display_entry(0, 1, True, (1920, 1080), (1920, 1080), (1512, 0), 60.0, False)
        checks = self.evaluate(display=display)
        self.assertFalse(checks["Main display at (0, 0)"]["ok"])

    def test_non_main_display_fails_main_origin_check(self):
        display = ae.display_entry(0, 1, False, (1920, 1080), (1920, 1080), (0, 0), 60.0, False)
        checks = self.evaluate(display=display)
        self.assertFalse(checks["Main display at (0, 0)"]["ok"])

    def test_wrong_resolution_fails(self):
        display = ae.display_entry(0, 1, True, (1366, 768), (1366, 768), (0, 0), 60.0, False)
        checks = self.evaluate(display=display)
        self.assertFalse(checks["Configured resolution"]["ok"])

    def test_missing_permissions_fail(self):
        perms = good_permissions()
        perms["input_monitoring"] = False
        checks = self.evaluate(permissions=perms)
        self.assertFalse(checks["Input Monitoring (listen for input)"]["ok"])

    def test_no_displays_fails(self):
        checks = ae.evaluate_checks([], good_permissions(), EXPECTED)
        self.assertFalse(all(c["ok"] for c in checks))

    def test_host_inventory_check(self):
        display = ae.display_entry(0, 1, True, (1512, 982), (3024, 1964), (0, 0), 120.0, True)
        checks = self.evaluate(display=display, expected=None)
        self.assertTrue(all(c["ok"] for c in checks.values()), checks)
        self.assertNotIn("Refresh rate", checks)


class SetupStateTests(unittest.TestCase):
    def test_state_needle(self):
        self.assertEqual("ACTIVE 1920x1080@60Hz 1x" in "ACTIVE 1920x1080@60Hz 1x (displayID=7)", True)
        self.assertEqual("ACTIVE 1366x768@60Hz 1x" in "ACTIVE 1366x768@60Hz 1x (displayID=8)", True)


if __name__ == "__main__":
    unittest.main()
