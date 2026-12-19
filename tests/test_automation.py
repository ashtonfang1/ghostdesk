"""Tests for scripts/automation_env.py logic. Runs on Linux without macOS."""

from __future__ import annotations

import contextlib
import io
import json
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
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


def make_app_bundle(directory: Path, name: str, binary: str | None = None) -> Path:
    app = directory / name
    exe_name = binary or (name[:-4] if name.lower().endswith(".app") else name)
    exe = app / "Contents" / "MacOS" / exe_name
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": exe_name}))
    return app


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


class TinyRecorderDetectionTests(unittest.TestCase):
    def test_macro_file_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "native.tinyrec").write_text("{}", encoding="utf-8")
            (root / "task.rec").write_bytes(b"dummy")
            (root / "text.trm").write_text("TINYRECORDER 1\n@0.000 MOVE 10 20\n", encoding="utf-8")
            (root / "text.txt").write_text("TINYRECORDER 1\n@0.000 MOVE 10 20\n", encoding="utf-8")
            (root / "bom.txt").write_text("\ufeffTINYRECORDER 1\n@0.000 MOVE 10 20\n", encoding="utf-8")
            (root / "notes.txt").write_text("ordinary notes\n", encoding="utf-8")
            (root / "saved.json").write_text(json.dumps({
                "version": 3, "name": "Demo", "createdAt": 0,
                "events": [{"kind": 5, "time": 0.0}],
            }), encoding="utf-8")
            (root / "plain.json").write_text(json.dumps({"events": [], "version": 1}), encoding="utf-8")
            self.assertEqual(ae.tinyrecorder_macro_kind(root / "native.tinyrec"), "native")
            self.assertEqual(ae.tinyrecorder_macro_kind(root / "task.rec"), "convert")
            self.assertEqual(ae.tinyrecorder_macro_kind(root / "text.trm"), "convert")
            self.assertEqual(ae.tinyrecorder_macro_kind(root / "text.txt"), "convert")
            self.assertIsNone(ae.tinyrecorder_macro_kind(root / "bom.txt"))
            self.assertIsNone(ae.tinyrecorder_macro_kind(root / "notes.txt"))
            self.assertEqual(ae.tinyrecorder_macro_kind(root / "saved.json"), "native")
            self.assertIsNone(ae.tinyrecorder_macro_kind(root / "plain.json"))
            self.assertIsNone(ae.tinyrecorder_macro_kind(root / "missing.tinyrec"))
            self.assertIsNone(ae.tinyrecorder_macro_kind(root))

    def test_play_commands(self):
        native = ae.tinyrecorder_play_command("macro/My Macro.tinyrec", "native", 1)
        self.assertIn("--play", native)
        self.assertIn("'./macro/My Macro.tinyrec'", native)
        self.assertNotIn("--convert", native)
        convert = ae.tinyrecorder_play_command("macro/demo.trm", "convert", 1)
        self.assertIn("--convert", convert)
        self.assertIn("--play", convert)
        self.assertIn('"$TMP/macro.tinyrec"', convert)
        self.assertIn("mktemp -d", convert)
        self.assertIn("Monitor 1", convert)
        download = ae.tinyrecorder_download_command()
        self.assertIn(ae.TINYRECORDER_DOWNLOAD_URL, download)
        self.assertIn(ae.TINYRECORDER_DOWNLOAD_SHA256, download)
        self.assertIn("shasum -a 256", download)
        self.assertIn('ditto "$APP" "$HOME/Applications/TinyRecorder.app"', download)
        install = ae.tinyrecorder_install_command()
        self.assertIn('APP="$GHOSTDESK_WORKSPACE/runtime/TinyRecorder.app"', install)
        self.assertIn('ditto "$APP" "$HOME/Applications/TinyRecorder.app"', install)
        preflight = ae.tinyrecorder_preflight_command(1)
        self.assertIn(ae.TINYRECORDER_MARK_PREFLIGHT, preflight)
        self.assertIn('"$TR" --play "$TMP"', preflight)
        self.assertIn(ae.TINYRECORDER_PREFLIGHT_MACRO, preflight)

    def test_parse_path_and_info(self):
        path = "/Users/ghostdesk1/Applications/TinyRecorder.app/Contents/MacOS/TinyRecorder"
        self.assertEqual(ae.parse_tinyrecorder_path(f"noise\nTINYRECORDER_APP={path}\n"), path)
        self.assertEqual(ae.parse_tinyrecorder_path("nothing"), "")
        info = ae.tinyrecorder_info(path, 1, "monitor", False)
        self.assertEqual(info["app_bundle"], "/Users/ghostdesk1/Applications/TinyRecorder.app")
        self.assertFalse(info["installed_now"])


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


    def test_start_tinyrecorder_installs_and_guides_permissions(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.disable_permissions("Accessibility (control apps)")
        self.update_state(grant_on_permissions_cmd=True)
        with mock.patch.object(ae, "find_host_tinyrecorder_app", return_value=(None, "")), \
                mock.patch.object(ae, "can_prompt", return_value=True), \
                mock.patch("builtins.input", return_value=""), \
                mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_main(["start", "--resolution", "1920x1080", "--tinyrecorder"])
        self.assertEqual(code, 0, out + err)
        self.assertIn("TinyRecorder installed from official release 1.9.0", out)
        self.assertIn("/Users/ghostdesk1/Applications/TinyRecorder.app", out)
        self.assertIn("Permissions PASS", out)
        self.assertIn("Click test PASS", out)
        self.assertIn("TinyRecorder is installed in Monitor 1", out)
        self.assertIn("automation run /path/to/your-macro.tinyrec", out)
        self.assertIn("TinyRecorder input check PASS", out)
        self.assertIn("TinyRecorder's input check passed", out)
        self.assertIn("Accessibility for /Users/ghostdesk1/Applications/TinyRecorder.app is not checked automatically", out)
        downloads = [c for c in self.called("exec") if "ghostdesk-tinyrecorder-download" in c["args"][-1]]
        self.assertEqual(len(downloads), 1)

    def test_start_tinyrecorder_guides_permissions_when_helpers_already_pass(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(tinyrecorder_installed=True)
        code, out, err = self.run_main(["start", "--resolution", "1920x1080", "--tinyrecorder", "--no-input"])
        self.assertEqual(code, 0, out + err)
        self.assertIn("TinyRecorder input check PASS", out)
        self.assertIn("Accessibility is not checked automatically", out)
        self.assertIn("/Users/ghostdesk1/Applications/TinyRecorder.app", out)
        self.assertIn("Helper permissions are granted, the click self-test passed, and TinyRecorder's input check passed.", out)
        self.assertEqual(self.called("permissions"), [])
        probes = [c for c in self.called("exec") if "ghostdesk-clickprobe" in c["args"][-1]]
        self.assertEqual(len(probes), 1)

    def test_start_tinyrecorder_input_monitoring_missing_stops_without_input(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(tinyrecorder_installed=True, tinyrecorder_input_monitoring=False)
        code, out, err = self.run_main(["start", "--tinyrecorder", "--no-input", "--json"])
        self.assertEqual(code, 1)
        result = json.loads(out)
        self.assertFalse(result["ok"])
        self.assertFalse(result["verified"])
        self.assertEqual(result["permissions"]["pending"], ["TinyRecorder Input Monitoring"])
        self.assertFalse(result["tinyrecorder"]["check"]["ok"])
        self.assertFalse(result["tinyrecorder"]["check"]["input_monitoring"])
        self.assertIsNone(result["click_test"])
        self.assertIn("TinyRecorder permissions are not ready", err)
        self.assertIn("/Users/ghostdesk1/Applications/TinyRecorder.app", err)
        self.assertIn("Accessibility", err)
        self.assertEqual(self.called("permissions"), [])
        self.assertEqual(self.called("hide"), [])

    def test_start_tinyrecorder_interactive_input_monitoring_retry_passes(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(tinyrecorder_installed=True)
        failures = [
            (False, "TinyRecorder: cannot monitor user input.", "TinyRecorder cannot monitor user input in Monitor 1."),
            (True, "", ""),
        ]
        with mock.patch.object(ae, "check_tinyrecorder_cli", side_effect=failures), \
                mock.patch.object(ae, "can_prompt", return_value=True), \
                mock.patch("builtins.input", return_value=""), \
                mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_main(["start", "--resolution", "1920x1080", "--tinyrecorder"])
        self.assertEqual(code, 0, out + err)
        self.assertIn("TinyRecorder permissions are not ready", out)
        self.assertIn("Add TinyRecorder to both lists", out)
        self.assertIn("TinyRecorder input check PASS", out)
        self.assertIn("Click test PASS", out)
        self.assertGreaterEqual(len(self.called("permissions")), 1)

    def test_start_tinyrecorder_macos_13_download_fails(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(monitor_macos_version="13.6")
        with mock.patch.object(ae, "find_host_tinyrecorder_app", return_value=(None, "")):
            code, out, err = self.run_main(["start", "--tinyrecorder", "--no-input", "--json"])
        self.assertEqual(code, 2)
        result = json.loads(out)
        self.assertFalse(result["ok"])
        self.assertIn("needs macOS 14 or later", result["error"])
        self.assertIn("13.6", result["error"])
        downloads = [c for c in self.called("exec") if "ghostdesk-tinyrecorder-download" in c["args"][-1]]
        self.assertEqual(downloads, [])
        self.assertEqual(self.called("permissions"), [])

    def test_start_tinyrec_macro_resolves_tinyrecorder_once(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(tinyrecorder_installed=True, exec_output="TR macro ran", exec_code=0)
        macro = self.root / "My Macro.tinyrec"
        macro.write_text(json.dumps({
            "version": 3, "name": "My Macro", "createdAt": 0,
            "events": [{"kind": 5, "time": 0.0}],
        }), encoding="utf-8")
        code, out, err = self.run_main(["start", "--macro", str(macro), "--no-input", "--json"])
        self.assertEqual(code, 0, err)
        looks = [c for c in self.called("exec") if "ghostdesk-tinyrecorder-look" in c["args"][-1]]
        self.assertEqual(len(looks), 1)
        result = json.loads(out)
        self.assertEqual(result["macro"]["runner"], "tinyrecorder")

    def test_start_with_tinyrec_macro_runs_unchanged(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(tinyrecorder_installed=True, exec_output="TR macro ran", exec_code=0)
        macro = self.root / "My Macro.tinyrec"
        macro.write_text(json.dumps({
            "version": 3, "name": "My Macro", "createdAt": 0,
            "events": [{"kind": 5, "time": 0.0}],
        }), encoding="utf-8")
        code, out, err = self.run_main(["start", "--macro", str(macro), "--json"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["ok"])
        self.assertTrue(result["tinyrecorder"])
        self.assertFalse(result["tinyrecorder"]["installed_now"])
        self.assertEqual(result["macro"]["runner"], "tinyrecorder")
        self.assertEqual(result["macro"]["format"], "native")
        self.assertIn("--play", result["macro"]["command"])
        self.assertIn("'./macro/My Macro.tinyrec'", result["macro"]["command"])
        self.assertNotIn("chmod", result["macro"]["command"])
        self.assertIn("TR macro ran", result["macro"]["output"])
        pushes = self.called("push")
        self.assertEqual(pushes[-1]["args"][1:], [str(macro), "macro/My Macro.tinyrec"])

    def test_start_tinyrecorder_install_failure_is_reported(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(tinyrecorder_download_fail=True)
        with mock.patch.object(ae, "find_host_tinyrecorder_app", return_value=(None, "")):
            code, out, err = self.run_main(["start", "--tinyrecorder", "--no-input", "--json"])
        self.assertEqual(code, 2)
        result = json.loads(out)
        self.assertFalse(result["ok"])
        self.assertIn("Could not install TinyRecorder", result["error"])
        self.assertEqual(self.called("permissions"), [])
        self.assertEqual(self.called("hide"), [])

    def test_start_autoclicker_installs_and_guides_accessibility(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        host_apps = self.root / "host-apps"
        host_apps.mkdir()
        app = make_app_bundle(host_apps, "AutoClicker.app", "AutoClicker")
        with mock.patch.object(ae, "host_app_dirs", return_value=[host_apps]), \
                mock.patch.object(ae, "can_prompt", return_value=True), \
                mock.patch("builtins.input", return_value=""), \
                mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_main(["start", "--resolution", "1920x1080", "--autoclicker"])
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"AutoClicker installed from host copy ({app})", out)
        self.assertIn("/Users/ghostdesk1/Applications/AutoClicker.app", out)
        self.assertIn("AutoClicker Accessibility is not checked automatically", out)
        self.assertIn("Accessibility -> /Users/ghostdesk1/Applications/AutoClicker.app", out)
        self.assertIn("Permissions PASS", out)
        self.assertIn("Click test PASS", out)
        self.assertIn("Helper permissions are granted, the click self-test passed, and AutoClicker's "
                      "Accessibility was confirmed by you.", out)
        self.assertIn("AutoClicker is ready in Monitor 1", out)
        self.assertIn("Open AutoClicker in the monitor: ghostdesk -m 1 autoclicker", out)
        self.assertEqual(len(self.called("hide")), 1)
        perms = self.called("permissions")
        self.assertEqual(len(perms), 1)
        self.assertEqual(perms[0]["args"], ["permissions", "accessibility"])
        pushes = self.called("push")
        self.assertEqual(len(pushes), 1)
        self.assertEqual(pushes[0]["args"][1:], [str(app), "runtime/AutoClicker.app"])
        installs = [c for c in self.called("exec") if "ghostdesk-autoclicker-install" in c["args"][-1]]
        self.assertEqual(len(installs), 1)

    def test_start_autoclicker_local_name_used_in_summary(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        host_apps = self.root / "host-apps"
        host_apps.mkdir()
        app = make_app_bundle(host_apps, "Auto Clicker for Mac.app", "Auto Clicker for Mac")
        custom_path = "/Users/ghostdesk1/Applications/Auto Clicker for Mac.app"
        self.update_state(autoclicker_install_path=custom_path)
        with mock.patch.object(ae, "host_app_dirs", return_value=[host_apps]), \
                mock.patch.object(ae, "can_prompt", return_value=True), \
                mock.patch("builtins.input", return_value=""), \
                mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_main(["start", "--resolution", "1920x1080", "--autoclicker"])
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"Auto Clicker for Mac installed from host copy ({app})", out)
        self.assertIn("and Auto Clicker for Mac's Accessibility was confirmed by you.", out)
        self.assertIn("Open Auto Clicker for Mac in the monitor: ghostdesk -m 1 autoclicker", out)
        self.assertNotIn("AutoClicker's Accessibility", out)
        self.assertIn("Grant any other permission Auto Clicker for Mac asks for inside the monitor", out)
        self.assertNotIn("Input Monitoring and Screen Recording are not required", out)

    def test_start_autoclicker_no_input_stops_before_click_test(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(autoclicker_installed=True)
        code, out, err = self.run_main(["start", "--autoclicker", "--no-input", "--json"])
        self.assertEqual(code, 1)
        result = json.loads(out)
        self.assertFalse(result["ok"])
        self.assertFalse(result["verified"])
        self.assertEqual(result["permissions"]["pending"], ["AutoClicker Accessibility"])
        self.assertFalse(result["autoclicker"]["check"]["ok"])
        self.assertEqual(result["autoclicker"]["check"]["accessibility"], "not checked automatically")
        self.assertIsNone(result["click_test"])
        self.assertIn("AutoClicker Accessibility is not checked automatically", err)
        self.assertIn("Accessibility -> /Users/ghostdesk1/Applications/AutoClicker.app", err)
        self.assertIn("Open its pane in the monitor: ghostdesk -m 1 permissions accessibility", err)
        self.assertEqual(self.called("permissions"), [])
        self.assertEqual(self.called("hide"), [])

    def test_start_autoclicker_check_present_when_helper_permissions_block(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.disable_permissions("Accessibility (control apps)")
        self.update_state(autoclicker_installed=True)
        code, out, err = self.run_main(["start", "--autoclicker", "--no-input", "--json"])
        self.assertEqual(code, 1)
        result = json.loads(out)
        self.assertFalse(result["ok"])
        self.assertIn("Accessibility (control apps)", result["permissions"]["pending"])
        self.assertIn("autoclicker", result)
        self.assertFalse(result["autoclicker"]["check"]["ok"])
        self.assertIn("not confirmed during setup", result["autoclicker"]["check"]["message"])
        self.assertIsNone(result["click_test"])
        self.assertEqual(self.called("permissions"), [])
        self.assertEqual(self.called("hide"), [])

    def test_start_autoclicker_local_bundle_and_skip(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        app = self.root / "CustomClicker.app"
        exe = app / "Contents" / "MacOS" / "CustomClicker"
        exe.parent.mkdir(parents=True)
        exe.write_text("#!/bin/sh\n", encoding="utf-8")
        exe.chmod(0o755)
        custom_path = "/Users/ghostdesk1/Applications/CustomClicker.app"
        self.update_state(autoclicker_install_path=custom_path)
        with mock.patch.object(ae, "can_prompt", return_value=True), \
                mock.patch("builtins.input", return_value="s"), \
                mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_main(["start", "--autoclicker", "--autoclicker-app", str(app), "--json"])
        self.assertEqual(code, 1)
        result = json.loads(out)
        self.assertFalse(result["verified"])
        self.assertEqual(result["permissions"]["pending"], ["CustomClicker Accessibility"])
        self.assertTrue(result["permissions"]["skipped"])
        self.assertTrue(result["autoclicker"]["check"]["skipped"])
        self.assertEqual(result["autoclicker"]["app_bundle"], custom_path)
        self.assertIsNone(result["click_test"])
        pushes = self.called("push")
        self.assertEqual(pushes[0]["args"][1:], [str(app), "runtime/CustomClicker.app"])
        installs = [c for c in self.called("exec") if "ghostdesk-autoclicker-install" in c["args"][-1]]
        self.assertEqual(len(installs), 1)
        self.assertEqual(self.called("hide"), [])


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


    def make_tinyrec_macro(self, name: str = "Demo.tinyrec", kind: str = "native") -> Path:
        path = self.root / name
        if kind == "native":
            path.write_text(json.dumps({
                "version": 3, "name": "Demo", "createdAt": 0,
                "events": [{"kind": 5, "time": 0.0}],
            }), encoding="utf-8")
        elif kind == "trm":
            path.write_text("TINYRECORDER 1\n@0.000 MOVE 10 20\n", encoding="utf-8")
        else:
            path.write_bytes(b"dummy")
        return path

    def test_run_tinyrecorder_native_macro(self):
        self.make_monitor(1, online=True)
        self.update_state(tinyrecorder_installed=True, exec_output="TR says hi", exec_code=0)
        macro = self.make_tinyrec_macro()
        code, out, err = self.run_run(["--json", str(macro)])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["ok"])
        self.assertEqual(result["runner"], "tinyrecorder")
        self.assertEqual(result["format"], "native")
        self.assertEqual(result["workspace_path"], "macro/Demo.tinyrec")
        self.assertIn("--play", result["command"])
        self.assertIn("./macro/Demo.tinyrec", result["command"])
        self.assertNotIn("--convert", result["command"])
        self.assertFalse(result["tinyrecorder"]["installed_now"])
        pushes = self.called("push")
        self.assertEqual(pushes[-1]["args"][1:], [str(macro), "macro/Demo.tinyrec"])
        self.assertEqual(self.called("exec")[-1]["args"][-1], result["command"])

    def test_run_tinyrecorder_trm_converts_first(self):
        self.make_monitor(1, online=True)
        self.update_state(tinyrecorder_installed=True, exec_output="converted", exec_code=0)
        macro = self.make_tinyrec_macro("Demo.trm", "trm")
        code, out, err = self.run_run(["--json", str(macro)])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["runner"], "tinyrecorder")
        self.assertEqual(result["format"], "convert")
        self.assertIn("--convert", result["command"])
        self.assertIn("--play", result["command"])
        self.assertIn('"$TMP/macro.tinyrec"', result["command"])

    def test_run_tinyrecorder_background_macro(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(tinyrecorder_installed=True)
        macro = self.make_tinyrec_macro()
        code, out, err = self.run_run(["--background", "--json", str(macro)])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["ok"])
        self.assertEqual(result["mode"], "background")
        self.assertEqual(result["job"], "macro")
        self.assertEqual(result["runner"], "tinyrecorder")
        self.assertIn("--play", result["command"])
        starts = self.called("start")
        self.assertEqual(starts[-1]["args"][:3], ["start", "--job", "macro"])
        self.assertIn("ghostdesk-tinyrecorder-look", " ".join(
            c["args"][-1] for c in self.called("exec") if c["args"][0] == "exec"))

    def test_run_tinyrecorder_missing_host_app_fails(self):
        self.make_monitor(1, online=True)
        macro = self.make_tinyrec_macro()
        code, out, err = self.run_run(["--json", "--tinyrecorder-app", "/missing/TinyRecorder.app", str(macro)])
        self.assertEqual(code, 2)
        result = json.loads(out)
        self.assertIn("TinyRecorder app not found", result["error"])
        self.assertEqual(self.called("push"), [])

    def test_run_tinyrecorder_rejects_extra_args(self):
        self.make_monitor(1, online=True)
        self.update_state(tinyrecorder_installed=True)
        macro = self.make_tinyrec_macro()
        code, out, err = self.run_run(["--json", str(macro), "--", "--flag"])
        self.assertEqual(code, 2)
        result = json.loads(out)
        self.assertIn("does not accept extra arguments", result["error"])
        self.assertEqual(self.called("push"), [])
        self.assertEqual(self.called("exec"), [])

    def test_run_tinyrecorder_downloads_when_missing(self):
        self.make_monitor(1, online=True)
        macro = self.make_tinyrec_macro()
        with mock.patch.object(ae, "find_host_tinyrecorder_app", return_value=(None, "")):
            code, out, err = self.run_run(["--json", str(macro)])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["tinyrecorder"]["installed_now"])
        self.assertIn("official release", result["tinyrecorder"]["source"])
        downloads = [c for c in self.called("exec") if "ghostdesk-tinyrecorder-download" in c["args"][-1]]
        self.assertEqual(len(downloads), 1)

    def test_run_tinyrecorder_copies_host_app(self):
        self.make_monitor(1, online=True)
        app = self.root / "TinyRecorder.app"
        binary = app / "Contents" / "MacOS" / "TinyRecorder"
        binary.parent.mkdir(parents=True)
        binary.write_text("#!/bin/sh\n", encoding="utf-8")
        binary.chmod(0o755)
        macro = self.make_tinyrec_macro()
        code, out, err = self.run_run(["--json", "--tinyrecorder-app", str(app), str(macro)])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["tinyrecorder"]["installed_now"])
        self.assertIn("host copy", result["tinyrecorder"]["source"])
        pushes = self.called("push")
        self.assertEqual(pushes[0]["args"][1:], [str(app), "runtime/TinyRecorder.app"])
        installs = [c for c in self.called("exec") if "ghostdesk-tinyrecorder-install" in c["args"][-1]]
        self.assertEqual(len(installs), 1)

    def test_run_tinyrecorder_install_failure(self):
        self.make_monitor(1, online=True)
        self.update_state(tinyrecorder_download_fail=True)
        macro = self.make_tinyrec_macro()
        with mock.patch.object(ae, "find_host_tinyrecorder_app", return_value=(None, "")):
            code, out, err = self.run_run(["--json", str(macro)])
        self.assertEqual(code, 2)
        result = json.loads(out)
        self.assertIn("Could not install TinyRecorder", result["error"])
        self.assertEqual(self.called("push"), [])

    def test_run_tinyrecorder_permission_error_adds_hints(self):
        self.make_monitor(1, online=True)
        self.update_state(
            tinyrecorder_installed=True, exec_code=1,
            exec_output="TinyRecorder: cannot monitor user input. Enable Input Monitoring in System Settings before playing.",
        )
        macro = self.make_tinyrec_macro()
        code, out, err = self.run_run(["--json", str(macro)])
        self.assertEqual(code, 1)
        result = json.loads(out)
        self.assertFalse(result["ok"])
        hints = " ".join(result.get("hints") or [])
        self.assertIn("Input Monitoring", hints)
        self.assertIn("TinyRecorder", hints)
        self.assertIn("ghostdesk -m 1 permissions input", hints)

    def test_run_tinyrecorder_command_executes_in_workspace(self):
        self.make_monitor(1, online=True)
        self.update_state(tinyrecorder_installed=True)
        macro = self.make_tinyrec_macro()
        code, out, err = self.run_run(["--json", str(macro)])
        result = json.loads(out)
        workspace = self.global_dir / "monitors" / "m1" / "workspace"
        fake_home = self.root / "home"
        fake_app = fake_home / "Applications" / "TinyRecorder.app" / "Contents" / "MacOS" / "TinyRecorder"
        fake_app.parent.mkdir(parents=True)
        fake_app.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = \"--play\" ]; then echo \"PLAYED $2\"; exit 0; fi\n"
            "exit 3\n",
            encoding="utf-8",
        )
        fake_app.chmod(0o755)
        env = os.environ.copy()
        env["HOME"] = str(fake_home)
        local = subprocess.run(["/bin/sh", "-c", result["command"]], cwd=workspace,
                               capture_output=True, text=True, env=env)
        self.assertEqual(local.returncode, 0, local.stderr)
        self.assertIn("PLAYED ./macro/Demo.tinyrec", local.stdout)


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


class AutoclickerCommandTests(FakeCliCase):
    def setUp(self):
        super().setUp()
        self.host_system = self.root / "host-system-apps"
        self.host_user = self.root / "host-user-apps"
        self.host_system.mkdir()
        self.host_user.mkdir()
        self._host_patch = mock.patch.object(ae, "host_app_dirs",
                                             side_effect=lambda: [self.host_system, self.host_user])
        self._host_patch.start()

    def tearDown(self):
        self._host_patch.stop()
        super().tearDown()

    def run_autoclicker(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ae.main(["autoclicker"] + self.hidden_args() + list(argv))
        return code, out.getvalue(), err.getvalue()

    def make_app(self, name: str = "AutoClicker.app", binary: str = "AutoClicker") -> Path:
        return make_app_bundle(self.root, name, binary)

    def test_autoclicker_missing_local_app_fails_with_guidance(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "--json"])
        self.assertEqual(code, 2)
        result = json.loads(out)
        self.assertFalse(result["ok"])
        self.assertIn("AutoClicker app not found", result["error"])
        self.assertIn("/Applications", result["error"])
        self.assertIn("~/Applications", result["error"])
        self.assertIn("--autoclicker-app", result["error"])
        self.assertEqual(self.called("push"), [])
        self.assertEqual(self.called("permissions"), [])
        self.assertEqual(self.called("view"), [])

    def test_autoclicker_missing_app_lists_clicker_candidates(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        make_app_bundle(self.host_system, "iClicker.app", "iClicker")
        code, out, err = self.run_autoclicker(["--monitor", "1", "--json"])
        self.assertEqual(code, 2)
        error = json.loads(out)["error"]
        self.assertIn("Local apps with 'click' in the name: iClicker", error)
        self.assertIn('autoclicker "iClicker"', error)
        self.update_state(autoclicker_install_path="/Users/ghostdesk1/Applications/iClicker.app")
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "--json", "iClicker"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["installed_now"])
        self.assertEqual(result["autoclicker"]["app_name"], "iClicker")
        self.assertEqual(result["launched"], "/Users/ghostdesk1/Applications/iClicker.app")

    def test_autoclicker_other_app_named_auto_clicker_gets_generic_guidance(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        make_app_bundle(self.host_system, "Auto Clicker.app", "Auto Clicker")
        self.update_state(autoclicker_install_path="/Users/ghostdesk1/Applications/Auto Clicker.app")
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1"])
        self.assertEqual(code, 0, err)
        self.assertIn("Grant any other permission Auto Clicker asks for inside the monitor", out)
        self.assertNotIn("not required", out)
        self.assertNotIn("Option+Command+S", out)
        self.assertIn("with its own buttons or shortcuts", out)

    def test_autoclicker_text_guide_mentions_path_and_shortcuts(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(autoclicker_installed=True)
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1"])
        self.assertEqual(code, 0, err)
        self.assertIn("Using AutoClicker already in Monitor 1: /Users/ghostdesk1/Applications/AutoClicker.app", out)
        self.assertIn("Launched /Users/ghostdesk1/Applications/AutoClicker.app inside Monitor 1", out)
        self.assertIn("Accessibility -> /Users/ghostdesk1/Applications/AutoClicker.app", out)
        self.assertIn("Input Monitoring and Screen Recording are not required for AutoClicker", out)
        self.assertIn("Option+Command+S and Option+Command+X", out)
        self.assertIn("host cursor stays untouched", out)

    def test_autoclicker_custom_app_name_does_not_install(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "--json", "AutoClicker for Mac"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertFalse(result["installed_now"])
        self.assertEqual(result["launched"], "AutoClicker for Mac")
        self.assertEqual(result["autoclicker"]["source"], "installed app")
        self.assertEqual(result["permission_panes"], ["accessibility"])
        self.assertEqual(self.load_state()["opened_app"], "AutoClicker for Mac")
        execs = self.called("exec")
        self.assertEqual(len(execs), 1)
        self.assertEqual(execs[0]["args"][-1], "open -a 'AutoClicker for Mac'")
        self.assertEqual(self.called("push"), [])

    def test_autoclicker_explicit_path_replaces_same_named_monitor_app(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        app = self.make_app()
        self.update_state(autoclicker_installed=True)
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "--json", "--autoclicker-app", str(app)])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["installed_now"])
        self.assertIn("host copy", result["autoclicker"]["source"])
        pushes = self.called("push")
        self.assertEqual(len(pushes), 1)
        self.assertEqual(pushes[0]["args"][1:], [str(app), "runtime/AutoClicker.app"])
        installs = [c for c in self.called("exec") if "ghostdesk-autoclicker-install" in c["args"][-1]]
        self.assertEqual(len(installs), 1)
        looks = [c for c in self.called("exec") if "ghostdesk-autoclicker-look" in c["args"][-1]]
        self.assertEqual(looks, [])

    def test_autoclicker_default_name_uses_default_app(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(autoclicker_installed=True)
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "--json", "AutoClicker"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertFalse(result["installed_now"])
        self.assertEqual(result["launched"], "/Users/ghostdesk1/Applications/AutoClicker.app")
        self.assertEqual(result["autoclicker"]["source"], "monitor")
        looks = [c for c in self.called("exec") if "ghostdesk-autoclicker-look" in c["args"][-1]]
        self.assertEqual(len(looks), 1)

    def test_autoclicker_copies_local_app_bundle(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        app = self.make_app("CustomClicker.app", "CustomClicker")
        custom_path = "/Users/ghostdesk1/Applications/CustomClicker.app"
        self.update_state(autoclicker_install_path=custom_path)
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "--json", "--autoclicker-app", str(app)])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["installed_now"])
        self.assertIn("host copy", result["autoclicker"]["source"])
        self.assertEqual(result["launched"], custom_path)
        pushes = self.called("push")
        self.assertEqual(pushes[0]["args"][1:], [str(app), "runtime/CustomClicker.app"])
        installs = [c for c in self.called("exec") if "ghostdesk-autoclicker-install" in c["args"][-1]]
        self.assertEqual(len(installs), 1)
        self.assertEqual(self.load_state()["opened_app"], custom_path)

    def test_autoclicker_reuses_installed_app(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(autoclicker_installed=True)
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "--json"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertFalse(result["installed_now"])
        self.assertEqual(result["autoclicker"]["source"], "monitor")
        looks = [c for c in self.called("exec") if "ghostdesk-autoclicker-look" in c["args"][-1]]
        self.assertEqual(len(looks), 1)
        installs = [c for c in self.called("exec") if "ghostdesk-autoclicker-install" in c["args"][-1]]
        self.assertEqual(installs, [])

    def test_autoclicker_finds_local_host_app_by_name(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        app = make_app_bundle(self.host_system, "Auto Clicker for Mac.app", "Auto Clicker for Mac")
        custom_path = "/Users/ghostdesk1/Applications/Auto Clicker for Mac.app"
        self.update_state(autoclicker_install_path=custom_path)
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "--json"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["installed_now"])
        self.assertEqual(result["launched"], custom_path)
        self.assertEqual(result["autoclicker"]["app_name"], "Auto Clicker for Mac")
        self.assertEqual(result["autoclicker"]["source"], f"host copy ({app})")
        pushes = self.called("push")
        self.assertEqual(pushes[0]["args"][1:], [str(app), "runtime/Auto Clicker for Mac.app"])
        installs = [c for c in self.called("exec") if "ghostdesk-autoclicker-install" in c["args"][-1]]
        self.assertEqual(len(installs), 1)

    def test_autoclicker_prefers_exact_autoclicker_app_in_local_applications(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        make_app_bundle(self.host_user, "Auto Clicker for Mac.app", "Auto Clicker for Mac")
        exact = make_app_bundle(self.host_system, "AutoClicker.app", "AutoClicker")
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "--json"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["autoclicker"]["source"], f"host copy ({exact})")
        self.assertEqual(result["launched"], "/Users/ghostdesk1/Applications/AutoClicker.app")

    def test_autoclicker_uses_user_applications_folder(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        app = make_app_bundle(self.host_user, "Fast AutoClicker.app", "FastAutoClicker")
        custom_path = "/Users/ghostdesk1/Applications/Fast AutoClicker.app"
        self.update_state(autoclicker_install_path=custom_path)
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "--json"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertEqual(result["autoclicker"]["source"], f"host copy ({app})")
        self.assertEqual(result["launched"], custom_path)
        self.assertEqual(result["autoclicker"]["app_name"], "Fast AutoClicker")

    def test_autoclicker_named_app_copies_local_bundle(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        app = make_app_bundle(self.host_user, "AutoClicker for Mac.app", "AutoClicker for Mac")
        custom_path = "/Users/ghostdesk1/Applications/AutoClicker for Mac.app"
        self.update_state(autoclicker_install_path=custom_path)
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "--json", "AutoClicker for Mac"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["installed_now"])
        self.assertEqual(result["launched"], custom_path)
        self.assertEqual(result["autoclicker"]["source"], f"host copy ({app})")
        self.assertEqual(self.load_state()["opened_app"], custom_path)

    def test_autoclicker_copy_and_argument_failures(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        app = self.make_app()
        self.update_state(autoclicker_install_fail=True)
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "--json", "--autoclicker-app", str(app)])
        self.assertEqual(code, 2)
        self.assertIn("Could not install AutoClicker.app", json.loads(out)["error"])
        self.assertEqual(self.called("permissions"), [])
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "--json", "--autoclicker-app", "/missing/Clicker.app"])
        self.assertEqual(code, 2)
        self.assertIn("AutoClicker app not found", json.loads(out)["error"])
        broken = self.root / "Broken.app"
        broken.mkdir()
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "--json", "--autoclicker-app", str(broken)])
        self.assertEqual(code, 2)
        self.assertIn("AutoClicker app not found", json.loads(out)["error"])
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "--json", "AutoClicker for Mac",
                                                   "--autoclicker-app", str(app)])
        self.assertEqual(code, 2)
        self.assertIn("not both", json.loads(out)["error"])

    def test_autoclicker_launch_failure_reports_error(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(autoclicker_installed=True, open_app_fail=True,
                          open_app_fail_message="The application cannot be opened.")
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "--json"])
        self.assertEqual(code, 1)
        result = json.loads(out)
        self.assertFalse(result["ok"])
        self.assertIn("cannot be opened", result["open_error"])
        self.assertEqual(result["permission_panes"], ["accessibility"])
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_autoclicker(["--monitor", "1", "AutoClicker for Mac"])
        self.assertEqual(code, 1)
        self.assertIn("Could not launch AutoClicker for Mac", out)
        self.assertIn("--autoclicker-app /path/to/App.app", out)
        self.assertIn("/Applications or ~/Applications", out)
        self.assertNotIn("AutoClicker for Mac.app", out)
        self.assertIn("Open the viewer yourself", out)

    def test_autoclicker_offline_and_help(self):
        self.make_monitor(1, online=False)
        code, out, err = self.run_autoclicker(["--monitor", "1", "--json"])
        self.assertEqual(code, 2)
        self.assertIn("offline", json.loads(out)["error"])
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            with self.assertRaises(SystemExit) as ctx:
                ae.main(["autoclicker", "--help"])
        self.assertEqual(ctx.exception.code, 0)
        text = out.getvalue()
        self.assertIn("usage: ghostdesk [-m <ID>] autoclicker", text)
        self.assertIn("--autoclicker-app", text)
        self.assertIn("Applications folders", text)
        self.assertIn("/Applications or ~/Applications", text)

    def test_autoclicker_commands_and_bundle_helpers(self):
        look = ae.autoclicker_look_command()
        self.assertIn("ghostdesk-autoclicker-look", look)
        self.assertIn("AutoClicker.app", look)
        self.assertIn("Contents/MacOS/AutoClicker", look)
        install = ae.autoclicker_install_command()
        self.assertIn("ghostdesk-autoclicker-install", install)
        self.assertIn("ditto \"$APP\"", install)
        self.assertIn("xattr -dr com.apple.quarantine", install)
        self.assertIn("chmod +x", install)
        app = self.make_app("My Clicker.app", "ClickerBin")
        self.assertEqual(ae.app_bundle_binary(app), "Contents/MacOS/ClickerBin")
        self.assertTrue(ae.autoclicker_app_ok(app))
        self.assertFalse(ae.autoclicker_app_ok(self.root / "Nope.app"))
        for name in ("AutoClicker.app", "Auto Clicker.app", "Auto-Clicker.app", "AutoClicker for Mac.app",
                     "Fast AutoClicker.app", "Auto Mouse Clicker.app", "Mouse Clicker.app", "Fast Clicker.app"):
            self.assertTrue(ae.autoclicker_name_matches(name), name)
        for name in ("TinyRecorder.app", "Calculator.app", "Clicker.app", "iClicker.app", "Presentation Clicker.app"):
            self.assertFalse(ae.autoclicker_name_matches(name), name)
        self.assertTrue(ae.autoclicker_is_default_auto_clicker(
            {"app_bundle": "/Applications/AutoClicker.app", "app_name": "AutoClicker"}))
        self.assertFalse(ae.autoclicker_is_default_auto_clicker(
            {"app_bundle": "/Applications/Auto Clicker.app", "app_name": "Auto Clicker"}))
        dirs = [self.host_system, self.host_user]
        local = make_app_bundle(self.host_user, "Auto Clicker for Mac.app", "Auto Clicker for Mac")
        self.assertEqual(ae.find_host_autoclicker_app(None, dirs), (local, ""))
        self.assertEqual(ae.find_host_app_by_name("Auto Clicker for Mac", dirs), local)
        self.assertEqual(ae.find_host_app_by_name("Auto Clicker", dirs), local)
        exact = make_app_bundle(self.host_system, "AutoClicker.app", "AutoClicker")
        self.assertEqual(ae.find_host_autoclicker_app(None, dirs), (exact, ""))
        self.assertEqual(ae.find_host_app_by_name("AutoClicker", dirs), exact)
        self.assertEqual(ae.find_host_app_by_name("AutoClicker.app", dirs), exact)
        self.assertIsNone(ae.find_host_app_by_name("TinyRecorder", dirs))
        missing, error = ae.find_host_autoclicker_app("Nope App", dirs)
        self.assertIsNone(missing)
        self.assertIn("not found", error)
        missing, error = ae.find_host_autoclicker_app(str(self.root / "Nope.app"), dirs)
        self.assertIsNone(missing)
        self.assertIn("AutoClicker app not found", error)
        help_lines = ae.autoclicker_permission_help(
            2, {"app_bundle": "/Applications/My Clicker.app", "app_name": "My Clicker"})
        joined = "\n".join(help_lines)
        self.assertIn("/Applications/My Clicker.app", joined)
        self.assertIn("Grant any other permission My Clicker asks for inside the monitor", joined)
        self.assertNotIn("not required", joined)
        default_help = "\n".join(ae.autoclicker_permission_help(
            2, {"app_bundle": "/Applications/AutoClicker.app", "app_name": "AutoClicker"}))
        self.assertIn("Input Monitoring and Screen Recording are not required for AutoClicker", default_help)
        parsed = ae.build_parser().parse_args(
            ["start", "--autoclicker", "--autoclicker-app", "/Applications/My Clicker.app"])
        self.assertTrue(parsed.autoclicker)
        self.assertEqual(parsed.autoclicker_app, "/Applications/My Clicker.app")
        perm = ae.permission_help_text(parsed, 1, autoclicker_app="/Applications/My Clicker.app")
        self.assertIn("My Clicker", perm)
        self.assertIn("/Applications/My Clicker.app", perm)
        self.assertIn("Grant any other permission", perm)
        default_perm = ae.permission_help_text(parsed, 1, autoclicker_app="/Applications/AutoClicker.app")
        self.assertIn("not needed for AutoClicker", default_perm)

    @unittest.skipUnless(shutil.which("zsh"), "zsh is not installed here")
    def test_autoclicker_commands_pass_zsh_syntax(self):
        zsh = shutil.which("zsh")
        commands = [
            ae.autoclicker_look_command(),
            ae.autoclicker_look_command("My Clicker.app", "Contents/MacOS/My Clicker"),
            ae.autoclicker_install_command(),
            ae.autoclicker_install_command("My Clicker.app", "Contents/MacOS/My Clicker"),
        ]
        for cmd in commands:
            proc = subprocess.run([zsh, "-n", "-c", cmd], capture_output=True, text=True, timeout=10)
            self.assertEqual(proc.returncode, 0, proc.stderr + "\n" + cmd)


class TinyRecorderCommandTests(FakeCliCase):
    def run_tinyrecorder(self, argv: list[str]) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = ae.main(["tinyrecorder"] + self.hidden_args() + list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_tinyrecorder_command_installs_launches_and_opens_panes(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        with mock.patch.object(ae, "find_host_tinyrecorder_app", return_value=(None, "")), \
                mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_tinyrecorder(["--monitor", "1", "--json"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertTrue(result["ok"])
        self.assertTrue(result["installed_now"])
        self.assertEqual(result["launched"], "/Users/ghostdesk1/Applications/TinyRecorder.app")
        self.assertTrue(result["viewer_opened"])
        self.assertEqual(result["permission_panes"], ["accessibility", "input"])
        self.assertEqual(self.load_state()["opened_app"], "/Users/ghostdesk1/Applications/TinyRecorder.app")
        self.assertEqual(len(self.called("view")), 1)
        perms = self.called("permissions")
        self.assertEqual([c["args"][1] for c in perms], ["accessibility", "input"])

    def test_tinyrecorder_command_custom_app_does_not_install(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_tinyrecorder(["--monitor", "1", "--json", "TinyTask"])
        self.assertEqual(code, 0, err)
        result = json.loads(out)
        self.assertFalse(result["installed_now"])
        self.assertEqual(result["launched"], "TinyTask")
        self.assertEqual(self.load_state()["opened_app"], "TinyTask")
        execs = self.called("exec")
        self.assertEqual(len(execs), 1)
        self.assertEqual(execs[0]["args"][-1], "open -a TinyTask")

    def test_tinyrecorder_command_launch_failure_reports_error(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(tinyrecorder_installed=True, open_app_fail=True,
                          open_app_fail_message="The application cannot be opened.")
        with mock.patch.object(ae.time, "sleep", return_value=None):
            code, out, err = self.run_tinyrecorder(["--monitor", "1", "--json"])
        self.assertEqual(code, 1)
        result = json.loads(out)
        self.assertFalse(result["ok"])
        self.assertIn("cannot be opened", result["open_error"])
        self.assertEqual(result["permission_panes"], ["accessibility", "input"])
        code, out, err = self.run_tinyrecorder(["--monitor", "1"])
        self.assertEqual(code, 1)
        self.assertIn("Could not launch", out)
        self.assertIn("quit it first", out)

    def test_tinyrecorder_command_offline_fails(self):
        self.make_monitor(1, online=False)
        code, out, err = self.run_tinyrecorder(["--monitor", "1", "--json"])
        self.assertEqual(code, 2)
        result = json.loads(out)
        self.assertIn("offline", result["error"])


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
        self.assertIn("--tinyrecorder", help_proc.stdout)
        self.assertIn("--autoclicker", help_proc.stdout)

    def test_wrapper_autoclicker_passes_monitor_and_app(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        self.update_state(autoclicker_installed=True)
        proc = self.run_wrapper(["-m", "1", "autoclicker", "AutoClicker for Mac"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Launched AutoClicker for Mac inside Monitor 1", proc.stdout)
        self.assertIn("Accessibility", proc.stdout)
        self.assertEqual(self.load_state()["opened_app"], "AutoClicker for Mac")
        perms = self.called("permissions")
        self.assertEqual(perms[-1]["args"], ["permissions", "accessibility"])

    def test_wrapper_tinyrecorder_passes_monitor_and_app(self):
        self.make_monitor(1, online=True, viewer="HIDDEN")
        with mock.patch.object(ae.time, "sleep", return_value=None):
            proc = self.run_wrapper(["-m", "1", "tinyrecorder", "TinyTask"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Launched TinyTask inside Monitor 1", proc.stdout)
        self.assertEqual(self.load_state()["opened_app"], "TinyTask")
        execs = self.called("exec")
        self.assertTrue(any(c["args"][-1] == "open -a TinyTask" for c in execs))


if __name__ == "__main__":
    unittest.main()
