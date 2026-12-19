#!/usr/bin/env python3
"""Fake `ghostdesk` CLI used by tests/test_automation.py.

State lives in $GHOSTDESK_GLOBAL_DIR/fake_state.json. Every call is appended
to $GHOSTDESK_GLOBAL_DIR/fake_calls.log as one JSON line. It simulates only the
commands that scripts/automation_env.py runs, so tests can exercise the flow on
Linux without macOS.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
import time
from pathlib import Path

DEFAULT_STATE = {
    "monitors": [],
    "online": {},
    "booted": {},
    "polls_since_boot": {},
    "online_after_boot_polls": 0,
    "boot_soft_exit": False,
    "boot_hard_fail": "",
    "boot_delay": 0.0,
    "viewer": "CLOSED",
    "display_pass": True,
    "permissions": {
        "Accessibility (control apps)": True,
        "Post events (synthetic mouse and keyboard)": True,
        "Input Monitoring (listen for input)": True,
        "Screen Recording (screenshots and video)": True,
    },
    "grant_on_permissions_cmd": False,
    "click_pass": True,
    "click_fail_first": 0,
    "click_calls": 0,
    "click_fail_message": "Post Event permission is not granted inside this GhostDesk monitor.",
    "exec_output": "macro ran",
    "exec_code": 0,
    "job_start_fail": False,
    "create_fail": False,
    "password_reset_fail": False,
    "tinyrecorder_installed": False,
    "tinyrecorder_download_fail": False,
    "tinyrecorder_install_fail": False,
    "tinyrecorder_app_path": "",
    "tinyrecorder_input_monitoring": True,
    "autoclicker_installed": False,
    "autoclicker_install_fail": False,
    "autoclicker_app_path": "",
    "autoclicker_install_path": "",
    "monitor_macos_version": "15.0",
    "open_app_fail": False,
    "open_app_fail_message": "",
    "opened_app": "",
}


def write_monitor(gdir: Path, mid: int, name: str, width: int, height: int, password: str = "") -> None:
    mdir = gdir / "monitors" / f"m{mid}"
    for sub in ("workspace", "jobs", "queue"):
        (mdir / sub).mkdir(parents=True, exist_ok=True)
    (mdir / "monitor.env").write_text(
        f'MONITOR_ID="{mid}"\nNAME="{name}"\nLABEL="{name}"\nBG_USER="ghostdesk{mid}"\n'
        f'TUNNEL_PORT="{5900 + mid}"\nPROFILE="standard"\n',
        encoding="utf-8",
    )
    (mdir / "display.env").write_text(
        f"VD_WIDTH={width}\nVD_HEIGHT={height}\nVD_REFRESH=30\nVD_HIDPI=0\n", encoding="utf-8"
    )
    (mdir / "display_state").write_text("STOPPED\n", encoding="utf-8")
    if password:
        (mdir / "login_password").write_text(password + "\n", encoding="utf-8")


def main() -> int:
    gdir_raw = os.environ.get("GHOSTDESK_GLOBAL_DIR")
    if not gdir_raw:
        print("fake ghostdesk: GHOSTDESK_GLOBAL_DIR is not set", file=sys.stderr)
        return 3
    gdir = Path(gdir_raw)
    state_path = gdir / "fake_state.json"
    state = dict(DEFAULT_STATE)
    if state_path.is_file():
        state.update(json.loads(state_path.read_text(encoding="utf-8")))

    def save() -> None:
        gdir.mkdir(parents=True, exist_ok=True)
        state_path.write_text(json.dumps(state), encoding="utf-8")

    args = sys.argv[1:]
    mon = None
    if len(args) >= 2 and args[0] in ("-m", "--monitor"):
        mon = int(args[1])
        args = args[2:]
    with open(gdir / "fake_calls.log", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"monitor": mon, "args": args}) + "\n")
    if not args:
        print("fake ghostdesk: no command", file=sys.stderr)
        return 3
    cmd, rest = args[0], args[1:]

    if cmd == "monitor" and rest and rest[0] == "create":
        if state.get("create_fail"):
            print("RAM gate refused: not enough safe RAM for a new monitor.")
            return 1
        opts = rest[1:]
        name = "Monitor 1"
        res = "1920x1080"
        i = 0
        while i < len(opts):
            if opts[i] == "--name" and i + 1 < len(opts):
                name = opts[i + 1]
                i += 2
            elif opts[i] == "--resolution" and i + 1 < len(opts):
                res = opts[i + 1]
                i += 2
            else:
                i += 1
        width, height = (int(v) for v in res.split("x", 1))
        new_id = max(state["monitors"] or [0]) + 1
        password = "FakeCreatedPw1" if "--random-password" in opts else ""
        state["monitors"] = sorted(set(state["monitors"] + [new_id]))
        state["online"][str(new_id)] = False
        write_monitor(gdir, new_id, name, width, height, password)
        save()
        print(f"Created Monitor {new_id}: '{name}'")
        print(f"  Login:       user 'ghostdesk{new_id}', password: {password or 'not set'}")
        return 0

    if cmd == "monitor" and rest and rest[0] == "password":
        if len(rest) < 2 or "--random" not in rest:
            print("fake ghostdesk: unsupported monitor password call", file=sys.stderr)
            return 3
        target = int(rest[1])
        if state.get("password_reset_fail"):
            print(f"Could not reset the password for 'ghostdesk{target}'.", file=sys.stderr)
            return 1
        password = "FakeResetPw2"
        mdir = gdir / "monitors" / f"m{target}"
        (mdir / "login_password").write_text(password + "\n", encoding="utf-8")
        save()
        print(f"Reset password for 'ghostdesk{target}' (Monitor {target}): {password}")
        print(f"Saved in {mdir / 'login_password'} (mode 600).")
        return 0

    if mon is None:
        print("fake ghostdesk: expected -m <ID>", file=sys.stderr)
        return 3
    mon_s = str(mon)

    if cmd == "status":
        if state["booted"].get(mon_s):
            polls = int(state["polls_since_boot"].get(mon_s, 0)) + 1
            state["polls_since_boot"][mon_s] = polls
            if polls > int(state.get("online_after_boot_polls", 0)):
                state["online"][mon_s] = True
            save()
        online = bool(state["online"].get(mon_s))
        print(json.dumps({"id": mon, "online": online, "viewer": state.get("viewer", "CLOSED")}))
        return 0

    if cmd == "boot":
        hard = state.get("boot_hard_fail") or ""
        if hard:
            state["booted"][mon_s] = False
            state["viewer"] = "CLOSED"
            save()
            print(hard)
            return 1
        if float(state.get("boot_delay") or 0.0) > 0:
            time.sleep(float(state["boot_delay"]))
        state["booted"][mon_s] = True
        state["polls_since_boot"][mon_s] = 0
        state["viewer"] = "VISIBLE"
        save()
        if state.get("boot_soft_exit"):
            print("ERROR: The Aqua GUI session for 'ghostdesk1' did not come up within 24s.")
            print("  - If you have not signed in yet, sign in as 'ghostdesk1' in the Screen Sharing window.")
            return 1
        print(f"Connected separate monitor {mon} ('Monitor {mon}') for 'ghostdesk{mon}'.")
        return 0

    if cmd == "view":
        state["viewer"] = "VISIBLE"
        save()
        print(f"Showing live separate monitor {mon}.")
        return 0

    if cmd == "hide":
        state["viewer"] = "HIDDEN (zero-clutter headless stream)"
        save()
        print("Separate monitor viewer is now HIDDEN.")
        return 0

    if cmd == "speed":
        res = "1920x1080"
        refresh = "60"
        i = 0
        while i < len(rest):
            if rest[i] == "--resolution" and i + 1 < len(rest):
                res = rest[i + 1]
                i += 2
            elif rest[i] == "--refresh" and i + 1 < len(rest):
                refresh = rest[i + 1]
                i += 2
            else:
                i += 1
        mdir = gdir / "monitors" / f"m{mon}"
        (mdir / "display.env").write_text(
            "VD_WIDTH={}\nVD_HEIGHT={}\nVD_REFRESH={}\nVD_HIDPI=0\n".format(*res.split("x"), refresh),
            encoding="utf-8",
        )
        (mdir / "display_state").write_text(
            f"ACTIVE {res}@{refresh}Hz 1x (displayID=7)\n", encoding="utf-8"
        )
        print(f"Updated monitor {mon} display: ACTIVE {res}@{refresh}Hz 1x")
        return 0

    if cmd == "open-app":
        state["opened_app"] = " ".join(rest)
        save()
        print(f"Opened '{rest[0] if rest else ''}' on separate monitor {mon}.")
        return 0

    if cmd == "permissions":
        if state.get("grant_on_permissions_cmd"):
            state["permissions"] = {k: True for k in state["permissions"]}
            save()
        print(f"Opened System Settings inside monitor {mon}.")
        return 0

    if cmd == "push":
        if len(rest) < 2:
            print("fake ghostdesk: push needs source and destination", file=sys.stderr)
            return 3
        src = Path(rest[0])
        dest = gdir / "monitors" / f"m{mon}" / "workspace" / rest[1]
        if src.is_dir():
            shutil.copytree(src, dest, dirs_exist_ok=True)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
        print(f"Pushed to monitor {mon} workspace: {dest}")
        return 0

    if cmd == "stop":
        print(f"Stopped job on monitor {mon}.")
        return 0

    if cmd == "start":
        if state.get("job_start_fail"):
            print("Job 'macro' exited immediately. Check logs.")
            return 1
        print(f"Job 'macro': STARTED on monitor {mon} (PID 4242)")
        return 0

    if cmd == "exec":
        inner = " ".join(rest)
        if inner.strip() == "sw_vers -productVersion":
            print(state.get("monitor_macos_version", "15.0"))
            return 0
        if "ghostdesk-tinyrecorder-preflight" in inner:
            if not state.get("tinyrecorder_input_monitoring", True):
                print("TinyRecorder: cannot monitor user input. "
                      "Enable Input Monitoring in System Settings before playing.", file=sys.stderr)
                return 1
            return 0
        if inner.startswith("open -a "):
            if state.get("open_app_fail"):
                print(state.get("open_app_fail_message")
                      or "Unable to find application named 'TinyRecorder'.", file=sys.stderr)
                return 1
            parts = shlex.split(inner)
            state["opened_app"] = parts[2] if len(parts) > 2 else ""
            save()
            return 0
        if "ghostdesk-autoclicker-look" in inner:
            if state.get("autoclicker_installed"):
                path = (state.get("autoclicker_app_path")
                        or f"/Users/ghostdesk{mon}/Applications/AutoClicker.app")
                print(f"AUTOCLICKER_APP={path}")
                return 0
            print("AutoClicker is not installed in this monitor.", file=sys.stderr)
            return 1
        if "ghostdesk-autoclicker-install" in inner:
            if state.get("autoclicker_install_fail"):
                print("ditto: could not copy AutoClicker.app")
                return 1
            state["autoclicker_installed"] = True
            state["autoclicker_app_path"] = (
                state.get("autoclicker_install_path")
                or f"/Users/ghostdesk{mon}/Applications/AutoClicker.app")
            save()
            print(f"AUTOCLICKER_APP={state['autoclicker_app_path']}")
            return 0
        if "ghostdesk-tinyrecorder-look" in inner:
            if state.get("tinyrecorder_installed"):
                path = (state.get("tinyrecorder_app_path")
                        or f"/Users/ghostdesk{mon}/Applications/TinyRecorder.app/Contents/MacOS/TinyRecorder")
                print(f"TINYRECORDER_APP={path}")
                return 0
            print("TinyRecorder is not installed in this monitor.", file=sys.stderr)
            return 1
        if "ghostdesk-tinyrecorder-install" in inner:
            if state.get("tinyrecorder_install_fail"):
                print("ditto: could not copy TinyRecorder.app")
                return 1
            state["tinyrecorder_installed"] = True
            state["tinyrecorder_app_path"] = (
                f"/Users/ghostdesk{mon}/Applications/TinyRecorder.app/Contents/MacOS/TinyRecorder")
            save()
            print(f"TINYRECORDER_APP={state['tinyrecorder_app_path']}")
            return 0
        if "ghostdesk-tinyrecorder-download" in inner:
            if state.get("tinyrecorder_download_fail"):
                print("curl: (6) Could not resolve host: github.com", file=sys.stderr)
                return 1
            state["tinyrecorder_installed"] = True
            state["tinyrecorder_app_path"] = (
                f"/Users/ghostdesk{mon}/Applications/TinyRecorder.app/Contents/MacOS/TinyRecorder")
            save()
            print(f"TINYRECORDER_APP={state['tinyrecorder_app_path']}")
            return 0
        if "ghostdesk-automation" in inner and "--inside" in inner:
            checks = []
            for name in ("Configured resolution", "1x pixel scaling (no HiDPI)", "Refresh rate",
                         "Main display at (0, 0)"):
                checks.append({"group": "display", "name": name,
                               "ok": bool(state.get("display_pass", True)), "detail": "fake display check"})
            for name, ok in state.get("permissions", {}).items():
                checks.append({"group": "permissions", "name": name, "ok": bool(ok),
                               "detail": "fake permission check"})
            report = {
                "schema_version": 1,
                "tool": "ghostdesk-automation",
                "command": "check",
                "ok": all(c["ok"] for c in checks),
                "context": "ghostdesk-monitor",
                "monitor": mon,
                "expected": {"width": 1920, "height": 1080, "refresh_hz": 60.0, "hidpi": False},
                "topology": {"source": "vdisplay (CoreGraphics)", "error": "", "displays": []},
                "permissions": {
                    "available": True,
                    "accessibility": bool(state["permissions"].get("Accessibility (control apps)")),
                    "post_event": bool(state["permissions"].get("Post events (synthetic mouse and keyboard)")),
                    "input_monitoring": bool(state["permissions"].get("Input Monitoring (listen for input)")),
                    "screen_recording": bool(state["permissions"].get("Screen Recording (screenshots and video)")),
                    "uid": 502,
                    "user": f"ghostdesk{mon}",
                    "executable": str(gdir / "bin" / "ghostdesk-permissions"),
                },
                "checks": checks,
                "environment": {},
                "notes": [],
            }
            print(json.dumps(report))
            return 0 if report["ok"] else 1

        if "ghostdesk-clickprobe" in inner:
            tokens = shlex.split(inner)
            result_path = None
            if "--result" in tokens:
                result_path = tokens[tokens.index("--result") + 1]
            state["click_calls"] = int(state.get("click_calls", 0)) + 1
            passed = bool(state.get("click_pass", True)) and state["click_calls"] > int(state.get("click_fail_first", 0))
            message = "All synthetic clicks landed on their targets." if passed else str(
                state.get("click_fail_message") or "Click self-test failed.")
            report = {
                "tool": "ghostdesk-clickprobe",
                "pass": passed,
                "message": message,
                "screen": {"width": 1920, "height": 1080, "origin_x": 0, "origin_y": 0, "main": True,
                           "pixel_width": 1920, "pixel_height": 1080, "refresh_hz": 60.0, "scale": 1},
                "tolerance_px": 2,
                "targets": [{"x": 0, "y": 0}, {"x": 960, "y": 540}],
                "clicks": [
                    {"target": "(0, 0)", "x": 0, "y": 0, "error_px": 0, "ok": passed},
                    {"target": "(960, 540)", "x": 960, "y": 540, "error_px": 0, "ok": passed},
                ],
            }
            if result_path:
                Path(result_path).write_text(json.dumps(report), encoding="utf-8")
            save()
            print(json.dumps(report))
            return 0 if passed else 1

        output = str(state.get("exec_output", ""))
        if output:
            print(output)
        return int(state.get("exec_code", 0))

    print(f"fake ghostdesk: unhandled command: {cmd} {rest}", file=sys.stderr)
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
