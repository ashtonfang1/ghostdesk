"""Tests for scripts/ram_guard.py. Standard library only; runs on Linux.

The RAM gate is a safety feature, so these tests pin its math, its refusal
rules and the fact that there is no way to bypass it.
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import ram_guard as rg  # noqa: E402


def fake_snapshot(available=5.5, safe=3.5, pressure="NORMAL", level=1, pending=0.0):
    return {
        "host": {
            "available_gib": available,
            "total_gib": 8.0,
            "pressure": pressure,
            "pressure_level": level,
        },
        "monitor0": {},
        "monitors": [],
        "default_monitor_id": 1,
        "active_count": 0,
        "active_live_gib": 0.0,
        "active_reserved_gib": 0.0,
        "pending_gib": pending,
        "reserve_gib": 2.0,
        "safe_allocatable_gib": safe,
    }


class BudgetTests(unittest.TestCase):
    def test_default_monitor_budget(self):
        b = rg.compute_budget(1280, 720, False, "standard")
        self.assertAlmostEqual(b["total_gib"], 2.7337, places=3)
        self.assertEqual(b["profile"], "standard")

    def test_hidpi_heavy_4k_budget(self):
        b = rg.compute_budget(3840, 2160, True, "heavy")
        self.assertAlmostEqual(b["total_gib"], 4.5144, places=3)
        self.assertTrue(b["hidpi"])

    def test_unknown_profile_falls_back_to_standard(self):
        self.assertEqual(rg.compute_budget(1280, 720, False, "bogus")["profile"], "standard")

    def test_hidpi_costs_more(self):
        flat = rg.compute_budget(1920, 1080, False, "light")["total_gib"]
        hidpi = rg.compute_budget(1920, 1080, True, "light")["total_gib"]
        self.assertGreater(hidpi, flat)


class ResolutionTests(unittest.TestCase):
    def test_presets(self):
        self.assertEqual(rg.parse_resolution("720p"), (1280, 720))
        self.assertEqual(rg.parse_resolution("4K"), (3840, 2160))
        self.assertEqual(rg.parse_resolution("ultrawide"), (3440, 1440))

    def test_explicit_size(self):
        self.assertEqual(rg.parse_resolution("1600x900"), (1600, 900))

    def test_rejects_bad_input(self):
        for bad in ("banana", "100x100", "9000x9000", "", "1280"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    rg.parse_resolution(bad)


class EnvParserTests(unittest.TestCase):
    def test_parses_quotes_and_never_evaluates(self):
        text = (
            'NAME="Build box"\n'
            "export PROFILE=heavy\n"
            "this is not an assignment\n"
            'QUOTED="a \\"b\\" \\$c"\n'
            "EVIL=$(touch /tmp/ghostdesk-should-not-exist)\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "monitor.env"
            path.write_text(text, encoding="utf-8")
            data = rg.parse_env_file(path)
        self.assertEqual(data["NAME"], "Build box")
        self.assertEqual(data["PROFILE"], "heavy")
        self.assertEqual(data["QUOTED"], 'a "b" $c')
        self.assertEqual(data["EVIL"], "$(touch /tmp/ghostdesk-should-not-exist)")
        self.assertNotIn("this", data)

    def test_missing_file_is_empty(self):
        self.assertEqual(rg.parse_env_file(Path("/nonexistent/monitor.env")), {})


class ParserTests(unittest.TestCase):
    def test_vdisplay_info(self):
        sample = "[0] displayID=1 main=yes logical=1512x982 pixels=3024x1964\n"
        shown = rg.parse_vdisplay_info(sample)
        self.assertEqual(len(shown), 1)
        self.assertTrue(shown[0]["main"])
        self.assertEqual(shown[0]["resolution"], "3024x1964")

    def test_swap_usage(self):
        swap = rg._parse_swapusage("total = 2048.00M  used = 1024.00M  free = 1024.00M  (encrypted)")
        self.assertAlmostEqual(swap["total_gib"], 2.0, places=2)
        self.assertAlmostEqual(swap["used_gib"], 1.0, places=2)


class HostMemoryTests(unittest.TestCase):
    VM_STAT = (
        "Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
        "Pages free:                               100.\n"
        "Pages active:                          262144.\n"
        "Pages inactive:                         50000.\n"
        "Pages wired down:                       65536.\n"
        "Pages purgeable:                            0.\n"
        "Pages occupied by compressor:           65536.\n"
    )

    def test_reads_vm_stat_with_dynamic_page_size(self):
        outputs = {
            ("-n", "hw.memsize"): str(16 * 1024 ** 3),
            ("-n", "hw.pagesize"): "16384",
            ("-n", "kern.memorystatus_vm_pressure_level"): "1",
            ("-n", "vm.swapusage"): "total = 0.00M  used = 0.00M  free = 0.00M  (encrypted)",
            (): self.VM_STAT,
        }

        def fake_find(name, fallbacks=None):
            return f"/fake/{name}" if name in ("sysctl", "vm_stat") else None

        def fake_run(args, timeout=4.0):
            return subprocess.CompletedProcess(args, 0, stdout=outputs.get(tuple(args[1:]), ""), stderr="")

        with mock.patch.object(rg, "find_cmd", fake_find), mock.patch.object(rg, "run_cmd", fake_run):
            host = rg.host_memory()
        self.assertAlmostEqual(host["total_gib"], 16.0, places=2)
        self.assertAlmostEqual(host["used_gib"], 6.0, places=2)
        self.assertAlmostEqual(host["available_gib"], 10.0, places=2)
        self.assertEqual(host["pressure"], "NORMAL")
        self.assertEqual(host["memory_source"], "vm_stat")


class GateTests(unittest.TestCase):
    def plan(self, width, height, hidpi, profile, **snap):
        with mock.patch.object(rg, "status_snapshot", return_value=fake_snapshot(**snap)):
            return rg.build_plan(Path("/nonexistent"), width, height, hidpi, profile, 1)

    def test_refuses_when_not_enough_safe_ram(self):
        plan = self.plan(3840, 2160, True, "heavy")
        self.assertFalse(plan["fits"])
        self.assertEqual(plan["max_additional"], 0)
        self.assertEqual(len(plan["reasons"]), 1)

    def test_allows_when_it_fits(self):
        plan = self.plan(1280, 720, False, "light")
        self.assertTrue(plan["fits"])
        self.assertEqual(plan["max_additional"], 1)

    def test_memory_pressure_blocks_even_with_plenty_of_ram(self):
        plan = self.plan(1280, 720, False, "light", available=14.0, safe=12.0, pressure="WARN", level=2)
        self.assertFalse(plan["fits"])
        self.assertTrue(plan["pressure_block"])
        self.assertEqual(plan["max_additional"], 0)

    def test_fitting_options_match_the_docs(self):
        self.assertEqual(
            rg.fitting_options(3.5),
            ["720p light (1.93 GiB)", "900p light (1.94 GiB)", "1080p light (1.95 GiB)"],
        )

    def test_plan_exit_code_is_1_on_refusal(self):
        out = io.StringIO()
        with mock.patch.object(rg, "status_snapshot", return_value=fake_snapshot()), \
                tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(out):
            code = rg.main(["plan", "--resolution", "4k", "--hidpi", "--profile", "heavy",
                            "--json", "--global-dir", tmp])
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out.getvalue())["fits"])

    def test_invalid_resolution_is_an_error_not_a_pass(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(rg.main(["plan", "--resolution", "banana"]), 1)

    def test_there_is_no_force_flag(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                rg.main(["plan", "--force"])
        self.assertEqual(caught.exception.code, 2)
        source = (ROOT / "scripts" / "ram_guard.py").read_text(encoding="utf-8")
        self.assertNotIn('add_argument("--force"', source)


class MonitorDiscoveryTests(unittest.TestCase):
    def test_next_id_is_highest_plus_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(rg.next_monitor_id(root), 1)
            for mid in (1, 3):
                d = root / "monitors" / f"m{mid}"
                d.mkdir(parents=True)
                (d / "monitor.env").write_text(f"MONITOR_ID={mid}\n", encoding="utf-8")
            self.assertEqual(rg.next_monitor_id(root), 4)

    def test_reads_a_monitor_record_with_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "monitors" / "m9"
            mdir.mkdir(parents=True)
            (mdir / "monitor.env").write_text(
                'MONITOR_ID=9\nNAME="Build box"\nBG_USER=ghostdesk9\nPROFILE=standard\n',
                encoding="utf-8",
            )
            record = rg.read_monitor_record(mdir, 9, {})
        self.assertEqual(record["name"], "Build box")
        self.assertEqual((record["width"], record["height"]), (1280, 720))
        self.assertFalse(record["hidpi"])
        self.assertAlmostEqual(record["reserved_gib"], 2.7337, places=3)


if __name__ == "__main__":
    unittest.main()
