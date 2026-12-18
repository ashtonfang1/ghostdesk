#!/usr/bin/env python3
"""GhostDesk automation environment audit, guided setup, macro run and click test.

Runs on macOS and uses only the Python standard library.

    ghostdesk automation start --resolution 1920x1080
    ghostdesk automation start --resolution 1366x768 --macro /path/to/macro
    ghostdesk automation check
    ghostdesk -m 1 automation setup --resolution 1920x1080
    ghostdesk -m 1 automation check --json
    ghostdesk -m 1 automation test
    ghostdesk -m 1 automation run /path/to/macro -- --flag

`start` is the guided path: it finds or creates a monitor, sets a login
password when needed, boots and waits for sign-in, applies the display
settings, guides permission grants, runs the click self-test, hides the viewer,
and optionally copies in and runs a macro. `check` inspects the current session,
or the selected monitor's own Aqua session. `setup` reconfigures a virtual
monitor display and verifies it. `test` runs an app-agnostic full-screen click
target inside the monitor. `run` copies a macro into the monitor workspace and
runs it unchanged in the monitor's own session.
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

TOOL_VERSION = "1.1"
DEFAULT_RESOLUTION = (1920, 1080)
SMALL_RESOLUTION = (1366, 768)
AUTOMATION_REFRESH = 60
TOLERANCE_NOTE = "2 px"
MAC_PASSWORD_MARKER = "__MAC_LOGIN_PASSWORD__"
DEFAULT_MONITOR_NAME = "Macro box"
RUN_JOB_NAME = "macro"
START_POLL_SECONDS = 1.0
MAX_PROMPT_LOOPS = 12
HARD_BOOT_FAILURES = (
    "was not created",
    "has no login password set",
    "was not started. Nothing was changed",
    "Remote Login (SSH) or Screen Sharing is currently OFF",
    "Failed to open loopback SSH tunnel",
    "Unknown monitor",
    "No monitor selected",
)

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
    if report.get("context") == "host-session":
        print("Next: ghostdesk automation start --resolution 1920x1080   "
              "(one guided setup in a separate monitor session; your host stays unchanged)")


def gd_env(args) -> dict:
    env = os.environ.copy()
    env["GHOSTDESK_GLOBAL_DIR"] = str(args.global_dir)
    env["GHOSTDESK_USERS_ROOT"] = str(args.users_root)
    return env


def monitor_exists(global_dir: str, monitor: int) -> bool:
    return (Path(global_dir) / "monitors" / f"m{monitor}" / "monitor.env").is_file()


def list_monitor_ids(global_dir: str) -> list[int]:
    base = Path(global_dir) / "monitors"
    if not base.is_dir():
        return []
    ids: list[int] = []
    for entry in base.iterdir():
        name = entry.name
        if name.startswith("m") and name[1:].isdigit() and (entry / "monitor.env").is_file():
            mid = int(name[1:])
            if mid > 0:
                ids.append(mid)
    return sorted(ids)


def default_monitor_id(global_dir: str) -> int | None:
    ids = list_monitor_ids(global_dir)
    if not ids:
        return None
    raw = ""
    try:
        raw = (Path(global_dir) / "default_monitor").read_text(encoding="utf-8").strip()
    except OSError:
        pass
    if raw:
        numeric = raw[1:] if raw.startswith("m") and raw[1:].isdigit() else raw
        if numeric.isdigit() and int(numeric) in ids:
            return int(numeric)
        lowered = raw.lower()
        for mid in ids:
            env = read_env_file(Path(global_dir) / "monitors" / f"m{mid}" / "monitor.env")
            names = {env.get("NAME", "").lower(), env.get("LABEL", "").lower(), env.get("BG_USER", "").lower()}
            if lowered in names:
                return mid
    return ids[0]


def monitor_user(global_dir: str, monitor: int) -> str:
    env = read_env_file(Path(global_dir) / "monitors" / f"m{monitor}" / "monitor.env")
    return env.get("BG_USER") or f"ghostdesk{monitor}"


def read_login_password(global_dir: str, monitor: int) -> tuple[str, str]:
    """Return (kind, password): kind is 'none', 'stored' or 'mac'."""
    path = Path(global_dir) / "monitors" / f"m{monitor}" / "login_password"
    try:
        raw = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return "none", ""
    if not raw:
        return "none", ""
    if raw == MAC_PASSWORD_MARKER:
        return "mac", ""
    return "stored", raw


def get_monitor_status_data(args, monitor: int) -> tuple[dict | None, str]:
    try:
        proc = _run([args.ghostdesk, "-m", str(monitor), "status", "--json"], timeout=12, env=gd_env(args))
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"Could not run ghostdesk: {exc}"
    data = extract_json(proc.stdout)
    if proc.returncode != 0 or data is None:
        return None, (proc.stderr or proc.stdout or "ghostdesk status failed").strip()
    return data, ""


def get_monitor_status(args, monitor: int) -> tuple[bool | None, str]:
    data, error = get_monitor_status_data(args, monitor)
    if data is None:
        return None, error
    return bool(data.get("online")), ""


def run_cli(args, *cmd: str, timeout: float = 30.0) -> subprocess.CompletedProcess:
    return _run([args.ghostdesk, *cmd], timeout=timeout, env=gd_env(args))


def combined_output(proc: subprocess.CompletedProcess) -> str:
    return ((proc.stdout or "") + (proc.stderr or "")).strip()


def resolve_target_monitor(args) -> tuple[int | None, str]:
    """Use -m when given, otherwise the default monitor (then lowest ID)."""
    if getattr(args, "monitor", None):
        if args.monitor <= 0:
            return None, "Monitor 0 is your host desktop. Choose a virtual monitor with -m <ID>."
        if not monitor_exists(args.global_dir, args.monitor):
            return None, (f"Monitor {args.monitor} does not exist. Run 'ghostdesk monitors', "
                          "or omit -m to use the default monitor.")
        return args.monitor, ""
    mid = default_monitor_id(args.global_dir)
    if mid is None:
        return None, ("No virtual monitor exists yet. Run 'ghostdesk automation start --resolution 1920x1080' "
                      "to create one and set it up.")
    return mid, ""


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


def pending_permission_names(report: dict | None) -> list[str]:
    return [c["name"] for c in (report or {}).get("checks", [])
            if c.get("group") == "permissions" and not c["ok"]]


def permission_todo(args, report: dict) -> list[str]:
    lines = []
    if pending_permission_names(report):
        mid = report.get("monitor") or args.monitor
        lines.append(f"Open the permission panes inside the monitor: ghostdesk -m {mid} permissions")
        lines.append(f"Enable Accessibility/Post Events, Input Monitoring and Screen Recording, then rerun: "
                     f"ghostdesk automation start --resolution {report.get('expected', {}).get('width', 1920)}x"
                     f"{report.get('expected', {}).get('height', 1080)}")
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


def perform_display_setup(args, monitor: int, width: int, height: int,
                          refresh: int = AUTOMATION_REFRESH,
                          state_timeout: float = 12.0) -> tuple[dict | None, str]:
    """Apply `speed`, wait for the live state, and verify inside the monitor."""
    speed_output = ""
    try:
        proc = _run([args.ghostdesk, "-m", str(monitor), "speed", "--resolution", f"{width}x{height}",
                     "--refresh", str(refresh)], timeout=90, env=gd_env(args))
        speed_output = ((proc.stdout or "") + (proc.stderr or "")).strip()
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"Could not apply the display settings: {exc}"

    state_ok, state_text = wait_for_display_state(args, monitor, width, height, refresh, timeout=state_timeout)
    report, _code, error = run_inside_check(args, monitor)
    if report is None:
        return None, error
    display_ok = display_only_ok(report.get("checks", []))
    return {
        "schema_version": 1,
        "tool": "ghostdesk-automation",
        "command": "setup",
        "ok": bool(display_ok and state_ok),
        "monitor": monitor,
        "resolution": f"{width}x{height}",
        "refresh_hz": refresh,
        "hidpi": False,
        "hdr": "off (virtual displays do not expose HDR)",
        "display_state": state_text,
        "display_ok": display_ok,
        "state_ok": state_ok,
        "permissions_pending": pending_permission_names(report),
        "speed_output": speed_output,
        "check": report,
    }, ""


def cmd_setup(args) -> int:
    try:
        width, height = normalize_resolution(args.resolution)
    except ValueError as exc:
        return fail(args, str(exc), 2)
    monitor, error = resolve_target_monitor(args)
    if monitor is None:
        return fail(args, error, 2)
    if not installed_helper(args.global_dir, "ghostdesk-automation").is_file():
        return fail(args, "Installed automation helper is missing. Run ./install.sh first.", 2)
    online, error = get_monitor_status(args, monitor)
    if online is None:
        return fail(args, error, 2)
    if not online:
        return fail(args, f"Monitor {monitor} is offline. Boot it and sign in first: ghostdesk -m {monitor} boot "
                          f"(or run 'ghostdesk automation start')", 2)
    result, error = perform_display_setup(args, monitor, width, height)
    if result is None:
        return fail(args, error, 2)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result["ok"] else 1
    report = result["check"]
    print(f"== Automation display setup: Monitor {monitor} ==")
    print(f"Requested: {width}x{height}, 1x, {AUTOMATION_REFRESH} Hz, HDR off")
    print(f"Live state: {result['display_state'] or 'unknown'}")
    if not result["state_ok"]:
        print(f"[FAIL] The display did not report ACTIVE {width}x{height}@{AUTOMATION_REFRESH}Hz 1x.")
        print("       Run 'ghostdesk -m <ID> logs' and check that the monitor compiled vdisplay.")
    print("")
    render_check(report)
    print("")
    if result["ok"]:
        print("Display setup PASS. The monitor session now has its sole primary display at (0, 0).")
    if result["permissions_pending"]:
        print("Display is configured, but permissions still need attention:")
        for line in permission_todo(args, report):
            print(f"  {line}")
    print(f"Next: ghostdesk -m {monitor} automation test")
    return 0 if result["ok"] else 1


def _format_target(value: float) -> str:
    value = float(value)
    return str(int(value)) if value.is_integer() else f"{value:g}"


def probe_click_targets(args, monitor: int, target_values: list[str] | None = None,
                        click_timeout: float = 10.0) -> tuple[dict | None, str]:
    """Run the click probe inside an online monitor. Returns (result, error)."""
    clickprobe = installed_helper(args.global_dir, "ghostdesk-clickprobe")
    gclick = installed_helper(args.global_dir, "gclick")
    env_path = Path(args.global_dir) / "monitors" / f"m{monitor}" / "display.env"
    expected = expected_from_display_env(env_path)
    width = int(expected["width"])
    height = int(expected["height"])
    try:
        targets = parse_targets(target_values, [(0.0, 0.0), (float(width // 2), float(height // 2))])
    except ValueError as exc:
        return None, str(exc)
    for x, y in targets:
        if x < 0 or y < 0 or x >= width or y >= height:
            return None, (f"Target {_format_target(x)},{_format_target(y)} is outside the configured "
                          f"display {width}x{height}.")

    result_path = Path(args.global_dir) / "monitors" / f"m{monitor}" / "workspace" / ".automation-clickprobe.json"
    try:
        result_path.parent.mkdir(parents=True, exist_ok=True)
        if result_path.exists():
            result_path.unlink()
    except OSError as exc:
        return None, f"Could not prepare the result path: {exc}"
    targets_arg = ";".join(f"{_format_target(x)},{_format_target(y)}" for x, y in targets)
    inner = " ".join([
        shlex.quote(str(clickprobe)),
        "--gclick", shlex.quote(str(gclick)),
        "--targets", shlex.quote(targets_arg),
        "--timeout", str(int(click_timeout)),
        "--result", shlex.quote(str(result_path)),
    ])
    data, _returncode, error = run_monitor_json_command(args, monitor, inner, timeout=float(click_timeout) + 25)
    if data is None and result_path.is_file():
        try:
            data = json.loads(result_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = None
    if data is None:
        return None, error or "The click probe did not return a result."
    return {
        "schema_version": 1,
        "tool": "ghostdesk-automation",
        "command": "test",
        "ok": bool(data.get("pass")),
        "monitor": monitor,
        "targets": [{"x": _number(x), "y": _number(y)} for x, y in targets],
        "clickprobe": data,
    }, ""


def render_test_result(result: dict) -> None:
    monitor = result.get("monitor")
    data = result.get("clickprobe", {})
    targets = result.get("targets", [])
    passed = bool(result.get("ok"))
    print(f"== Synthetic click test: Monitor {monitor} ==")
    screen = data.get("screen", {})
    print("Window:  full-screen GhostDesk click probe inside the monitor's own Aqua session")
    print(f"Screen:  {screen.get('width')}x{screen.get('height')} "
          f"origin=({screen.get('origin_x')}, {screen.get('origin_y')}) "
          f"main={'yes' if screen.get('main') else 'no'} "
          f"pixels={screen.get('pixel_width')}x{screen.get('pixel_height')} "
          f"refresh={screen.get('refresh_hz')} Hz scale={screen.get('scale')}x")
    print("Targets: " + ", ".join(f"({_format_target(t.get('x', 0))}, {_format_target(t.get('y', 0))})"
                                  for t in targets))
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


def cmd_test(args) -> int:
    monitor, error = resolve_target_monitor(args)
    if monitor is None:
        return fail(args, error, 2)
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
        return fail(args, f"Monitor {monitor} is offline. Run 'ghostdesk -m {monitor} boot' first "
                          f"(or run 'ghostdesk automation start').", 2)
    result, error = probe_click_targets(args, monitor, args.target, args.timeout)
    if result is None:
        return fail(args, error, 2)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result["ok"] else 1
    render_test_result(result)
    return 0 if result["ok"] else 1


def missing_helpers(global_dir: str) -> list[str]:
    required = ("ghostdesk-automation", "ghostdesk-permissions", "vdisplay", "ghostdesk-clickprobe", "gclick")
    missing = []
    for name in required:
        path = installed_helper(global_dir, name)
        if not path.is_file() or (name != "ghostdesk-automation" and not os.access(path, os.X_OK)):
            missing.append(name)
    return missing


def _emit(args, text: str = "", end: str = "\n") -> None:
    stream = sys.stderr if getattr(args, "json", False) else sys.stdout
    print(text, file=stream, end=end, flush=True)


def can_prompt(args) -> bool:
    return bool(not getattr(args, "json", False) and not getattr(args, "no_input", False)
                and sys.stdin.isatty())


def ensure_monitor_for_start(args, width: int, height: int, emit) -> tuple[int | None, bool, str]:
    """Use -m or the existing default monitor; create Monitor 1 when none exists."""
    if getattr(args, "monitor", None):
        if args.monitor <= 0:
            return None, False, "Monitor 0 is your host desktop. Omit -m to create or reuse a virtual monitor."
        if not monitor_exists(args.global_dir, args.monitor):
            return None, False, (f"Monitor {args.monitor} does not exist. Run 'ghostdesk monitors', "
                                 "or omit -m to let automation start pick or create one.")
        emit(f"Using existing Monitor {args.monitor}.")
        return args.monitor, False, ""
    existing = default_monitor_id(args.global_dir)
    if existing is not None:
        emit(f"Using existing Monitor {existing}.")
        return existing, False, ""
    before = set(list_monitor_ids(args.global_dir))
    cmd = ["monitor", "create", "--resolution", f"{width}x{height}", "--profile", args.profile,
           "--name", args.name, "--random-password"]
    try:
        proc = run_cli(args, *cmd, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, False, f"Could not create a monitor: {exc}"
    new_ids = [mid for mid in list_monitor_ids(args.global_dir) if mid not in before]
    monitor = min(new_ids) if new_ids else None
    if monitor is None:
        match = re.search(r"Created Monitor (\d+)", proc.stdout or "")
        if match:
            monitor = int(match.group(1))
    output = combined_output(proc)
    if proc.returncode != 0 or monitor is None:
        detail = output or "monitor create failed without output"
        return None, False, f"Could not create a monitor:\n{detail}"
    emit(f"Created Monitor {monitor} '{args.name}' through the RAM gate.")
    return monitor, True, ""


def ensure_login_password(args, monitor: int, emit) -> tuple[str, str, str]:
    """Return (kind, password, error). Sets a random saved password only when none exists."""
    kind, password = read_login_password(args.global_dir, monitor)
    if kind != "none":
        return kind, password, ""
    user = monitor_user(args.global_dir, monitor)
    emit(f"Monitor {monitor} has no saved login password. Setting a random one for {user}...")
    try:
        proc = run_cli(args, "monitor", "password", str(monitor), "--reset", "--random", timeout=300)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "none", "", f"Could not set a login password for Monitor {monitor}: {exc}"
    kind, password = read_login_password(args.global_dir, monitor)
    if proc.returncode == 0 and kind != "none":
        return kind, password, ""
    detail = combined_output(proc)
    return "none", "", detail or (f"Could not set a login password for Monitor {monitor}. "
                                     f"Run: ghostdesk monitor password {monitor} --reset --random")


def sign_in_text(global_dir: str, monitor: int, kind: str, password: str) -> str:
    user = monitor_user(global_dir, monitor)
    if kind == "mac":
        secret = "your Mac login password"
    elif kind == "stored" and password:
        secret = password
    else:
        secret = f"(not set; run: ghostdesk monitor password {monitor} --reset --random)"
    return (f"Sign in to Monitor {monitor} in the Screen Sharing window that opens:\n"
            f"  Username: {user}\n"
            f"  Password: {secret}\n"
            f"Choose \"Log In\" (not \"Share Display\") if asked. The viewer belongs to Monitor {monitor}; "
            f"your host desktop stays yours.")


def ensure_monitor_online(args, monitor: int, wait_seconds: float, on_boot=None) -> tuple[bool, bool, str]:
    """Start an offline monitor and wait for sign-in. Returns (online, booted_now, error)."""
    data, error = get_monitor_status_data(args, monitor)
    if data is None:
        return False, False, error
    if data.get("online"):
        return True, False, ""
    try:
        proc = subprocess.Popen(
            [args.ghostdesk, "-m", str(monitor), "boot"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=gd_env(args),
        )
    except OSError as exc:
        return False, False, f"Could not start Monitor {monitor}: {exc}"

    if on_boot is not None:
        time.sleep(min(0.4, START_POLL_SECONDS))
        if proc.poll() is None:
            on_boot()

    deadline = time.time() + max(float(wait_seconds), 1.0)
    boot_output = ""
    boot_read = False
    hard_failure = ""
    online = False
    last_status_error = ""
    while time.time() < deadline:
        time.sleep(START_POLL_SECONDS)
        data, status_error = get_monitor_status_data(args, monitor)
        if data is not None and data.get("online"):
            online = True
            break
        if data is None:
            last_status_error = status_error
        if proc.poll() is not None and not boot_read:
            boot_read = True
            try:
                boot_output = (proc.stdout.read() if proc.stdout else "") or ""
            except (OSError, ValueError):
                boot_output = ""
            if any(marker in boot_output for marker in HARD_BOOT_FAILURES):
                hard_failure = boot_output.strip()
                break

    if online:
        if proc.poll() is None:
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
    else:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        if not boot_read and proc.stdout is not None:
            try:
                boot_output = proc.stdout.read() or ""
            except (OSError, ValueError):
                boot_output = ""
    if proc.stdout is not None:
        try:
            proc.stdout.close()
        except OSError:
            pass
    if online:
        return True, True, ""
    if hard_failure:
        return False, True, hard_failure
    detail = boot_output.strip()
    message = (f"Timed out after {wait_seconds:g}s waiting for Monitor {monitor} to come online. "
               f"Sign in in the viewer window, then run the same command again to resume.")
    if last_status_error and not detail:
        message += f" Last status error: {last_status_error}"
    if detail:
        message += f"\n{detail}"
    return False, True, message


def viewer_is_visible(data: dict | None) -> bool:
    return "VISIBLE" in str((data or {}).get("viewer", "")).upper()


def open_viewer(args, monitor: int, emit) -> bool:
    try:
        proc = run_cli(args, "-m", str(monitor), "view", timeout=25)
    except (OSError, subprocess.TimeoutExpired) as exc:
        emit(f"Could not open the viewer automatically: {exc}. Press F9 or run: ghostdesk -m {monitor} view")
        return False
    if proc.returncode != 0:
        detail = combined_output(proc)
        emit(f"Could not open the viewer automatically. Press F9 or run: ghostdesk -m {monitor} view"
             + (f"\n  {detail}" if detail else ""))
        return False
    return True


def hide_viewer(args, monitor: int, emit) -> bool:
    data, _error = get_monitor_status_data(args, monitor)
    if data is not None and not viewer_is_visible(data):
        return False
    try:
        proc = run_cli(args, "-m", str(monitor), "hide", timeout=25)
    except (OSError, subprocess.TimeoutExpired) as exc:
        emit(f"Note: could not hide the viewer automatically: {exc}. Press F9 or run: ghostdesk -m {monitor} hide")
        return False
    if proc.returncode == 0:
        emit(f"Viewer hidden. Monitor {monitor} keeps running in the background.")
        return True
    detail = combined_output(proc)
    emit(f"Note: could not hide the viewer automatically. Press F9 or run: ghostdesk -m {monitor} hide"
         + (f"\n  {detail}" if detail else ""))
    return False


def permission_help_text(args, monitor: int) -> str:
    perm_helper = installed_helper(args.global_dir, "ghostdesk-permissions")
    gclick = installed_helper(args.global_dir, "gclick")
    return "\n".join([
        f"Enable these in Monitor {monitor}'s own Privacy & Security lists (not on your host):",
        "  Accessibility      -> ghostdesk-permissions, gclick, and your macro's app or terminal",
        "  Input Monitoring   -> ghostdesk-permissions, and anything that listens for input",
        "  Screen Recording   -> ghostdesk-permissions, and anything that captures the screen",
        "Click + in a list, press Cmd+Shift+G, then paste the helper path:",
        f"  {perm_helper}",
        f"  {gclick}",
        "If a grant does not stick, add /bin/zsh in the monitor's lists too (the helper runs under the monitor runner shell).",
    ])


def open_permission_panes(args, monitor: int, viewer_open: bool, emit) -> bool:
    data, _error = get_monitor_status_data(args, monitor)
    if data is not None:
        viewer_open = viewer_is_visible(data)
    if not viewer_open:
        viewer_open = open_viewer(args, monitor, emit)
        if viewer_open:
            time.sleep(0.6)
    try:
        run_cli(args, "-m", str(monitor), "permissions", timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        emit(f"Could not open the permission panes automatically: {exc}")
    return viewer_open


def make_workspace_executable(global_dir: str, monitor: int, relative_path: str) -> bool:
    """Set the executable bit from the host, which owns the pushed copy.

    macOS refuses chmod from another user even with a write ACL, so setting the
    bit here lets the monitor user run the pushed macro directly.
    """
    path = Path(global_dir) / "monitors" / f"m{monitor}" / "workspace" / relative_path
    try:
        path.chmod(path.stat().st_mode | 0o111)
        return bool(path.stat().st_mode & 0o111)
    except OSError:
        return False


def macro_workspace_command(args, monitor: int, macro: str, macro_args: list[str],
                            emit) -> tuple[dict | None, str, int]:
    """Copy a local file or folder into the monitor, or accept a command as-is."""
    src = Path(os.path.expanduser(macro))
    suffix = "".join(" " + shlex.quote(a) for a in macro_args)
    if not src.exists():
        emit(f"'{macro}' is not a path on this Mac, so it runs as a command inside Monitor {monitor}.")
        return {"source": macro, "workspace_path": None, "inner_command": macro + suffix}, "", 0
    name = src.name
    if not name:
        return None, f"Cannot work out a file name for '{macro}'.", 2
    dest_sub = f"macro/{name}"
    try:
        proc = run_cli(args, "-m", str(monitor), "push", str(src), dest_sub, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"Could not copy '{macro}' into Monitor {monitor}: {exc}", 2
    if proc.returncode != 0:
        return None, f"Could not copy '{macro}' into Monitor {monitor}: {combined_output(proc)}", 2
    if src.is_dir():
        entry = None
        same_name = src / name
        if same_name.is_file():
            entry = name
        else:
            try:
                candidates = sorted(child.name for child in src.iterdir()
                                    if child.is_file() and os.access(child, os.X_OK))
            except OSError:
                candidates = []
            if len(candidates) == 1:
                entry = candidates[0]
        if entry is None:
            try:
                files = sorted(p.name for p in src.iterdir() if p.is_file())[:12]
            except OSError:
                files = []
            listing = ", ".join(files) if files else "(no files)"
            return None, (
                f"Copied the folder into Monitor {monitor}'s workspace at {dest_sub}/, but could not pick one "
                f"entry point. Run the entry directly, for example: ghostdesk -m {monitor} exec "
                f"{shlex.quote('./' + dest_sub + '/<entry>')}. Top-level files: {listing}."
            ), 2
        rel = f"{dest_sub}/{entry}"
    else:
        rel = dest_sub
    quoted = shlex.quote("./" + rel)
    if make_workspace_executable(args.global_dir, monitor, rel):
        inner = f"{quoted}{suffix}"
    else:
        emit(f"Could not mark {rel} executable from the host; trying inside Monitor {monitor}.")
        inner = f"chmod +x {quoted} && {quoted}{suffix}"
    return {"source": str(src), "workspace_path": rel, "inner_command": inner}, "", 0


def run_macro_in_monitor(args, monitor: int, macro: str, macro_args: list[str],
                         background: bool = False, emit=None) -> tuple[dict | None, str, int]:
    if emit is None:
        emit = lambda *_a, **_k: None  # noqa: E731
    prepared, error, code = macro_workspace_command(args, monitor, macro, macro_args, emit)
    if prepared is None:
        return None, error, code
    inner = prepared["inner_command"]
    base = {"source": prepared["source"], "workspace_path": prepared["workspace_path"], "command": inner}
    if background:
        job = RUN_JOB_NAME
        try:
            run_cli(args, "-m", str(monitor), "stop", "--job", job, timeout=20)
        except (OSError, subprocess.TimeoutExpired):
            pass
        try:
            proc = run_cli(args, "-m", str(monitor), "start", "--job", job, inner, timeout=40)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return None, f"Could not start the macro as a background job in Monitor {monitor}: {exc}", 1
        output = combined_output(proc)
        result = {"mode": "background", "ok": proc.returncode == 0, "job": job, **base, "output": output}
        if not result["ok"] and not output:
            result["output"] = "The background job did not start."
        return result, "", 0 if result["ok"] else 1
    try:
        proc = _run([args.ghostdesk, "-m", str(monitor), "exec", inner], timeout=615, env=gd_env(args))
    except subprocess.TimeoutExpired:
        return None, (f"The macro did not finish in 10 minutes in Monitor {monitor}. For long-running macros use: "
                      f"ghostdesk -m {monitor} automation run --background {shlex.quote(macro)}"), 1
    except OSError as exc:
        return None, f"Could not run the macro in Monitor {monitor}: {exc}", 1
    output = combined_output(proc)
    result = {"mode": "foreground", "ok": proc.returncode == 0, "exit_code": proc.returncode, **base,
              "output": output}
    return result, "", 0 if result["ok"] else 1


def _start_result(monitor: int, created: bool, width: int, height: int, verified: bool,
                  setup_result: dict, pending_permissions: list[str], permission_skipped: bool,
                  click_result: dict | None, viewer_hidden: bool, macro_result: dict | None) -> dict:
    display_ok = bool(setup_result and setup_result.get("ok"))
    ok = bool(verified and (macro_result is None or bool(macro_result.get("ok"))))
    if verified:
        next_steps = [
            f"ghostdesk -m {monitor} automation run /path/to/your-macro",
            f"ghostdesk -m {monitor} exec \"<command>\"",
        ]
    else:
        next_steps = [
            f"ghostdesk -m {monitor} view",
            f"ghostdesk -m {monitor} permissions",
            f"ghostdesk automation start --resolution {width}x{height}",
        ]
    return {
        "schema_version": 1,
        "tool": "ghostdesk-automation",
        "command": "start",
        "ok": ok,
        "verified": bool(verified),
        "monitor": monitor,
        "created": bool(created),
        "resolution": f"{width}x{height}",
        "refresh_hz": AUTOMATION_REFRESH,
        "hidpi": False,
        "hdr": "off (virtual displays do not expose HDR)",
        "display": setup_result,
        "permissions": {
            "ok": bool(display_ok and not pending_permissions),
            "pending": list(pending_permissions),
            "skipped": bool(permission_skipped),
        },
        "click_test": click_result,
        "viewer_hidden": bool(viewer_hidden),
        "macro": macro_result,
        "next": next_steps,
    }


def cmd_run(args) -> int:
    monitor, error = resolve_target_monitor(args)
    if monitor is None:
        return fail(args, error, 2)
    online, error = get_monitor_status(args, monitor)
    if online is None:
        return fail(args, error, 2)
    if not online:
        return fail(args, f"Monitor {monitor} is offline. Run 'ghostdesk -m {monitor} boot' first, "
                          f"or run 'ghostdesk automation start'.", 2)
    macro_args = list(getattr(args, "macro_args", None) or [])
    if macro_args and macro_args[0] == "--":
        macro_args = macro_args[1:]

    def emit(text: str = "", end: str = "\n") -> None:
        if not args.json:
            print(text, file=sys.stderr, end=end, flush=True)

    result, error, code = run_macro_in_monitor(args, monitor, args.macro, macro_args,
                                               bool(getattr(args, "background", False)), emit)
    if result is None:
        return fail(args, error, code or 1)
    exit_code = 0
    if not result["ok"]:
        raw_code = int(result.get("exit_code") or 1)
        exit_code = raw_code if 1 <= raw_code <= 255 else 1
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return exit_code
    if result["mode"] == "background":
        if result.get("output"):
            print(result["output"])
        if result["ok"]:
            print(f"Follow its output: ghostdesk -m {monitor} logs --job {result['job']} --recent")
            print(f"Keep streaming:    ghostdesk -m {monitor} logs --job {result['job']}")
    else:
        if result.get("output"):
            print(result["output"])
        if result["ok"]:
            emit(f"Macro finished with exit code 0 in Monitor {monitor}.")
        else:
            emit(f"Macro exited with code {result['exit_code']} in Monitor {monitor}.")
    return exit_code


def confirm_permissions(args, monitor: int, report: dict, interactive: bool,
                        viewer_open: bool, emit) -> tuple[list[str], bool, bool, dict]:
    """Guide permission grants in the monitor. Returns (pending, skipped, viewer_open, report)."""
    pending = pending_permission_names(report)
    if not pending:
        return [], False, viewer_open, report
    skipped = False
    if interactive:
        attempts = 0
        while pending and attempts < MAX_PROMPT_LOOPS:
            attempts += 1
            emit(f"Permissions missing in Monitor {monitor}: " + ", ".join(pending))
            emit(permission_help_text(args, monitor))
            viewer_open = open_permission_panes(args, monitor, viewer_open, emit)
            if viewer_open:
                emit("The monitor's System Settings panes are now open in the viewer window.")
            emit("Press Enter to re-check, or type s then Enter to skip for now: ", end="")
            try:
                answer = input().strip().lower()
            except EOFError:
                skipped = True
                break
            emit("")
            if answer in ("s", "skip"):
                skipped = True
                break
            fresh, _code, check_error = run_inside_check(args, monitor)
            if fresh is None:
                emit(f"Could not re-check permissions: {check_error}")
                break
            report = fresh
            pending = pending_permission_names(fresh)
        if pending:
            skipped = True
    else:
        emit(f"Permissions missing in Monitor {monitor}: " + ", ".join(pending))
        emit(permission_help_text(args, monitor))
        emit(f"Open the panes in the monitor: ghostdesk -m {monitor} permissions   "
             f"(show the viewer first with: ghostdesk -m {monitor} view)")
    return pending, skipped, viewer_open, report


def confirm_click_test(args, monitor: int, interactive: bool, viewer_open: bool,
                       emit) -> tuple[dict | None, bool]:
    attempts = 0
    click_result = None
    while True:
        attempts += 1
        emit("Running the click self-test inside the monitor...")
        click_result, click_error = probe_click_targets(args, monitor, None, 10.0)
        if click_result is None:
            emit(f"Click self-test error: {click_error}")
            break
        if click_result["ok"]:
            emit("Click test PASS: synthetic clicks land within 2 px at (0, 0) and the display center.")
            break
        message = (click_result.get("clickprobe") or {}).get("message") or "Click self-test failed."
        emit(f"Click self-test FAILED: {message}")
        if not interactive or attempts >= 6:
            break
        emit(permission_help_text(args, monitor))
        viewer_open = open_permission_panes(args, monitor, viewer_open, emit)
        emit("Enable gclick under Accessibility in the monitor if it is missing. "
             "Press Enter to retry, or type s then Enter to skip: ", end="")
        try:
            answer = input().strip().lower()
        except EOFError:
            break
        emit("")
        if answer in ("s", "skip"):
            break
    return click_result, viewer_open


def run_start_macro(args, monitor: int, emit) -> tuple[dict, int]:
    emit(f"Copying and running your macro in Monitor {monitor}: {args.macro}")
    macro_result, macro_error, macro_code = run_macro_in_monitor(
        args, monitor, args.macro, [], bool(getattr(args, "background", False)), emit)
    if macro_result is None:
        emit(f"Macro error: {macro_error}")
        return {"ok": False, "error": macro_error}, macro_code or 1
    if not macro_result["ok"]:
        if macro_result["mode"] == "foreground":
            if macro_result.get("output"):
                emit(macro_result["output"])
            emit(f"Macro exited with code {macro_result['exit_code']} in Monitor {monitor}.")
            raw_code = int(macro_result.get("exit_code") or 1)
            return macro_result, raw_code if 1 <= raw_code <= 255 else 1
        emit(macro_result.get("output") or "The background macro job did not start.")
        return macro_result, 1
    if macro_result["mode"] == "foreground":
        if macro_result.get("output"):
            emit(macro_result["output"])
        emit("Macro finished with exit code 0.")
    else:
        emit(macro_result.get("output") or f"Job '{macro_result['job']}' started.")
        emit(f"Follow its output: ghostdesk -m {monitor} logs --job {macro_result['job']} --recent")
        emit(f"Keep streaming:    ghostdesk -m {monitor} logs --job {macro_result['job']}")
    return macro_result, 0


def emit_start_summary(args, monitor: int, width: int, height: int, verified: bool,
                       display_ok: bool, pending_permissions: list[str], emit) -> None:
    emit("")
    if verified:
        emit(f"Ready. Monitor {monitor} is set to {width}x{height} at {AUTOMATION_REFRESH} Hz, 1x, "
             f"with the main display at (0, 0).")
        emit("Permissions are granted and the click self-test passed.")
        if not getattr(args, "macro", None):
            emit(f"Run a macro from this Mac (copied in and run unchanged): ghostdesk -m {monitor} automation run /path/to/your-macro")
            emit(f"Run any command inside the monitor:                     ghostdesk -m {monitor} exec \"<command>\"")
        return
    if not display_ok:
        emit("Not verified yet: the display setup did not pass. Fix the items above "
             f"(ghostdesk -m {monitor} logs), then run the same start command again.")
    elif not pending_permissions:
        emit("Not verified yet: the click self-test did not pass. Inspect the viewer "
             f"(ghostdesk -m {monitor} view), check the display (ghostdesk -m {monitor} automation check), "
             "then run the same start command again.")
    if getattr(args, "macro", None):
        emit("Your macro was not started because verification did not pass.")


def cmd_start(args) -> int:
    try:
        width, height = normalize_resolution(args.resolution)
    except ValueError as exc:
        return fail(args, str(exc), 2)
    missing = missing_helpers(args.global_dir)
    if missing:
        return fail(args, "Missing installed helpers: " + ", ".join(missing) + ". Run ./install.sh on the Mac first "
                          "(Xcode Command Line Tools are needed for the native helpers).", 2)
    if getattr(args, "background", False) and not getattr(args, "macro", None):
        return fail(args, "--background works only with --macro. Add --macro PATH, or use "
                          "'ghostdesk automation run --background PATH'.", 2)

    def emit(text: str = "", end: str = "\n") -> None:
        _emit(args, text, end)

    interactive = can_prompt(args)
    created = viewer_open = viewer_hidden = False
    permission_skipped = False
    setup_result: dict | None = None
    click_result: dict | None = None
    macro_result: dict | None = None
    macro_exit = 0
    pending_permissions: list[str] = []
    display_ok = False

    emit("== GhostDesk automation start ==")
    host_displays, _source, _host_error = collect_displays(Path(args.global_dir) / "bin")
    if host_displays:
        shown = next((d for d in host_displays if d.get("main")), host_displays[0])
        emit(f"Host session, read-only: {len(host_displays)} display(s), main "
             f"{shown['logical_width']}x{shown['logical_height']} {shown['scale']} at "
             f"({shown['origin_x']}, {shown['origin_y']}). The macro runs in its own monitor session; "
             f"your host stays unchanged.")
    emit("")

    monitor, created, error = ensure_monitor_for_start(args, width, height, emit)
    if monitor is None:
        return fail(args, error, 2)

    online, error = get_monitor_status(args, monitor)
    if online is None:
        return fail(args, error, 2)
    if online:
        emit(f"Monitor {monitor} is online.")
        data, _status_error = get_monitor_status_data(args, monitor)
        viewer_open = viewer_is_visible(data)
    else:
        kind, password, error = ensure_login_password(args, monitor, emit)
        if error:
            return fail(args, error, 2)
        instructions = sign_in_text(args.global_dir, monitor, kind, password)

        def on_boot() -> None:
            emit(f"Starting Monitor {monitor} and opening its viewer (macOS may ask for your admin password)...")
            emit("")
            emit(instructions)
            emit("")
            emit(f"Waiting up to {args.wait:g}s for sign-in and the monitor session...")

        ok, booted, error = ensure_monitor_online(args, monitor, args.wait, on_boot)
        if not ok:
            return fail(args, error, 2)
        viewer_open = booted
        emit(f"Monitor {monitor} is online.")
    emit("")

    emit(f"Configuring the display: {width}x{height}, 1x, {AUTOMATION_REFRESH} Hz, HDR off...")
    setup_result, error = perform_display_setup(args, monitor, width, height)
    if setup_result is None:
        return fail(args, error, 2)
    display_ok = bool(setup_result["ok"])
    report = setup_result["check"]
    pending_permissions = pending_permission_names(report) if display_ok else []
    if display_ok:
        emit(f"Display PASS: {width}x{height}, 1x, {AUTOMATION_REFRESH} Hz, main display at (0, 0).")
    else:
        emit(f"Display setup FAILED for Monitor {monitor}.")
        failed = [c for c in report.get("checks", []) if c.get("group") == "display" and not c["ok"]]
        for check in failed:
            emit(f"  [FAIL] {check['name']}: {check['detail']}")
        if not failed:
            emit(f"  Live display state: {setup_result.get('display_state') or 'unknown'}")
        emit(f"Check the monitor logs: ghostdesk -m {monitor} logs")
    emit("")

    if display_ok:
        pending_permissions, permission_skipped, viewer_open, report = confirm_permissions(
            args, monitor, report, interactive, viewer_open, emit)
        setup_result["check"] = report
        setup_result["permissions_pending"] = pending_permissions
    if display_ok and not pending_permissions:
        emit(f"Permissions PASS in Monitor {monitor}.")
        emit("")
        click_result, viewer_open = confirm_click_test(args, monitor, interactive, viewer_open, emit)
    elif display_ok:
        emit("")
        emit("Not verified yet. Grant the missing permissions in the monitor's own System Settings, then run "
             f"the same command again to resume: ghostdesk automation start --resolution {width}x{height}")
    emit("")

    clicks_ok = bool(click_result and click_result["ok"])
    verified = bool(display_ok and not pending_permissions and clicks_ok)
    if verified and viewer_open:
        viewer_hidden = hide_viewer(args, monitor, emit)

    if verified and getattr(args, "macro", None):
        macro_result, macro_exit = run_start_macro(args, monitor, emit)

    result = _start_result(monitor, created, width, height, verified, setup_result,
                           pending_permissions, permission_skipped, click_result, viewer_hidden, macro_result)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0 if result["ok"] else (macro_exit or 1)

    emit_start_summary(args, monitor, width, height, verified, display_ok, pending_permissions, emit)
    if result["ok"]:
        return 0
    return macro_exit or 1


def fail(args, message: str, code: int = 2) -> int:
    if getattr(args, "json", False):
        print(json.dumps({"ok": False, "error": message}, indent=2))
    else:
        print(f"Error: {message}", file=sys.stderr)
    return code


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ghostdesk automation",
        description="Guided setup for running an existing macro on a clean 1x, 60 Hz display in a "
                    "GhostDesk monitor, plus display/permission audit and synthetic click self-test.",
    )
    sub = parser.add_subparsers(dest="command")

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--global-dir", default="/Users/Shared/ghostdesk", help=argparse.SUPPRESS)
        p.add_argument("--users-root", default="/Users", help=argparse.SUPPRESS)
        p.add_argument("--ghostdesk", default="ghostdesk", help=argparse.SUPPRESS)
        p.add_argument("--monitor", type=int, default=None, help=argparse.SUPPRESS)
        p.add_argument("--json", action="store_true", help="Print machine-readable JSON")

    start = sub.add_parser("start", aliases=["go", "quickstart"],
                           help="One guided command: create or reuse a monitor, sign in, set the display, "
                                "grant permissions, test clicks, hide the viewer, and optionally run a macro")
    common(start)
    start.add_argument("--resolution", "-r", default="1920x1080",
                       help="1920x1080 (1080p, default) or 1366x768 (768p), for lower rendering load")
    start.add_argument("--name", default=DEFAULT_MONITOR_NAME,
                       help=f"Name for a newly created monitor (default: {DEFAULT_MONITOR_NAME})")
    start.add_argument("--profile", choices=("light", "standard", "heavy"), default="standard",
                       help="RAM profile for a newly created monitor (default: standard)")
    start.add_argument("--wait", type=float, default=300.0,
                       help="Seconds to wait for first sign-in in the viewer (default: 300)")
    start.add_argument("--macro", metavar="PATH",
                       help="Local macro file or folder to copy into the monitor and run after verification")
    start.add_argument("--background", "-b", action="store_true",
                       help="With --macro, start it as background job 'macro' and return")
    start.add_argument("--no-input", action="store_true",
                       help="Never wait for Enter; report what is still missing and exit")

    run = sub.add_parser("run", help="Copy a macro (or run a command) inside the monitor's own session")
    common(run)
    run.add_argument("--background", "-b", action="store_true",
                     help="Run as background job 'macro' and return")
    run.add_argument("macro", metavar="PATH|COMMAND",
                     help="Local file or folder to copy in and run, or a command already inside the monitor")
    run.add_argument("macro_args", nargs=argparse.REMAINDER,
                     help="Arguments passed to the macro (put them after the path)")

    check = sub.add_parser("check", help="Read-only display topology and permission audit")
    common(check)
    check.add_argument("--inside", action="store_true", help=argparse.SUPPRESS)
    check.add_argument("--host", action="store_true", help=argparse.SUPPRESS)

    setup = sub.add_parser("setup", help="Set the default (or -m) monitor to 1x, 60 Hz, 1920x1080 or 1366x768")
    common(setup)
    setup.add_argument("--resolution", "-r", default="1920x1080",
                       help="1920x1080 (1080p, default) or 1366x768 (768p), for lower rendering load")

    test = sub.add_parser("test", help="Run the app-agnostic synthetic click self-test inside the default (or -m) monitor")
    common(test)
    test.add_argument("--target", action="append", metavar="X,Y",
                      help="Target coordinate in top-left pixels (repeatable; default: 0,0 and display center)")
    test.add_argument("--timeout", type=float, default=10.0, help="Seconds to wait for clicks (default 10)")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 2
    try:
        if args.command == "check":
            return cmd_check(args)
        if args.command == "setup":
            return cmd_setup(args)
        if args.command == "test":
            if args.timeout < 1.0 or args.timeout > 60.0:
                return fail(args, "--timeout must be 1 to 60 seconds.", 2)
            return cmd_test(args)
        if args.command in ("start", "go", "quickstart"):
            if args.wait < 5.0 or args.wait > 3600.0:
                return fail(args, "--wait must be 5 to 3600 seconds.", 2)
            return cmd_start(args)
        if args.command == "run":
            return cmd_run(args)
    except KeyboardInterrupt:
        print("", file=sys.stderr)
        return 130
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
