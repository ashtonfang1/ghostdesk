"""Tests for scripts/automation_env.py logic. Runs on Linux without macOS."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TESTS = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(TESTS))

import automation_env as ae  # noqa: E402
import fake_ghostdesk  # noqa: E402

FAKE_CLI_SOURCE = TESTS / "fake_ghostdesk.py"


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


class MonitorHelperTests(unittest.TestCase):
    def test_list_and_default_monitor(self):
        with tempfile.TemporaryDirectory() as tmp:
            gdir = Path(tmp)
            self.assertEqual(ae.list_monitor_ids(str(gdir)), [])
            self.assertIsNone(ae.default_monitor_id(str(gdir)))
            for mid in (3, 1, 2):
                mdir = gdir / "monitors" / f"m{mid}"
                mdir.mkdir(parents=True)
                (mdir / "monitor.env").write_text(f'BG_USER="ghostdesk{mid}"\n', encoding="utf-8")
            self.assertEqual(ae.list_monitor_ids(str(gdir)), [1, 2, 3])
            self.assertEqual(ae.default_monitor_id(str(gdir)), 1)
            (gdir / "default_monitor").write_text("2\n", encoding="utf-8")
            self.assertEqual(ae.default_monitor_id(str(gdir)), 2)
            (gdir / "default_monitor").write_text("9\n", encoding="utf-8")
            self.assertEqual(ae.default_monitor_id(str(gdir)), 1)

    def test_default_monitor_by_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            gdir = Path(tmp)
            for mid, name in ((1, "Alpha"), (2, "Macro box")):
                mdir = gdir / "monitors" / f"m{mid}"
                mdir.mkdir(parents=True)
                (mdir / "monitor.env").write_text(f'NAME="{name}"\n', encoding="utf-8")
            (gdir / "default_monitor").write_text("macro box\n", encoding="utf-8")
            self.assertEqual(ae.default_monitor_id(str(gdir)), 2)

    def test_login_password_kinds(self):
        with tempfile.TemporaryDirectory() as tmp:
            gdir = Path(tmp)
            mdir = gdir / "monitors" / "m1"
            mdir.mkdir(parents=True)
            self.assertEqual(ae.read_login_password(str(gdir), 1), ("none", ""))
            (mdir / "login_password").write_text("Secret123\n", encoding="utf-8")
            self.assertEqual(ae.read_login_password(str(gdir), 1), ("stored", "Secret123"))
            (mdir / "login_password").write_text(ae.MAC_PASSWORD_MARKER + "\n", encoding="utf-8")
            self.assertEqual(ae.read_login_password(str(gdir), 1), ("mac", ""))

    def test_monitor_user_from_env(self):
        with tempfile.TemporaryDirectory() as tmp:
            gdir = Path(tmp)
            mdir = gdir / "monitors" / "m2"
            mdir.mkdir(parents=True)
            (mdir / "monitor.env").write_text('BG_USER="ghostdesk7"\n', encoding="utf-8")
            self.assertEqual(ae.monitor_user(str(gdir), 2), "ghostdesk7")
            self.assertEqual(ae.monitor_user(str(gdir), 5), "ghostdesk5")


class FakeCliCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.global_dir = self.root / "ghostdesk"
        self.bin_dir = self.global_dir / "bin"
        self.bin_dir.mkdir(parents=True)
        for name in ("ghostdesk-permissions", "gclick", "ghostdesk-clickprobe"):
            self.write_exe(name, "#!/bin/sh\nexit 0\n")
        self.write_exe("ghostdesk-automation", "#!/bin/sh\nexit 0\n")
        self.write_exe(
            "vdisplay",
            "#!/bin/sh\necho '[0] displayID=1 main=yes logical=1920x1080@(0,0) "
            "pixels=1920x1080 refresh=60.0Hz scale=1x hidpi=no'\n",
        )
        self.fake_cli = self.root / "fake-ghostdesk"
        shutil.copyfile(FAKE_CLI_SOURCE, self.fake_cli)
        self.fake_cli.chmod(0o755)
        self._old_poll = ae.START_POLL_SECONDS
        ae.START_POLL_SECONDS = 0.01
        self.save_state(self.load_state())

    def tearDown(self):
        ae.START_POLL_SECONDS = self._old_poll
        self._tmp.cleanup()

    def write_exe(self, name: str, text: str) -> Path:
        path = self.bin_dir / name
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)
        return path

    def load_state(self) -> dict:
        path = self.global_dir / "fake_state.json"
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
        return json.loads(json.dumps(fake_ghostdesk.DEFAULT_STATE))

    def save_state(self, state: dict) -> None:
        self.global_dir.mkdir(parents=True, exist_ok=True)
        (self.global_dir / "fake_state.json").write_text(json.dumps(state), encoding="utf-8")

    def update_state(self, **updates) -> None:
        state = self.load_state()
        state.update(updates)
        self.save_state(state)

    def calls(self) -> list[dict]:
        path = self.global_dir / "fake_calls.log"
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def called(self, *prefix: str) -> list[dict]:
        return [c for c in self.calls() if c["args"][:len(prefix)] == list(prefix)]

    def make_monitor(self, mid: int = 1, online: bool = False, password: str | None = "TestPass123",
                     viewer: str = "CLOSED", name: str | None = None,
                     width: int = 1920, height: int = 1080) -> None:
        name = name or f"Monitor {mid}"
        mdir = self.global_dir / "monitors" / f"m{mid}"
        for sub in ("workspace", "jobs", "queue"):
            (mdir / sub).mkdir(parents=True, exist_ok=True)
        (mdir / "monitor.env").write_text(
            f'MONITOR_ID="{mid}"\nNAME="{name}"\nLABEL="{name}"\nBG_USER="ghostdesk{mid}"\n'
            f'TUNNEL_PORT="{5900 + mid}"\nPROFILE="standard"\n', encoding="utf-8")
        (mdir / "display.env").write_text(
            f"VD_WIDTH={width}\nVD_HEIGHT={height}\nVD_REFRESH=60\nVD_HIDPI=0\n", encoding="utf-8")
        (mdir / "display_state").write_text(f"ACTIVE {width}x{height}@60Hz 1x (displayID=7)\n", encoding="utf-8")
        pw_file = mdir / "login_password"
        if password:
            pw_file.write_text(password + "\n", encoding="utf-8")
        elif pw_file.exists():
            pw_file.unlink()
        state = self.load_state()
        state["monitors"] = sorted(set(state["monitors"] + [mid]))
        state["online"][str(mid)] = online
        state["viewer"] = viewer
        self.save_state(state)

    def hidden_args(self) -> list[str]:
        return ["--global-dir", str(self.global_dir), "--users-root", str(self.root / "Users"),
                "--ghostdesk", str(self.fake_cli)]

    def run_main(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ae.main(list(argv) + self.hidden_args())
        return code, out.getvalue(), err.getvalue()

    def run_run(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ae.main(["run"] + self.hidden_args() + list(argv))
        return code, out.getvalue(), err.getvalue()

    def make_executable(self, path: Path) -> Path:
        path.write_text("#!/bin/sh\necho macro\n", encoding="utf-8")
        path.chmod(0o755)
        return path

    def disable_permissions(self, *names: str) -> None:
        state = self.load_state()
        for name in names:
            state["permissions"][name] = False
        self.save_state(state)


class StartFlowTests(FakeCliCase):
    def test_start_creates_monitor_and_verifies(self):
        code, out, err = self.run_main(["start", "--resolution", "1920x1080", "--wait", "5", "--json"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["ok"])
        self.assertTrue(result["verified"])
        self.assertTrue(result["created"])
        self.assertEqual(result["monitor"], 1)
        self.assertTrue(result["viewer_hidden"])
        creates = self.called("monitor", "create")
        self.assertEqual(len(creates), 1)
        self.assertIn("--random-password", creates[0]["args"])
        self.assertIn("1920x1080", creates[0]["args"])
        self.assertIn("Macro box", creates[0]["args"])
        speeds = self.called("speed")
        self.assertEqual(speeds[-1]["args"], ["speed", "--resolution", "1920x1080", "--refresh", "60"])
        self.assertEqual(self.calls()[-1]["args"], ["hide"])
        self.assertEqual(self.called("permissions"), [])

    def test_start_reuses_existing_monitor_with_soft_boot_wait(self):
        self.make_monitor(1, online=False, password=None)
        self.update_state(boot_soft_exit=True, online_after_boot_polls=2)
        code, out, err = self.run_main(["start", "--resolution", "1366x768", "--wait", "5", "--json"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["ok"])
        self.assertFalse(result["created"])
        self.assertEqual(result["monitor"], 1)
        self.assertEqual(result["resolution"], "1366x768")
        self.assertEqual(self.called("monitor", "create"), [])
        resets = self.called("monitor", "password")
        self.assertEqual(len(resets), 1)
        self.assertIn("--random", resets[0]["args"])
        self.assertEqual(len(self.called("boot")), 1)
        self.assertEqual(self.called("speed")[-1]["args"],
                         ["speed", "--resolution", "1366x768", "--refresh", "60"])
        self.assertGreaterEqual(len(self.called("hide")), 1)
        self.assertIn("ghostdesk1", err)
        self.assertIn("FakeResetPw2", err)

    def test_start_prints_sign_in_details_while_waiting(self):
        self.make_monitor(1, online=False, password="TestPass123")
        self.update_state(boot_delay=0.08)
        code, out, err = self.run_main(["start", "--resolution", "1920x1080", "--wait", "5"])
        self.assertEqual(code, 0, out + err)
        self.assertIn("Sign in to Monitor 1", out)
        self.assertIn("Username: ghostdesk1", out)
        self.assertIn("Password: TestPass123", out)
        self.assertIn("Waiting up to 5s", out)
        self.assertIn("Ready.", out)

    def test_start_reports_missing_permissions_without_input(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.disable_permissions("Input Monitoring (listen for input)")
        code, out, err = self.run_main(["start", "--no-input", "--json"])
        self.assertEqual(code, 1)
        result = json.loads(out)
        self.assertFalse(result["ok"])
        self.assertFalse(result["verified"])
        self.assertEqual(result["permissions"]["pending"], ["Input Monitoring (listen for input)"])
        self.assertIsNone(result["click_test"])
        self.assertFalse(result["viewer_hidden"])
        self.assertEqual(self.called("permissions"), [])
        self.assertEqual(self.called("hide"), [])
        probes = [c for c in self.calls() if c["args"][0] == "exec" and "ghostdesk-clickprobe" in c["args"][-1]]
        self.assertEqual(probes, [])
        self.assertIn("ghostdesk-permissions", err)
        self.assertIn("ghostdesk automation start", result["next"][-1])

    def test_start_interactive_permission_loop_grants_viewer_and_hides(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.disable_permissions("Accessibility (control apps)")
        self.update_state(grant_on_permissions_cmd=True)
        with mock.patch.object(ae, "can_prompt", return_value=True), \
                mock.patch("builtins.input", return_value=""), \
                mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_main(["start", "--resolution", "1920x1080"])
        self.assertEqual(code, 0, out + err)
        self.assertIn("Ready.", out)
        self.assertEqual(len(self.called("view")), 1)
        self.assertEqual(len(self.called("permissions")), 1)
        self.assertEqual(len(self.called("hide")), 1)
        self.assertIn("Permissions PASS", out)
        self.assertIn("Click test PASS", out)

    def test_start_display_failure_stops_before_permissions_and_hide(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(display_pass=False)
        code, out, err = self.run_main(["start", "--no-input", "--json"])
        self.assertEqual(code, 1)
        result = json.loads(out)
        self.assertFalse(result["ok"])
        self.assertFalse(result["display"]["ok"])
        self.assertEqual(self.called("permissions"), [])
        self.assertEqual(self.called("hide"), [])
        probes = [c for c in self.calls() if c["args"][0] == "exec" and "ghostdesk-clickprobe" in c["args"][-1]]
        self.assertEqual(probes, [])

    def test_start_hard_boot_failure_is_reported_quickly(self):
        self.make_monitor(1, online=False)
        self.update_state(boot_hard_fail="Remote Login (SSH) or Screen Sharing is currently OFF.\nEnable both.")
        code, out, err = self.run_main(["start", "--wait", "5", "--json"])
        self.assertEqual(code, 2)
        result = json.loads(out)
        self.assertFalse(result["ok"])
        self.assertIn("Remote Login", result["error"])
        self.assertEqual(self.called("speed"), [])

    def test_start_with_macro_pushes_runs_and_hides(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        script = self.make_executable(self.root / "my-macro.sh")
        self.update_state(exec_output="macro says hi", exec_code=0)
        code, out, err = self.run_main(["start", "--resolution", "1920x1080", "--macro", str(script), "--json"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["ok"])
        macro = result["macro"]
        self.assertEqual(macro["mode"], "foreground")
        self.assertTrue(macro["ok"])
        self.assertEqual(macro["output"], "macro says hi")
        self.assertEqual(macro["workspace_path"], "macro/my-macro.sh")
        self.assertIn("./macro/my-macro.sh", macro["command"])
        self.assertTrue((self.global_dir / "monitors" / "m1" / "workspace" / "macro" / "my-macro.sh").is_file())
        pushes = self.called("push")
        self.assertEqual(pushes[-1]["args"][1:], [str(script), "macro/my-macro.sh"])
        self.assertFalse(result["viewer_hidden"])

    def test_start_with_background_macro_starts_job(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        script = self.make_executable(self.root / "bg-macro.sh")
        code, out, err = self.run_main(["start", "--macro", str(script), "--background", "--json"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["macro"]["mode"], "background")
        self.assertEqual(result["macro"]["job"], "macro")
        starts = self.called("start")
        self.assertEqual(len(starts), 1)
        self.assertIn("--job", starts[0]["args"])
        self.assertIn("./macro/bg-macro.sh", starts[0]["args"][-1])

    def test_start_rejects_background_without_macro(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        code, out, err = self.run_main(["start", "--background", "--json"])
        self.assertEqual(code, 2)
        result = json.loads(out)
        self.assertIn("--background works only with --macro", result["error"])
        self.assertEqual(self.called("speed"), [])
        self.assertEqual(self.called("exec"), [])

    def test_start_password_reset_failure_is_reported(self):
        self.make_monitor(1, online=False, password=None)
        self.update_state(password_reset_fail=True)
        code, out, err = self.run_main(["start", "--wait", "5", "--json"])
        self.assertEqual(code, 2)
        result = json.loads(out)
        self.assertFalse(result["ok"])
        self.assertIn("Could not reset the password", result["error"])
        self.assertEqual(self.called("boot"), [])
        self.assertEqual(self.called("speed"), [])

    def test_start_interactive_click_retry_after_gclick_grant(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(click_fail_first=1)
        with mock.patch.object(ae, "can_prompt", return_value=True), \
                mock.patch("builtins.input", return_value=""), \
                mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_main(["start", "--resolution", "1920x1080"])
        self.assertEqual(code, 0, out + err)
        self.assertIn("Click self-test FAILED", out)
        self.assertIn("Click test PASS", out)
        self.assertIn("Ready.", out)
        self.assertEqual(self.load_state()["click_calls"], 2)
        self.assertEqual(len(self.called("permissions")), 1)
        self.assertEqual(len(self.called("hide")), 1)


class RunMacroTests(FakeCliCase):
    def test_run_file_with_args_foreground(self):
        self.make_monitor(1, online=True)
        script = self.root / "my macro.sh"
        script.write_text("#!/bin/sh\necho \"macro ran: $*\"\n", encoding="utf-8")
        script.chmod(0o644)
        self.update_state(exec_output="ran ok", exec_code=0)
        code, out, err = self.run_run(["--json", str(script), "--", "--flag", "a b"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "foreground")
        self.assertEqual(result["output"], "ran ok")
        self.assertEqual(result["workspace_path"], "macro/my macro.sh")
        command = result["command"]
        self.assertIn("./macro/my macro.sh", command)
        self.assertIn("--flag 'a b'", command)
        self.assertNotIn("chmod", command)
        workspace = self.global_dir / "monitors" / "m1" / "workspace"
        copied = workspace / "macro" / "my macro.sh"
        self.assertTrue(copied.is_file())
        self.assertTrue(os.access(copied, os.X_OK))
        # Run the exact command the monitor would run, from the workspace folder.
        local = subprocess.run(["/bin/sh", "-c", command], cwd=workspace, capture_output=True, text=True)
        self.assertEqual(local.returncode, 0, local.stderr)
        self.assertIn("macro ran: --flag a b", local.stdout)
        pushes = self.called("push")
        self.assertEqual(pushes[-1]["args"][1:], [str(script), "macro/my macro.sh"])
        execs = self.called("exec")
        self.assertEqual(execs[-1]["args"][-1], command)

    def test_run_text_keeps_macro_stdout_clean(self):
        self.make_monitor(1, online=True)
        script = self.make_executable(self.root / "m.sh")
        self.update_state(exec_output="ran ok", exec_code=0)
        code, out, err = self.run_run([str(script)])
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "ran ok")
        self.assertIn("Macro finished with exit code 0", err)

    def test_run_nonzero_exit_code_is_passed_through(self):
        self.make_monitor(1, online=True)
        script = self.make_executable(self.root / "m.sh")
        self.update_state(exec_output="boom", exec_code=7)
        code, out, err = self.run_run(["--json", str(script)])
        self.assertEqual(code, 7)
        result = json.loads(out)
        self.assertFalse(result["ok"])
        self.assertEqual(result["exit_code"], 7)

    def test_run_default_monitor_background(self):
        self.make_monitor(1, online=True)
        script = self.make_executable(self.root / "m.sh")
        code, out, err = self.run_run(["-b", "--json", str(script)])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["mode"], "background")
        self.assertEqual(result["job"], "macro")
        stops = self.called("stop")
        self.assertEqual(stops[-1]["args"], ["stop", "--job", "macro"])
        starts = self.called("start")
        self.assertEqual(starts[-1]["args"][:3], ["start", "--job", "macro"])
        self.assertEqual(self.called("exec"), [])

    def test_run_directory_same_name_entry(self):
        self.make_monitor(1, online=True)
        folder = self.root / "mytool"
        folder.mkdir()
        (folder / "mytool").write_text("#!/bin/sh\n", encoding="utf-8")
        code, out, err = self.run_run(["--json", str(folder)])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["workspace_path"], "macro/mytool/mytool")
        self.assertIn("./macro/mytool/mytool", result["command"])
        self.assertNotIn("chmod", result["command"])
        copied = self.global_dir / "monitors" / "m1" / "workspace" / "macro" / "mytool" / "mytool"
        self.assertTrue(os.access(copied, os.X_OK))

    def test_run_directory_single_executable_entry(self):
        self.make_monitor(1, online=True)
        folder = self.root / "tools"
        folder.mkdir()
        run_sh = folder / "run.sh"
        run_sh.write_text("#!/bin/sh\n", encoding="utf-8")
        run_sh.chmod(0o755)
        (folder / "readme.txt").write_text("notes\n", encoding="utf-8")
        code, out, err = self.run_run(["--json", str(folder)])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["workspace_path"], "macro/tools/run.sh")

    def test_run_directory_without_entry_fails_with_hint(self):
        self.make_monitor(1, online=True)
        folder = self.root / "ambiguous"
        folder.mkdir()
        (folder / "one.txt").write_text("1\n", encoding="utf-8")
        (folder / "two.txt").write_text("2\n", encoding="utf-8")
        code, out, err = self.run_run([str(folder)])
        self.assertEqual(code, 2)
        self.assertIn("could not pick one entry point", err)
        self.assertEqual(self.called("exec"), [])

    def test_run_command_string_not_a_local_path(self):
        self.make_monitor(1, online=True)
        self.update_state(exec_output="hello", exec_code=0)
        code, out, err = self.run_run(["--json", "echo hello"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertIsNone(result["workspace_path"])
        self.assertEqual(result["command"], "echo hello")
        self.assertEqual(self.called("push"), [])
        self.assertEqual(self.called("exec")[-1]["args"][-1], "echo hello")

    def test_run_offline_monitor_fails(self):
        self.make_monitor(1, online=False)
        script = self.make_executable(self.root / "m.sh")
        code, out, err = self.run_run(["--json", str(script)])
        self.assertEqual(code, 2)
        result = json.loads(out)
        self.assertIn("offline", result["error"])
        self.assertEqual(self.called("push"), [])


class DefaultMonitorTests(FakeCliCase):
    def test_setup_uses_default_monitor_without_m(self):
        self.make_monitor(2, online=True, viewer="HIDDEN")
        code, out, err = self.run_main(["setup", "--resolution", "1366x768", "--json"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["ok"])
        self.assertEqual(result["monitor"], 2)
        speeds = self.called("speed")
        self.assertEqual(speeds[-1]["monitor"], 2)
        self.assertEqual(speeds[-1]["args"], ["speed", "--resolution", "1366x768", "--refresh", "60"])

    def test_setup_without_monitors_points_to_start(self):
        code, out, err = self.run_main(["setup", "--json"])
        self.assertEqual(code, 2)
        result = json.loads(out)
        self.assertIn("automation start", result["error"])

    def test_test_uses_default_monitor_without_m(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        code, out, err = self.run_main(["test", "--json"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["ok"])
        self.assertEqual(result["monitor"], 1)
        probes = [c for c in self.called("exec") if "ghostdesk-clickprobe" in c["args"][-1]]
        self.assertEqual(len(probes), 1)


@unittest.skipUnless(shutil.which("zsh"), "zsh is not installed here")
class ZshWrapperTests(FakeCliCase):
    def run_wrapper(self, argv: list[str]):
        installed_script = self.bin_dir / "ghostdesk-automation"
        shutil.copyfile(ROOT / "scripts" / "automation_env.py", installed_script)
        installed_script.chmod(0o755)
        shutil.copyfile(self.fake_cli, self.bin_dir / "ghostdesk")
        (self.bin_dir / "ghostdesk").chmod(0o755)
        env = os.environ.copy()
        env["GHOSTDESK_GLOBAL_DIR"] = str(self.global_dir)
        env["GHOSTDESK_USERS_ROOT"] = str(self.root / "Users")
        env.pop("GHOSTDESK_MONITOR", None)
        return subprocess.run(["zsh", str(ROOT / "bin" / "ghostdesk")] + argv, env=env,
                              capture_output=True, text=True, timeout=60)

    def test_wrapper_passes_macro_args_after_path(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        script = self.make_executable(self.root / "my macro.sh")
        self.update_state(exec_output="MACRO RAN OK", exec_code=0)
        proc = self.run_wrapper(["-m", "1", "automation", "run", str(script), "--", "--flag", "x y"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("MACRO RAN OK", proc.stdout)
        command = self.called("exec")[-1]["args"][-1]
        self.assertIn("./macro/my macro.sh", command)
        self.assertIn("--flag 'x y'", command)

    def test_wrapper_default_monitor_json_and_help(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        script = self.make_executable(self.root / "m.sh")
        proc = self.run_wrapper(["automation", "run", "--json", str(script)])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertTrue(result["ok"])
        self.assertEqual(result["workspace_path"], "macro/m.sh")
        self.assertEqual(self.called("exec")[-1]["monitor"], 1)
        help_proc = self.run_wrapper(["automation", "start", "--help"])
        self.assertEqual(help_proc.returncode, 0)
        self.assertIn("--macro", help_proc.stdout)


if __name__ == "__main__":
    unittest.main()
