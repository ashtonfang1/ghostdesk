#!/usr/bin/env python3
"""GhostDesk automation environment audit, setup and click self-test.

Runs on macOS and uses only the Python standard library.

    ghostdesk automation check
    ghostdesk -m 1 automation setup --resolution 1920x1080
    ghostdesk -m 1 automation setup --resolution 1366x768
    ghostdesk -m 1 automation check --json
    ghostdesk -m 1 automation test
    ghostdesk -m 1 automation test --target 0,0 --target 960,540

`check` inspects the current session, or the selected monitor's own Aqua
session. `setup` reconfigures a virtual monitor display and verifies it.
`test` runs an app-agnostic full-screen click target inside the monitor.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

TOOL_VERSION = "1.0"
DEFAULT_RESOLUTION = (1920, 1080)
SMALL_RESOLUTION = (1366, 768)
AUTOMATION_REFRESH = 60
TOLERANCE_NOTE = "2 px"

PERMISSIONS = (
    ("accessibility", "Accessibility (control apps)"),
    ("post_event", "Post events (synthetic mouse and keyboard)"),
    ("input_monitoring", "Input Monitoring (listen for input)"),
    ("screen_recording", "Screen Recording (screenshots and video)"),
)

RESOLUTION_ALIASES = {
    "1080p": (1920, 1080),
    "fhd": (1920, 1080),
    "1920x1080": (1920, 1080),
    "768p": (1366, 768),
    "1366x768": (1366, 768),
}

RICH_DISPLAY_RE = re.compile(
    r"\[(\d+)\]\s+displayID=(\d+)\s+main=(yes|no)\s+"
    r"logical=(\d+)x(\d+)@\((-?[\d.]+),(-?[\d.]+)\)\s+"
    r"pixels=(\d+)x(\d+)"
    r"(?:\s+refresh=([\d.]+)Hz)?"
    r"(?:\s+scale=(\S+))?"
    r"(?:\s+hidpi=(yes|no))?"
)
OLD_DISPLAY_RE = re.compile(
    r"\[(\d+)\]\s+displayID=(\d+)\s+main=(yes|no)\s+"
    r"logical=(\d+)x(\d+).*?pixels=(\d+)x(\d+)"
)


def normalize_resolution(spec: str) -> tuple[int, int]:
    key = (spec or "").strip().lower()
    if key in RESOLUTION_ALIASES:
        return RESOLUTION_ALIASES[key]
    match = re.fullmatch(r"(\d+)x(\d+)", key)
    if not match:
        raise ValueError("Use 1920x1080 (1080p) or 1366x768 (768p).")
    width, height = int(match.group(1)), int(match.group(2))
    if width < 640 or height < 480 or width > 7680 or height > 4320:
        raise ValueError("Resolution must be between 640x480 and 7680x4320.")
    return width, height


def display_entry(index: int, display_id: int, main: bool, logical: tuple[int, int],
                  pixel: tuple[int, int], origin: tuple[float, float] | None,
                  refresh_hz: float | None, hidpi: bool | None = None) -> dict:
    if hidpi is None:
        hidpi = pixel[0] > logical[0] or pixel[1] > logical[1]
    return {
        "index": index,
        "display_id": display_id,
        "main": bool(main),
        "logical_width": logical[0],
        "logical_height": logical[1],
        "pixel_width": pixel[0],
        "pixel_height": pixel[1],
        "origin_x": None if origin is None else _number(origin[0]),
        "origin_y": None if origin is None else _number(origin[1]),
        "refresh_hz": None if refresh_hz is None else round(float(refresh_hz), 2),
        "hidpi": bool(hidpi),
        "scale": "HiDPI" if hidpi else "1x",
    }


def _number(value: float) -> int | float:
    value = float(value)
    return int(value) if value.is_integer() else round(value, 2)


def parse_vdisplay_info(text: str) -> list[dict]:
    """Parse `vdisplay --info` output, including older lines without refresh."""
    displays: list[dict] = []
    for line in text.splitlines():
        match = RICH_DISPLAY_RE.search(line)
        if match:
            idx, did, main, lw, lh, ox, oy, pw, ph, refresh, _scale, hidpi = match.groups()
            displays.append(display_entry(
                int(idx), int(did), main == "yes",
                (int(lw), int(lh)), (int(pw), int(ph)),
                (float(ox), float(oy)),
                float(refresh) if refresh is not None else None,
                None if hidpi is None else hidpi == "yes",
            ))
            continue
        match = OLD_DISPLAY_RE.search(line)
        if match:
            idx, did, main, lw, lh, pw, ph = match.groups()
            displays.append(display_entry(
                int(idx), int(did), main == "yes",
                (int(lw), int(lh)), (int(pw), int(ph)),
                None, None, None,
            ))
    return displays


def parse_system_profiler(text: str) -> list[dict]:
    """Best-effort fallback when vdisplay is unavailable."""
    displays: list[dict] = []
    blocks = re.split(r"\n\s*\n", text)
    for block in blocks:
        res = re.search(r"Resolution:\s*(\d+)\s*x\s*(\d+)", block)
        if not res:
            continue
        width, height = int(res.group(1)), int(res.group(2))
        main = re.search(r"Main Display:\s*Yes", block, re.I) is not None
        refresh = None
        rr = re.search(r"Refresh Rate:\s*([\d.]+)\s*Hz", block, re.I)
        if rr:
            refresh = float(rr.group(1))
        looks = re.search(r"UI Looks like:\s*(\d+)\s*x\s*(\d+)", block)
        logical = (int(looks.group(1)), int(looks.group(2))) if looks else (width, height)
        displays.append(display_entry(
            len(displays), 0, main, logical, (width, height), None, refresh,
            hidpi=(width, height) != logical,
        ))
    if not displays:
        for match in re.finditer(r"Resolution:\s*(\d+)\s*x\s*(\d+)", text):
            width, height = int(match.group(1)), int(match.group(2))
            displays.append(display_entry(
                len(displays), 0, len(displays) == 0, (width, height), (width, height),
                None, None, False,
            ))
    return displays


def parse_targets(values: list[str] | None, default_targets: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if not values:
        return list(default_targets)
    targets: list[tuple[float, float]] = []
    for raw in values:
        match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*,\s*(\d+(?:\.\d+)?)\s*", raw)
        if not match:
            raise ValueError(f"Invalid target '{raw}'. Use X,Y with non-negative numbers, for example 960,540.")
        targets.append((float(match.group(1)), float(match.group(2))))
    return targets


def _size_text(size: tuple[int, int]) -> str:
    return f"{size[0]}x{size[1]}"


def evaluate_checks(displays: list[dict], permissions: dict, expected: dict | None,
                    helper_path: str = "") -> list[dict]:
    """Return display and permission checks for the current session.

    `expected` is None for an inventory-only host check. For a monitor it is
    read from display.env: width, height, refresh_hz, hidpi. The main display
    must also be at (0, 0) so macro coordinates need no offset.
    """
    checks: list[dict] = []

    def add(group: str, name: str, ok: bool, detail: str) -> None:
        checks.append({"group": group, "name": name, "ok": bool(ok), "detail": detail})

    main_display = next((d for d in displays if d.get("main")), None)

    if not displays:
        add("display", "Display detected", False,
            "No active display found in this session (vdisplay failed or no Aqua display).")
    elif expected is None:
        shown = main_display or displays[0]
        add("display", "Display detected", True,
            f"{len(displays)} active display(s); main is {shown['logical_width']}x{shown['logical_height']} "
            f"at ({shown['origin_x']}, {shown['origin_y']}), {shown['scale']}.")
        if shown.get("origin_x") is not None:
            at_origin = shown.get("main") and shown["origin_x"] == 0 and shown["origin_y"] == 0
            add("display", "Main display at (0, 0)", at_origin,
                f"main={shown.get('main')} origin=({shown.get('origin_x')}, {shown.get('origin_y')}).")
        else:
            add("display", "Main display at (0, 0)", True,
                "Origin unknown from this fallback source; vdisplay reports exact CoreGraphics origins.")
    else:
        width = int(expected["width"])
        height = int(expected["height"])
        refresh = float(expected["refresh_hz"])
        want_hidpi = bool(expected["hidpi"])
        if main_display is None:
            add("display", "Main display found", False,
                "No display reports main=yes in this session.")
        d = main_display or displays[0]
        if True:
            size = (d["logical_width"], d["logical_height"])
            pixels = (d["pixel_width"], d["pixel_height"])
            add("display", "Configured resolution", size == (width, height),
                f"logical {_size_text(size)}, expected {width}x{height}.")
            if want_hidpi:
                scale_ok = d["hidpi"] is True
                scale_detail = f"scale={d['scale']}, pixels={_size_text(pixels)} (HiDPI requested)."
            else:
                scale_ok = (not d["hidpi"]) and pixels == (width, height)
                scale_detail = f"scale={d['scale']}, pixels={_size_text(pixels)}, expected 1x {width}x{height}."
            add("display", "1x pixel scaling (no HiDPI)", scale_ok, scale_detail)
            actual_refresh = d.get("refresh_hz")
            refresh_ok = actual_refresh is not None and abs(float(actual_refresh) - refresh) <= 0.5
            add("display", "Refresh rate", refresh_ok,
                f"reported {actual_refresh if actual_refresh is not None else 'unknown'} Hz, expected {refresh:g} Hz.")
            origin_known = d.get("origin_x") is not None and d.get("origin_y") is not None
            origin_ok = origin_known and d["main"] and d["origin_x"] == 0 and d["origin_y"] == 0
            add("display", "Main display at (0, 0)", origin_ok,
                f"main={d['main']}, origin=({d.get('origin_x')}, {d.get('origin_y')}); "
                "macro coordinates assume (0, 0).")
            if len(displays) > 1:
                add("display", "Extra displays in session", True,
                    f"{len(displays) - 1} extra display(s) present; the main display is the coordinate origin.")

    helper = permissions.get("executable") or helper_path or "permission helper"
    available = bool(permissions.get("available"))
    if not available:
        for key, label in PERMISSIONS:
            add("permissions", label, False,
                permissions.get("error") or "Permission helper not installed; run ./install.sh.")
    else:
        for key, label in PERMISSIONS:
            granted = bool(permissions.get(key))
            add("permissions", label, granted,
                f"{'granted' if granted else 'missing'} for {helper} (uid {permissions.get('uid', '?')}).")
    return checks


def display_only_ok(checks: list[dict]) -> bool:
    display_checks = [c for c in checks if c.get("group") == "display"]
    return bool(display_checks) and all(c["ok"] for c in display_checks)


def extract_json(text: str) -> dict | None:
    text = (text or "").strip()
    if not text:
        return None
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else None
    except ValueError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        try:
            value = json.loads(text[start:end + 1])
            return value if isinstance(value, dict) else None
        except ValueError:
            return None
    return None


def read_env_file(path: Path) -> dict:
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import ram_guard  # type: ignore
        return ram_guard.parse_env_file(path)
    except Exception:
        data: dict[str, str] = {}
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                if "=" not in line or line.lstrip().startswith("#"):
                    continue
                key, value = line.split("=", 1)
                data[key.strip()] = value.strip().strip('"').strip("'")
        except OSError:
            pass
        return data


def expected_from_display_env(env_path: Path) -> dict:
    data = read_env_file(env_path)
    def _int(key: str, default: int) -> int:
        try:
            return int(data.get(key, default))
        except (TypeError, ValueError):
            return default
    width = _int("VD_WIDTH", 1920)
    height = _int("VD_HEIGHT", 1080)
    try:
        refresh = float(data.get("VD_REFRESH", 60))
    except (TypeError, ValueError):
        refresh = 60.0
    return {
        "width": width,
        "height": height,
        "refresh_hz": refresh,
        "hidpi": str(data.get("VD_HIDPI", "0")).strip() == "1",
    }


def _run(cmd: list[str], timeout: float = 10, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)


def collect_displays(binary_dir: Path) -> tuple[list[dict], str, str]:
    vdisplay = binary_dir / "vdisplay"
    candidate = str(vdisplay) if vdisplay.is_file() and os.access(vdisplay, os.X_OK) else shutil.which("vdisplay")
    error = ""
    if candidate:
        try:
            proc = _run([candidate, "--info"], timeout=6)
            if proc.returncode == 0 and proc.stdout.strip():
                displays = parse_vdisplay_info(proc.stdout)
                if displays:
                    return displays, "vdisplay (CoreGraphics)", ""
                error = "vdisplay reported no active displays in this session."
            else:
                error = (proc.stderr or proc.stdout or "vdisplay --info failed").strip()
        except (OSError, subprocess.TimeoutExpired) as exc:
            error = f"vdisplay failed: {exc}"
    else:
        error = "vdisplay is not installed."

    profiler = shutil.which("system_profiler") or ("/usr/sbin/system_profiler" if os.path.exists("/usr/sbin/system_profiler") else None)
    if profiler:
        try:
            proc = _run([profiler, "SPDisplaysDataType"], timeout=8)
            if proc.returncode == 0:
                displays = parse_system_profiler(proc.stdout)
                if displays:
                    return displays, "system_profiler", error
        except (OSError, subprocess.TimeoutExpired):
            pass
    return [], "unavailable", error or "No display information available."


def collect_permissions(binary_dir: Path) -> dict:
    helper = binary_dir / "ghostdesk-permissions"
    if not (helper.is_file() and os.access(helper, os.X_OK)):
        return {
            "available": False,
            "accessibility": False,
            "post_event": False,
            "input_monitoring": False,
            "screen_recording": False,
            "error": f"Permission helper not found at {helper}. Run ./install.sh on the Mac.",
        }
    try:
        proc = _run([str(helper), "--json"], timeout=6)
        data = extract_json(proc.stdout)
        if data:
            data["available"] = True
            return data
        return {
            "available": False,
            "accessibility": False,
            "post_event": False,
            "input_monitoring": False,
            "screen_recording": False,
            "error": (proc.stderr or proc.stdout or "Permission helper failed.").strip(),
        }
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "available": False,
            "accessibility": False,
            "post_event": False,
            "input_monitoring": False,
            "screen_recording": False,
            "error": f"Permission helper failed: {exc}",
        }


def host_info() -> dict:
    info = {
        "system": platform.system(),
        "macos_version": platform.mac_ver()[0] or None,
        "machine": platform.machine(),
        "python": platform.python_version(),
        "user": os.environ.get("USER", ""),
        "uid": os.getuid() if hasattr(os, "getuid") else None,
        "terminal": os.environ.get("TERM_PROGRAM") or os.environ.get("TERM") or "",
    }
    if platform.system() == "Darwin":
        try:
            chip = _run(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"], timeout=3).stdout.strip()
            if chip:
                info["chip"] = chip
        except Exception:
            pass
    return info


def build_local_report(args, monitor: int | None) -> dict:
    binary_dir = Path(args.global_dir) / "bin"
    displays, source, display_error = collect_displays(binary_dir)
    permissions = collect_permissions(binary_dir)
    expected = None
    if monitor:
        env_path = Path(args.global_dir) / "monitors" / f"m{monitor}" / "display.env"
        if env_path.is_file():
            expected = expected_from_display_env(env_path)
    checks = evaluate_checks(displays, permissions, expected, str(binary_dir / "ghostdesk-permissions"))
    ok = bool(checks) and all(c["ok"] for c in checks)
    return {
        "schema_version": 1,
        "tool": "ghostdesk-automation",
        "tool_version": TOOL_VERSION,
        "command": "check",
        "ok": ok,
        "context": "ghostdesk-monitor" if monitor else "host-session",
        "monitor": monitor,
        "expected": expected,
        "topology": {"source": source, "error": display_error, "displays": displays},
        "permissions": permissions,
        "checks": checks,
        "environment": host_info(),
        "notes": [
            "macOS Privacy & Security grants apply per responsible app or binary, not to every process.",
            "Check the terminal/app that runs your macro as well as the GhostDesk helper binary.",
            "Display coordinates use a top-left origin in pixels. GhostDesk monitors are separate Aqua sessions.",
        ],
    }


def render_check(report: dict, title: str | None = None) -> None:
    if title:
        print(title)
    if report.get("error"):
        print(f"Error: {report['error']}")
        return
    context = report.get("context", "current session")
    monitor = report.get("monitor")
    label = f"Monitor {monitor} isolated Aqua session" if monitor else "current login session"
    env = report.get("environment", {})
    print(f"Context: {label}")
    if env.get("macos_version"):
        print(f"System:  macOS {env.get('macos_version')} on {env.get('machine', '?')}"
              + (f" ({env.get('chip')})" if env.get("chip") else ""))
    if env.get("terminal"):
        print(f"Shell:   TERM_PROGRAM={env.get('terminal')} (TCC grants follow the responsible terminal/app or binary)")
    topology = report.get("topology", {})
    displays = topology.get("displays", [])
    print(f"Topology: {len(displays)} display(s) via {topology.get('source', 'unavailable')}")
    for d in displays:
        origin = f"({d.get('origin_x')}, {d.get('origin_y')})" if d.get("origin_x") is not None else "(unknown)"
        refresh = f"{d.get('refresh_hz')} Hz" if d.get("refresh_hz") is not None else "unknown Hz"
        print(f"  [{d.get('index')}] displayID={d.get('display_id')} main={'yes' if d.get('main') else 'no'} "
              f"logical={d.get('logical_width')}x{d.get('logical_height')} origin={origin} "
              f"pixels={d.get('pixel_width')}x{d.get('pixel_height')} refresh={refresh} scale={d.get('scale')}")
    if topology.get("error"):
        print(f"  note: {topology['error']}")
    expected = report.get("expected")
    if expected:
        print(f"Expected: {expected['width']}x{expected['height']} @ {expected['refresh_hz']:g} Hz, "
              f"{'HiDPI' if expected['hidpi'] else '1x'}, main at (0, 0)")
    print("")
    for check in report.get("checks", []):
        mark = "PASS" if check["ok"] else "FAIL"
        print(f"[{mark}] {check['name']}: {check['detail']}")
    print("")
    print("Result: " + ("PASS" if report.get("ok") else "FAIL"))
    if not report.get("ok"):
        print("Fix failing items above, then run the same check again.")


def gd_env(args) -> dict:
    env = os.environ.copy()
    env["GHOSTDESK_GLOBAL_DIR"] = str(args.global_dir)
    env["GHOSTDESK_USERS_ROOT"] = str(args.users_root)
    return env


def monitor_exists(global_dir: str, monitor: int) -> bool:
    return (Path(global_dir) / "monitors" / f"m{monitor}" / "monitor.env").is_file()


def get_monitor_status(args, monitor: int) -> tuple[bool | None, str]:
    try:
        proc = _run([args.ghostdesk, "-m", str(monitor), "status", "--json"], timeout=12, env=gd_env(args))
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"Could not run ghostdesk: {exc}"
    data = extract_json(proc.stdout)
    if proc.returncode != 0 or data is None:
        return None, (proc.stderr or proc.stdout or "ghostdesk status failed").strip()
    return bool(data.get("online")), ""


def installed_helper(global_dir: str, name: str) -> Path:
    return Path(global_dir) / "bin" / name


def run_monitor_json_command(args, monitor: int, command: str, timeout: float = 45) -> tuple[dict | None, int, str]:
    try:
        proc = _run([args.ghostdesk, "-m", str(monitor), "exec", command], timeout=timeout, env=gd_env(args))
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, 2, f"Could not run command inside Monitor {monitor}: {exc}"
    data = extract_json(proc.stdout)
    if data is None:
        return None, 2, (proc.stderr or proc.stdout or "No JSON result from the monitor command.").strip()
    return data, proc.returncode, ""


def run_inside_check(args, monitor: int) -> tuple[dict | None, int, str]:
    script = installed_helper(args.global_dir, "ghostdesk-automation")
    if not script.is_file():
        return None, 2, f"Installed automation helper is missing: {script}. Run ./install.sh first."
    inner = " ".join([
        "python3", shlex.quote(str(script)), "check",
        "--monitor", str(monitor), "--inside", "--json",
        "--global-dir", shlex.quote(str(args.global_dir)),
        "--users-root", shlex.quote(str(args.users_root)),
    ])
    data, _code, error = run_monitor_json_command(args, monitor, inner, timeout=40)
    if data is None:
        return None, 2, error
    return data, 0 if data.get("ok") else 1, ""


def permission_todo(args, report: dict) -> list[str]:
    lines = []
    failed = [c["name"] for c in report.get("checks", []) if c["group"] == "permissions" and not c["ok"]]
    if failed:
        mid = args.monitor
        lines.append(f"Open the permission panes inside the monitor: ghostdesk -m {mid} permissions")
        lines.append(f"Enable Accessibility/Post Events and Input Monitoring, then rerun: ghostdesk -m {mid} automation check")
    return lines


def cmd_check(args) -> int:
    monitor = args.monitor if args.monitor and args.monitor > 0 else None
    if args.inside or args.host or monitor is None:
        report = build_local_report(args, monitor if args.inside else (monitor if args.monitor and args.monitor > 0 else None))
    else:
        if not monitor_exists(args.global_dir, monitor):
            return fail(args, f"Monitor {monitor} does not exist. Run 'ghostdesk monitors'.", 2)
        online, error = get_monitor_status(args, monitor)
        if online is None:
            return fail(args, error, 2)
        if not online:
            return fail(args, f"Monitor {monitor} is offline. Run 'ghostdesk -m {monitor} boot' first, then check again.", 2)
        report, code, error = run_inside_check(args, monitor)
        if report is None:
            return fail(args, error, 2)
        if not args.json:
            render_check(report)
            return code
        print(json.dumps(report, indent=2, sort_keys=True))
        return code
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True))
    else:
        render_check(report)
    return 0 if report.get("ok") else 1


def wait_for_display_state(args, monitor: int, width: int, height: int, refresh: int, timeout: float = 12.0) -> tuple[bool, str]:
    state_path = Path(args.global_dir) / "monitors" / f"m{monitor}" / "display_state"
    needle = f"ACTIVE {width}x{height}@{refresh}Hz 1x"
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        try:
            last = state_path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            last = ""
        if needle in last:
            return True, last
        if last.startswith("FALLBACK") or last.startswith("STOPPED"):
            return False, last
        time.sleep(0.2)
    return False, last


def cmd_setup(args) -> int:
    if not args.monitor or args.monitor <= 0:
        return fail(args, "Choose a monitor: ghostdesk -m <ID> automation setup [--resolution 1920x1080|1366x768].", 2)
    try:
        width, height = normalize_resolution(args.resolution)
    except ValueError as exc:
        return fail(args, str(exc), 2)
    monitor = args.monitor
    if not monitor_exists(args.global_dir, monitor):
        return fail(args, f"Monitor {monitor} does not exist. Run 'ghostdesk monitors'.", 2)
    if not installed_helper(args.global_dir, "ghostdesk-automation").is_file():
        return fail(args, "Installed automation helper is missing. Run ./install.sh first.", 2)
    online, error = get_monitor_status(args, monitor)
    if online is None:
        return fail(args, error, 2)
    if not online:
        return fail(args, f"Monitor {monitor} is offline. Boot it and sign in first: ghostdesk -m {monitor} boot", 2)

    speed_output = ""
    try:
        proc = _run([args.ghostdesk, "-m", str(monitor), "speed", "--resolution", f"{width}x{height}",
                     "--refresh", str(AUTOMATION_REFRESH)], timeout=90, env=gd_env(args))
        speed_output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return fail(args, f"Could not apply the display settings: {exc}", 2)

    state_ok, state_text = wait_for_display_state(args, monitor, width, height, AUTOMATION_REFRESH)
    report, _code, error = run_inside_check(args, monitor)
    if report is None:
        return fail(args, error, 2)
    display_ok = display_only_ok(report.get("checks", []))
    permission_pending = [c["name"] for c in report.get("checks", [])
                          if c.get("group") == "permissions" and not c["ok"]]
    result = {
        "schema_version": 1,
        "tool": "ghostdesk-automation",
        "command": "setup",
        "ok": bool(display_ok and state_ok),
        "monitor": monitor,
        "resolution": f"{width}x{height}",
        "refresh_hz": AUTOMATION_REFRESH,
        "hidpi": False,
        "hdr": "off (virtual displays do not expose HDR)",
        "display_state": state_text,
        "display_ok": display_ok,
        "state_ok": state_ok,
        "permissions_pending": permission_pending,
        "speed_output": speed_output,
        "check": report,
    }
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result["ok"] else 1
    print(f"== Automation display setup: Monitor {monitor} ==")
    print(f"Requested: {width}x{height}, 1x, {AUTOMATION_REFRESH} Hz, HDR off")
    print(f"Live state: {state_text or 'unknown'}")
    if not state_ok:
        print(f"[FAIL] The display did not report ACTIVE {width}x{height}@{AUTOMATION_REFRESH}Hz 1x.")
        print("       Run 'ghostdesk -m <ID> logs' and check that the monitor compiled vdisplay.")
    print("")
    render_check(report)
    print("")
    if result["ok"]:
        print("Display setup PASS. The monitor session now has its sole primary display at (0, 0).")
    if permission_pending:
        print("Display is configured, but permissions still need attention:")
        for line in permission_todo(args, report):
            print(f"  {line}")
    print(f"Next: ghostdesk -m {monitor} automation test")
    return 0 if result["ok"] else 1


def _format_target(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def cmd_test(args) -> int:
    if not args.monitor or args.monitor <= 0:
        return fail(args, "Choose a monitor: ghostdesk -m <ID> automation test [--target X,Y].", 2)
    monitor = args.monitor
    if not monitor_exists(args.global_dir, monitor):
        return fail(args, f"Monitor {monitor} does not exist. Run 'ghostdesk monitors'.", 2)
    clickprobe = installed_helper(args.global_dir, "ghostdesk-clickprobe")
    gclick = installed_helper(args.global_dir, "gclick")
    if not (clickprobe.is_file() and os.access(clickprobe, os.X_OK)):
        return fail(args, f"Click probe helper is missing: {clickprobe}. Run ./install.sh first.", 2)
    if not (gclick.is_file() and os.access(gclick, os.X_OK)):
        return fail(args, f"Click helper is missing: {gclick}. Run ./install.sh first.", 2)
    online, error = get_monitor_status(args, monitor)
    if online is None:
        return fail(args, error, 2)
    if not online:
        return fail(args, f"Monitor {monitor} is offline. Run 'ghostdesk -m {monitor} boot' first.", 2)

    env_path = Path(args.global_dir) / "monitors" / f"m{monitor}" / "display.env"
    expected = expected_from_display_env(env_path)
    width = int(expected["width"])
    height = int(expected["height"])
    try:
        targets = parse_targets(args.target, [(0.0, 0.0), (float(width // 2), float(height // 2))])
    except ValueError as exc:
        return fail(args, str(exc), 2)
    for x, y in targets:
        if x < 0 or y < 0 or x >= width or y >= height:
            return fail(args, f"Target {_format_target(x)},{_format_target(y)} is outside the configured "
                              f"display {width}x{height}.", 2)

    result_path = Path(args.global_dir) / "monitors" / f"m{monitor}" / "workspace" / ".automation-clickprobe.json"
    try:
        result_path.parent.mkdir(parents=True, exist_ok=True)
        if result_path.exists():
            result_path.unlink()
    except OSError as exc:
        return fail(args, f"Could not prepare the result path: {exc}", 2)
    targets_arg = ";".join(f"{_format_target(x)},{_format_target(y)}" for x, y in targets)
    inner = " ".join([
        shlex.quote(str(clickprobe)),
        "--gclick", shlex.quote(str(gclick)),
        "--targets", shlex.quote(targets_arg),
        "--timeout", str(int(args.timeout)),
        "--result", shlex.quote(str(result_path)),
    ])
    data, returncode, error = run_monitor_json_command(args, monitor, inner, timeout=float(args.timeout) + 25)
    if data is None and result_path.is_file():
        try:
            data = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
    if data is None:
        return fail(args, error or "The click probe did not return a result.", 2)
    passed = bool(data.get("pass"))
    result = {
        "schema_version": 1,
        "tool": "ghostdesk-automation",
        "command": "test",
        "ok": passed,
        "monitor": monitor,
        "targets": [{"x": _number(x), "y": _number(y)} for x, y in targets],
        "clickprobe": data,
    }
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if passed else 1

    print(f"== Synthetic click test: Monitor {monitor} ==")
    screen = data.get("screen", {})
    print("Window:  full-screen GhostDesk click probe inside the monitor's own Aqua session")
    print(f"Screen:  {screen.get('width')}x{screen.get('height')} "
          f"origin=({screen.get('origin_x')}, {screen.get('origin_y')}) "
          f"main={'yes' if screen.get('main') else 'no'} "
          f"pixels={screen.get('pixel_width')}x{screen.get('pixel_height')} "
          f"refresh={screen.get('refresh_hz')} Hz scale={screen.get('scale')}x")
    print("Targets: " + ", ".join(f"({_format_target(x)}, {_format_target(y)})" for x, y in targets))
    for click in data.get("clicks", []):
        target = click.get("target") or "no target"
        print(f"  click {target}: received ({click.get('x')}, {click.get('y')}), "
              f"error {click.get('error_px')} px -> {'PASS' if click.get('ok') else 'FAIL'}")
    if data.get("message"):
        print(f"Message: {data['message']}")
    print("")
    print("Result: " + ("PASS" if passed else "FAIL"))
    if not passed:
        print(f"Each click must land within {TOLERANCE_NOTE} of its target on the main display at (0, 0).")
        print(f"Check the display first: ghostdesk -m {monitor} automation check")
        print(f"If gclick lacks permission: ghostdesk -m {monitor} permissions  (enable gclick under Accessibility)")
    return 0 if passed else 1


def fail(args, message: str, code: int = 2) -> int:
    if getattr(args, "json", False):
        print(json.dumps({"ok": False, "error": message}, indent=2))
    else:
        print(f"Error: {message}", file=sys.stderr)
    return code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ghostdesk automation",
        description="Audit the macOS display and permissions, configure a 1920x1080 (or 1366x768) "
                    "1x 60 Hz automation display on a GhostDesk monitor, and test synthetic clicks.",
    )
    sub = parser.add_subparsers(dest="command")

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--global-dir", default="/Users/Shared/ghostdesk", help=argparse.SUPPRESS)
        p.add_argument("--users-root", default="/Users", help=argparse.SUPPRESS)
        p.add_argument("--ghostdesk", default="ghostdesk", help=argparse.SUPPRESS)
        p.add_argument("--monitor", type=int, default=None, help=argparse.SUPPRESS)
        p.add_argument("--json", action="store_true", help="Print machine-readable JSON")

    check = sub.add_parser("check", help="Read-only display topology and permission audit")
    common(check)
    check.add_argument("--inside", action="store_true", help=argparse.SUPPRESS)
    check.add_argument("--host", action="store_true", help=argparse.SUPPRESS)

    setup = sub.add_parser("setup", help="Set a monitor display to 1x, 60 Hz, 1920x1080 or 1366x768")
    common(setup)
    setup.add_argument("--resolution", "-r", default="1920x1080",
                       help="1920x1080 (1080p, default) or 1366x768 (768p), for lower rendering load")

    test = sub.add_parser("test", help="Run the app-agnostic synthetic click self-test inside a monitor")
    common(test)
    test.add_argument("--target", action="append", metavar="X,Y",
                      help="Target coordinate in top-left pixels (repeatable; default: 0,0 and display center)")
    test.add_argument("--timeout", type=float, default=10.0, help="Seconds to wait for clicks (default: 10)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 2
    if args.command == "check":
        return cmd_check(args)
    if args.command == "setup":
        return cmd_setup(args)
    if args.command == "test":
        if args.timeout < 1.0 or args.timeout > 60.0:
            return fail(args, "--timeout must be 1 to 60 seconds.", 2)
        return cmd_test(args)
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
