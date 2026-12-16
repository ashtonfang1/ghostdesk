#!/usr/bin/env python3
"""GhostDesk RAM guard — live host memory inspector and strict monitor planner.

Reads real hardware telemetry (no pip dependencies, standard library only):
  * sysctl -n hw.memsize / hw.pagesize / kern.memorystatus_vm_pressure_level
  * vm_stat (with the dynamic page size)
  * ps -axo uid=,rss= for Monitor 0 and each virtual monitor's isolated user
  * vdisplay --info (fallbacks: in-process CoreGraphics query, cached system_profiler)
  * /proc/meminfo on Linux (for development / testing only)

Commands:
  status   [--json]                 Host RAM, Monitor 0 and every virtual monitor
  monitor0 [--json]                 Monitor 0 (Original Session — Host Console)
  monitor  <ID> [--json]            One virtual monitor record
  plan     --resolution <WxH|preset> [--hidpi] [--profile light|standard|heavy]
           [--next-id N] [--json]   Pre-flight RAM calculation (exit 1 on refusal)
  plan     --monitor <ID> [--json]  Re-check an existing monitor's configuration

The RAM math (bytes use 1 GiB = 1024^3):
  needed = 1.15 GiB base Aqua session
         + width * height * (4 if hidpi else 1) * 4 bytes * 4 surfaces
         + 0.12 GiB RFB encoder overhead
         + profile allowance (light 0.65, standard 1.45, heavy 2.75 GiB)
  safe   = max(0, available - 2.00 GiB reserve - pending baseline of online monitors)
Refusal (exit 1): needed > safe OR kernel memory pressure level >= 2.
There is no --force flag.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

GIB = 1024 ** 3
BASE_SESSION_GIB = 1.15
RFB_GIB = 0.12
PROFILES = {"light": 0.65, "standard": 1.45, "heavy": 2.75}
RESERVE_GIB = 2.00
DEFAULT_GLOBAL_DIR = "/Users/Shared/ghostdesk"
PRESETS = {
    "720p": (1280, 720),
    "hd": (1280, 720),
    "900p": (1600, 900),
    "1080p": (1920, 1080),
    "fhd": (1920, 1080),
    "1440p": (2560, 1440),
    "qhd": (2560, 1440),
    "2k": (2560, 1440),
    "4k": (3840, 2160),
    "uhd": (3840, 2160),
    "ultrawide": (3440, 1440),
    "uw": (3440, 1440),
}
MIN_W, MIN_H = 640, 480
MAX_W, MAX_H = 7680, 4320
ENV_LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def find_cmd(name: str, fallbacks: list[str] | None = None) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for candidate in fallbacks or []:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def run_cmd(args: list[str], timeout: float = 4.0):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def round_gib(value: float) -> float:
    return round(float(value), 3)


def parse_resolution(spec: str) -> tuple[int, int]:
    key = (spec or "").strip().lower()
    if key in PRESETS:
        return PRESETS[key]
    m = re.fullmatch(r"(\d+)x(\d+)", key)
    if not m:
        raise ValueError(
            f"Invalid resolution '{spec}'. Use 720p, 900p, 1080p, 1440p, 4k, ultrawide, or WIDTHxHEIGHT."
        )
    w, h = int(m.group(1)), int(m.group(2))
    if w < MIN_W or h < MIN_H or w > MAX_W or h > MAX_H:
        raise ValueError(
            f"Resolution {w}x{h} is outside the supported range "
            f"({MIN_W}x{MIN_H} to {MAX_W}x{MAX_H})."
        )
    return w, h


def parse_env_file(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return data
    for line in text.splitlines():
        m = ENV_LINE_RE.match(line)
        if not m:
            continue
        key, raw = m.groups()
        raw = raw.strip()
        if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
            quote = raw[0]
            raw = raw[1:-1]
            if quote == '"':
                raw = (
                    raw.replace("\\\"", "\"")
                    .replace("\\\\", "\\")
                    .replace("\\$", "$")
                    .replace("\\`", "`")
                )
        data[key] = raw
    return data


def to_int(value, default: int = 0) -> int:
    try:
        return int(str(value).strip(), 10)
    except (TypeError, ValueError):
        return default


def truthy(value) -> bool:
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


# --------------------------------------------------------------------------
# Hardware telemetry
# --------------------------------------------------------------------------

def _proc_meminfo() -> dict[str, int]:
    info: dict[str, int] = {}
    try:
        text = Path("/proc/meminfo").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return info
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        m = re.search(r"(\d+)", rest.replace(",", ""))
        if m:
            info[key.strip()] = int(m.group(1)) * 1024  # kB -> bytes
    return info


def _sysctl_value(sysctl: str | None, key: str) -> str:
    if not sysctl:
        return ""
    proc = run_cmd([sysctl, "-n", key], timeout=3)
    if proc is not None and proc.returncode == 0:
        return proc.stdout.strip()
    return ""


def _parse_swap_size(num: str, unit: str) -> float:
    unit = (unit or "B").upper()
    mult = {"B": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}.get(unit, 1)
    try:
        return float(num) * mult / GIB
    except ValueError:
        return 0.0


def _parse_swapusage(raw: str) -> dict:
    out = {"raw": raw.strip(), "total_gib": 0.0, "used_gib": 0.0}
    m_total = re.search(r"total\s*=\s*([0-9.]+)\s*([KMGTB])", raw, re.I)
    m_used = re.search(r"used\s*=\s*([0-9.]+)\s*([KMGTB])", raw, re.I)
    if m_total:
        out["total_gib"] = round(_parse_swap_size(m_total.group(1), m_total.group(2)), 3)
    if m_used:
        out["used_gib"] = round(_parse_swap_size(m_used.group(1), m_used.group(2)), 3)
    return out


def _parse_vm_stat(text: str) -> dict[str, int]:
    vals: dict[str, int] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, rest = line.split(":", 1)
        m = re.search(r"(\d+)", rest.replace(",", ""))
        if m:
            vals[key.strip()] = int(m.group(1))
    return vals


def host_memory() -> dict:
    """Read live host memory telemetry."""
    sysctl = find_cmd("sysctl", ["/usr/sbin/sysctl", "/sbin/sysctl"])
    meminfo = _proc_meminfo()

    total_bytes = 0
    source = ""
    raw_memsize = _sysctl_value(sysctl, "hw.memsize")
    if raw_memsize.isdigit() and int(raw_memsize) > 0:
        total_bytes = int(raw_memsize)
        source = "sysctl"
    elif meminfo.get("MemTotal"):
        total_bytes = meminfo["MemTotal"]
        source = "proc_meminfo"

    pagesize = 0
    raw_pagesize = _sysctl_value(sysctl, "hw.pagesize")
    if raw_pagesize.isdigit() and int(raw_pagesize) > 0:
        pagesize = int(raw_pagesize)

    used_bytes = 0
    available_bytes = 0
    mem_source = "unavailable"
    vm_stat = find_cmd("vm_stat", ["/usr/bin/vm_stat"])
    vm_parsed: dict[str, int] = {}
    vm_text = ""
    if vm_stat:
        proc = run_cmd([vm_stat], timeout=4)
        if proc is not None and proc.returncode == 0 and proc.stdout.strip():
            vm_text = proc.stdout
            vm_parsed = _parse_vm_stat(vm_text)
    if pagesize <= 0 and vm_text:
        m = re.search(r"page size of (\d+) bytes", vm_text)
        if m and int(m.group(1)) > 0:
            pagesize = int(m.group(1))
    if pagesize <= 0:
        try:
            pagesize = os.sysconf("SC_PAGE_SIZE")
        except (AttributeError, ValueError, OSError):
            pagesize = 4096
    if pagesize <= 0:
        pagesize = 4096
    if vm_parsed and total_bytes > 0:
        active = vm_parsed.get("Pages active", 0)
        purgeable = vm_parsed.get("Pages purgeable", 0)
        wired = vm_parsed.get("Pages wired down", 0)
        compressor = vm_parsed.get("Pages occupied by compressor", 0)
        used_pages = max(0, active - purgeable) + wired + compressor
        used_bytes = used_pages * pagesize
        if used_bytes > total_bytes:
            used_bytes = total_bytes
        available_bytes = total_bytes - used_bytes
        mem_source = "vm_stat"
    elif meminfo and total_bytes > 0:
        mem_total = meminfo.get("MemTotal", 0)
        if mem_total > 0:
            avail = meminfo.get("MemAvailable")
            if avail is None:
                avail = (
                    meminfo.get("MemFree", 0)
                    + meminfo.get("Buffers", 0)
                    + meminfo.get("Cached", 0)
                )
            available_bytes = int(total_bytes * min(1.0, max(0.0, avail / mem_total)))
            used_bytes = total_bytes - available_bytes
            mem_source = "proc_meminfo"
    else:
        # Last resort: no telemetry. Be conservative and assume half is used.
        available_bytes = int(total_bytes * 0.5)
        used_bytes = total_bytes - available_bytes

    # Kernel memory pressure level: 1 normal, 2 warning, 4 critical.
    pressure_level = 1
    raw_pressure = _sysctl_value(sysctl, "kern.memorystatus_vm_pressure_level")
    if raw_pressure.isdigit():
        pressure_level = int(raw_pressure)
    if pressure_level >= 4:
        pressure_label = "CRITICAL"
    elif pressure_level >= 2:
        pressure_label = "WARN"
    else:
        pressure_label = "NORMAL"

    # Swap usage.
    raw_swap = _sysctl_value(sysctl, "vm.swapusage")
    if raw_swap:
        swap = _parse_swapusage(raw_swap)
    elif meminfo:
        total_swap = meminfo.get("SwapTotal", 0)
        free_swap = meminfo.get("SwapFree", 0)
        swap = {
            "raw": "",
            "total_gib": round(total_swap / GIB, 3),
            "used_gib": round(max(0, total_swap - free_swap) / GIB, 3),
        }
    else:
        swap = {"raw": "", "total_gib": 0.0, "used_gib": 0.0}
    if not swap.get("raw") and swap.get("total_gib"):
        swap["raw"] = (
            f"total = {swap['total_gib']:.2f}G used = {swap['used_gib']:.2f}G"
        )

    return {
        "total_bytes": total_bytes,
        "total_gib": round_gib(total_bytes / GIB) if total_bytes else 0.0,
        "used_bytes": used_bytes,
        "used_gib": round_gib(used_bytes / GIB),
        "available_bytes": available_bytes,
        "available_gib": round_gib(available_bytes / GIB),
        "pagesize": pagesize,
        "pressure_level": pressure_level,
        "pressure": pressure_label,
        "swap": swap,
        "source": source,
        "memory_source": mem_source,
    }


def read_rss_by_uid() -> dict[int, int]:
    """Return {uid: resident bytes} from ps -axo uid=,rss= (RSS is in KiB)."""
    ps = find_cmd("ps", ["/bin/ps"])
    totals: dict[int, int] = {}
    if not ps:
        return totals
    proc = run_cmd([ps, "-axo", "uid=,rss="], timeout=5)
    if proc is None or proc.returncode != 0:
        return totals
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        uid_s, rss_s = parts[0], parts[1]
        if not uid_s.isdigit() or not rss_s.isdigit():
            continue
        uid = int(uid_s)
        totals[uid] = totals.get(uid, 0) + int(rss_s) * 1024
    return totals


def uid_for_user(user: str) -> int | None:
    if not user or not re.fullmatch(r"[A-Za-z0-9_.-]+", user):
        return None
    id_bin = find_cmd("id", ["/usr/bin/id", "/bin/id"])
    if id_bin:
        proc = run_cmd([id_bin, "-u", user], timeout=2)
        if proc is not None and proc.returncode == 0 and proc.stdout.strip().isdigit():
            return int(proc.stdout.strip())
    return None


def console_user() -> str:
    stat = find_cmd("stat", ["/usr/bin/stat", "/bin/stat"])
    if stat:
        proc = run_cmd([stat, "-f", "%Su", "/dev/console"], timeout=2)
        if proc is not None and proc.returncode == 0:
            user = proc.stdout.strip()
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", user):
                return user
    id_bin = find_cmd("id", ["/usr/bin/id", "/bin/id"])
    if id_bin:
        proc = run_cmd([id_bin, "-un"], timeout=2)
        if proc is not None and proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    return os.environ.get("USER", "unknown")


# --------------------------------------------------------------------------
# Monitor 0 (Original Session — Host Console)
# --------------------------------------------------------------------------

def parse_vdisplay_info(text: str) -> list[dict]:
    displays: list[dict] = []
    pattern = re.compile(
        r"\[(\d+)\]\s+displayID=(\d+).*?main=(yes|no).*?"
        r"logical=(\d+)x(\d+).*?pixels=(\d+)x(\d+)"
    )
    for m in pattern.finditer(text):
        idx, did, main, lw, lh, pw, ph = m.groups()
        displays.append({
            "index": int(idx),
            "display_id": int(did),
            "main": main == "yes",
            "logical": f"{int(lw)}x{int(lh)}",
            "pixels": f"{int(pw)}x{int(ph)}",
            "resolution": f"{int(pw)}x{int(ph)}" if int(pw) else f"{int(lw)}x{int(lh)}",
        })
    return displays


def parse_system_profiler(text: str) -> list[dict]:
    displays: list[dict] = []
    for m in re.finditer(r"Resolution:\s*(\d+)\s*x\s*(\d+)", text):
        w, h = int(m.group(1)), int(m.group(2))
        displays.append({
            "index": len(displays),
            "display_id": 0,
            "main": len(displays) == 0,
            "logical": f"{w}x{h}",
            "pixels": f"{w}x{h}",
            "resolution": f"{w}x{h}",
        })
    return displays


def _cg_displays() -> list[dict]:
    """Read active displays in-process through CoreGraphics (fast, read-only)."""
    if sys.platform != "darwin":
        return []
    try:
        import ctypes

        class CGPoint(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

        class CGSize(ctypes.Structure):
            _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]

        class CGRect(ctypes.Structure):
            _fields_ = [("origin", CGPoint), ("size", CGSize)]

        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cg.CGGetActiveDisplayList.argtypes = [
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_uint32),
        ]
        cg.CGGetActiveDisplayList.restype = ctypes.c_int32
        cg.CGDisplayBounds.argtypes = [ctypes.c_uint32]
        cg.CGDisplayBounds.restype = CGRect
        cg.CGDisplayPixelsWide.argtypes = [ctypes.c_uint32]
        cg.CGDisplayPixelsWide.restype = ctypes.c_size_t
        cg.CGDisplayPixelsHigh.argtypes = [ctypes.c_uint32]
        cg.CGDisplayPixelsHigh.restype = ctypes.c_size_t
        cg.CGDisplayIsMain.argtypes = [ctypes.c_uint32]
        cg.CGDisplayIsMain.restype = ctypes.c_uint32

        count = ctypes.c_uint32(0)
        if cg.CGGetActiveDisplayList(0, None, ctypes.byref(count)) != 0 or count.value == 0:
            return []
        ids = (ctypes.c_uint32 * count.value)()
        listed = ctypes.c_uint32(count.value)
        if cg.CGGetActiveDisplayList(count.value, ids, ctypes.byref(listed)) != 0:
            return []
        displays: list[dict] = []
        for i in range(min(count.value, listed.value)):
            did = int(ids[i])
            bounds = cg.CGDisplayBounds(did)
            lw = int(round(bounds.size.width))
            lh = int(round(bounds.size.height))
            pw = int(cg.CGDisplayPixelsWide(did))
            ph = int(cg.CGDisplayPixelsHigh(did))
            if lw <= 0 or lh <= 0:
                lw, lh = pw, ph
            displays.append({
                "index": i,
                "display_id": did,
                "main": bool(cg.CGDisplayIsMain(did)),
                "logical": f"{lw}x{lh}",
                "pixels": f"{pw}x{ph}" if pw and ph else f"{lw}x{lh}",
                "resolution": f"{pw}x{ph}" if pw and ph else f"{lw}x{lh}",
            })
        return displays
    except Exception:  # noqa: BLE001 - read-only best-effort probe
        return []


def _display_cache_file() -> Path:
    return Path(tempfile.gettempdir()) / f"ghostdesk-displays-{os.getuid()}.json"


def _read_display_cache(path: Path, max_age: float = 30.0) -> list[dict] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        age = time.time() - float(data.get("saved_at", 0))
        displays = data.get("displays")
        if 0 <= age <= max_age and isinstance(displays, list):
            return displays
    except (OSError, ValueError, TypeError):
        pass
    return None


def _write_display_cache(path: Path, displays: list[dict]) -> None:
    try:
        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"saved_at": time.time(), "displays": displays}), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def monitor0_displays(global_dir: Path) -> tuple[list[dict], str]:
    candidates: list[str] = []
    local_vd = global_dir / "bin" / "vdisplay"
    if local_vd.is_file() and os.access(local_vd, os.X_OK):
        candidates.append(str(local_vd))
    path_vd = shutil.which("vdisplay")
    if path_vd and path_vd not in candidates:
        candidates.append(path_vd)
    for candidate in candidates:
        proc = run_cmd([candidate, "--info"], timeout=3)
        if proc is not None and proc.returncode == 0 and proc.stdout.strip():
            parsed = parse_vdisplay_info(proc.stdout)
            if parsed or "Active displays" in proc.stdout:
                return parsed, "vdisplay"
    displays = _cg_displays()
    if displays:
        return displays, "coregraphics"
    sp = find_cmd("system_profiler", ["/usr/sbin/system_profiler", "/usr/bin/system_profiler"])
    if sp:
        cache_file = _display_cache_file()
        cached = _read_display_cache(cache_file)
        if cached is not None:
            return cached, "system_profiler" if cached else "unavailable"
        # Keep this below the web server's 8 s snapshot timeout so the result
        # can be cached instead of leaving every poll to wait again.
        proc = run_cmd([sp, "SPDisplaysDataType"], timeout=3)
        parsed: list[dict] = []
        if proc is not None and proc.returncode == 0 and proc.stdout.strip():
            parsed = parse_system_profiler(proc.stdout)
        _write_display_cache(cache_file, parsed)
        if parsed:
            return parsed, "system_profiler"
    return [], "unavailable"


def summarize_displays(displays: list[dict]) -> str:
    if not displays:
        return "display info unavailable"
    parts = []
    for d in displays:
        res = d.get("resolution") or "unknown"
        parts.append(f"{res} (main)" if d.get("main") else res)
    noun = "display" if len(displays) == 1 else "displays"
    return f"{len(displays)} {noun}: " + ", ".join(parts)


def monitor0_info(global_dir: Path, rss_map: dict[int, int] | None = None,
                  cache: dict | None = None) -> dict:
    if rss_map is None:
        rss_map = read_rss_by_uid()
    user = console_user()
    uid = uid_for_user(user)
    if uid is None:
        uid = os.getuid()
    if cache is not None and uid in cache:
        displays, source = cache[uid]
    else:
        displays, source = monitor0_displays(global_dir)
        if cache is not None:
            cache[uid] = (displays, source)
    rss_bytes = rss_map.get(uid, 0)
    live = rss_bytes / GIB
    return {
        "id": 0,
        "label": "Original Session — Host Console",
        "name": "Original Session — Host Console",
        "status": "ACTIVE (Original Session — Protected)",
        "online": True,
        "readonly": True,
        "protected": True,
        "mode": "host",
        "user": user,
        "uid": uid,
        "rss_gib": round_gib(live),
        "live_gib": round_gib(live),
        "displays": displays,
        "display_count": len(displays),
        "display_summary": summarize_displays(displays),
        "display_source": source,
    }


# --------------------------------------------------------------------------
# Virtual monitors 1..N
# --------------------------------------------------------------------------

def compute_budget(width: int, height: int, hidpi: bool, profile: str) -> dict:
    profile = profile if profile in PROFILES else "standard"
    surfaces_mult = 4 if hidpi else 1
    fb_bytes = width * height * surfaces_mult * 4 * 4
    fb_gib = fb_bytes / GIB
    total = BASE_SESSION_GIB + fb_gib + RFB_GIB + PROFILES[profile]
    return {
        "base_gib": BASE_SESSION_GIB,
        "framebuffer_gib": round(fb_gib, 4),
        "framebuffer_bytes": fb_bytes,
        "surfaces": 4,
        "hidpi": bool(hidpi),
        "rfb_gib": RFB_GIB,
        "profile_gib": PROFILES[profile],
        "profile": profile,
        "total_gib": round(total, 4),
    }


def runner_online(mdir: Path, user: str, mid: int) -> bool:
    pid_file = mdir / "runner.pid"
    try:
        pid = int(pid_file.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        pid = 0
    if pid > 0:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            pass
    pgrep = find_cmd("pgrep", ["/usr/bin/pgrep", "/bin/pgrep"])
    if pgrep:
        args = [pgrep, "-f", f"runner\\.sh m{mid}( |$)"]
        uid = uid_for_user(user)
        if uid is not None:
            args = [pgrep, "-u", str(uid), "-f", f"runner\\.sh m{mid}( |$)"]
        proc = run_cmd(args, timeout=2)
        if proc is not None and proc.returncode == 0 and proc.stdout.strip():
            return True
    return False


def read_monitor_record(mdir: Path, mid: int, rss_map: dict[int, int]) -> dict:
    env = parse_env_file(mdir / "monitor.env")
    disp = parse_env_file(mdir / "display.env")
    name = (env.get("NAME") or env.get("LABEL") or f"Monitor {mid}").strip() or f"Monitor {mid}"
    label = (env.get("LABEL") or name).strip() or name
    user = (env.get("BG_USER") or env.get("MONITOR_USER") or f"ghostdesk{mid}").strip()
    port = to_int(env.get("TUNNEL_PORT"), 0) or (5900 + mid)
    profile = (env.get("PROFILE") or "standard").strip().lower()
    if profile not in PROFILES:
        profile = "standard"
    width = to_int(disp.get("VD_WIDTH"), 1280)
    height = to_int(disp.get("VD_HEIGHT"), 720)
    if width < MIN_W:
        width = 1280
    if height < MIN_H:
        height = 720
    hidpi = truthy(disp.get("VD_HIDPI", "0"))
    budget = compute_budget(width, height, hidpi, profile)
    online = runner_online(mdir, user, mid)
    uid = uid_for_user(user)
    live_gib = (rss_map.get(uid, 0) / GIB) if uid is not None else 0.0
    reserved = budget["total_gib"]
    pending = max(0.0, reserved - live_gib) if online else 0.0
    display_state = ""
    try:
        display_state = (mdir / "display_state").read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        pass
    return {
        "id": mid,
        "key": f"m{mid}",
        "name": name,
        "label": label,
        "user": user,
        "tunnel_port": port,
        "profile": profile,
        "created_at": env.get("CREATED_AT", ""),
        "width": width,
        "height": height,
        "hidpi": hidpi,
        "resolution": f"{width}x{height}",
        "online": online,
        "live_gib": round_gib(live_gib),
        "reserved_gib": round_gib(reserved),
        "pending_gib": round_gib(pending),
        "budget": budget,
        "display_state": display_state,
        "workspace": str(mdir / "workspace"),
        "dir": str(mdir),
        "default": False,
    }


def discover_monitors(global_dir: Path, rss_map: dict[int, int]) -> list[dict]:
    monitors_dir = global_dir / "monitors"
    items: list[dict] = []
    if not monitors_dir.is_dir():
        return items
    for entry in sorted(monitors_dir.glob("m*")):
        if not entry.is_dir():
            continue
        m = re.fullmatch(r"m(\d+)", entry.name)
        if not m:
            continue
        mid = int(m.group(1))
        if mid < 1:
            continue
        if not (entry / "monitor.env").is_file():
            continue
        items.append(read_monitor_record(entry, mid, rss_map))
    items.sort(key=lambda x: x["id"])
    return items


def resolve_default_monitor(global_dir: Path, monitors: list[dict]) -> int:
    raw = ""
    try:
        raw = (global_dir / "default_monitor").read_text(encoding="utf-8").strip().splitlines()[0].strip()
    except (OSError, IndexError):
        raw = ""
    if raw:
        key = raw[1:] if re.fullmatch(r"m\d+", raw) else raw
        if key.isdigit():
            wanted = int(key)
            if any(m["id"] == wanted for m in monitors):
                return wanted
        else:
            lowered = raw.lower()
            for m in monitors:
                if lowered in (m["name"].lower(), m["label"].lower(), m["user"].lower()):
                    return m["id"]
    if monitors:
        return min(m["id"] for m in monitors)
    return 1


def status_snapshot(global_dir: Path, exclude_pending_id: int | None = None) -> dict:
    rss_map = read_rss_by_uid()
    host = host_memory()
    m0_cache: dict = {}
    m0 = monitor0_info(global_dir, rss_map, cache=m0_cache)
    monitors = discover_monitors(global_dir, rss_map)
    default_id = resolve_default_monitor(global_dir, monitors)
    for m in monitors:
        m["default"] = m["id"] == default_id
    active = [m for m in monitors if m["online"]]
    pending = 0.0
    for m in monitors:
        if not m["online"]:
            continue
        if exclude_pending_id is not None and m["id"] == exclude_pending_id:
            continue
        pending += m["pending_gib"]
    active_live = sum(m["live_gib"] for m in active)
    active_reserved = sum(m["reserved_gib"] for m in active)
    safe = max(0.0, host["available_gib"] - RESERVE_GIB - pending)
    return {
        "host": host,
        "monitor0": m0,
        "monitors": monitors,
        "default_monitor_id": default_id,
        "active_count": len(active),
        "active_live_gib": round_gib(active_live),
        "active_reserved_gib": round_gib(active_reserved),
        "pending_gib": round_gib(pending),
        "reserve_gib": RESERVE_GIB,
        "safe_allocatable_gib": round_gib(safe),
    }


def next_monitor_id(global_dir: Path) -> int:
    highest = 0
    monitors_dir = global_dir / "monitors"
    if monitors_dir.is_dir():
        for entry in monitors_dir.iterdir():
            m = re.fullmatch(r"m(\d+)", entry.name)
            if m and entry.is_dir() and (entry / "monitor.env").is_file():
                highest = max(highest, int(m.group(1)))
    return highest + 1


def build_plan(global_dir: Path, width: int, height: int, hidpi: bool,
               profile: str, monitor_id: int, exclude_pending_id: int | None = None) -> dict:
    snap = status_snapshot(global_dir, exclude_pending_id=exclude_pending_id)
    host = snap["host"]
    budget = compute_budget(width, height, hidpi, profile)
    needed = budget["total_gib"]
    safe = snap["safe_allocatable_gib"]
    reasons: list[str] = []
    pressure_block = host["pressure_level"] >= 2
    if pressure_block:
        reasons.append(
            f"Memory pressure is {host['pressure']} (kern.memorystatus_vm_pressure_level="
            f"{host['pressure_level']}); GhostDesk will not create or boot another monitor "
            f"until pressure returns to NORMAL."
        )
    if needed > safe + 1e-9:
        reasons.append(
            f"Needs {needed:.2f} GiB but only {safe:.2f} GiB is safely available "
            f"({host['available_gib']:.2f} GiB available minus {RESERVE_GIB:.2f} GiB host "
            f"safety reserve minus {snap['pending_gib']:.2f} GiB pending baseline)."
        )
    fits = not reasons
    max_additional = 0 if pressure_block else (int(math.floor((safe + 1e-9) / needed)) if needed > 0 else 0)
    return {
        "fits": fits,
        "reasons": reasons,
        "pressure_block": pressure_block,
        "needed_gib": round_gib(needed),
        "safe_allocatable_gib": round_gib(safe),
        "max_additional": max_additional,
        "reserve_gib": RESERVE_GIB,
        "monitor_id": monitor_id,
        "next_id": monitor_id,
        "width": width,
        "height": height,
        "hidpi": bool(hidpi),
        "profile": profile,
        "resolution": f"{width}x{height}",
        "budget": budget,
        **snap,
    }


# --------------------------------------------------------------------------
# Human-readable output
# --------------------------------------------------------------------------

def ram_bar(used_gib: float, total_gib: float, width: int = 32) -> str:
    pct = 0.0 if total_gib <= 0 else max(0.0, min(100.0, used_gib / total_gib * 100.0))
    filled = int(round(pct / 100.0 * width))
    bar = "#" * filled + "-" * max(0, width - filled)
    return f"[{bar}] {pct:.1f}% used"


def print_monitors_human(data: dict) -> None:
    host = data["host"]
    m0 = data["monitor0"]
    monitors = data["monitors"]
    swap = host.get("swap", {})
    print("== GhostDesk Monitors ==")
    print("")
    print(
        f"Your Mac: {host['total_gib']:.2f} GiB RAM · {host['used_gib']:.2f} GiB used · "
        f"{host['available_gib']:.2f} GiB free · pressure {host['pressure']} · "
        f"swap {swap.get('used_gib', 0.0):.2f} of {swap.get('total_gib', 0.0):.2f} GiB"
    )
    print("")
    print(
        f"  0  Your desktop (read-only) · {m0['user']} · "
        f"{m0['live_gib']:.2f} GiB in use · {m0['display_summary']}"
    )
    for m in monitors:
        state = "running" if m["online"] else "off"
        res = f"{m['width']}x{m['height']}" + (" HiDPI" if m["hidpi"] else "")
        if m["online"]:
            mem = f"{m['live_gib']:.2f} of {m['reserved_gib']:.2f} GiB used"
        else:
            mem = f"{m['reserved_gib']:.2f} GiB when on"
        default = " · default" if m["default"] else ""
        print(
            f"  {m['id']}  {m['name']} · {state} · {mem} · {res} {m['profile']} · "
            f"user {m['user']} · port {m['tunnel_port']}{default}"
        )
    if not monitors:
        print('  No virtual monitors yet. Add one: ghostdesk monitor create --name "Build box"')
    print("")
    summary = (
        f"Memory for new monitors: {data['safe_allocatable_gib']:.2f} GiB safe · "
        f"{RESERVE_GIB:.2f} GiB kept for macOS"
    )
    if data["pending_gib"] > 0.005:
        summary += f" · {data['pending_gib']:.2f} GiB pending"
    print(summary)
    print(f"System RAM:              {ram_bar(host['used_gib'], host['total_gib'])}")
    print("Monitor 0 is your original desktop: read-only and protected.")


def print_monitor0_human(m0: dict) -> None:
    print(f"[0] {m0['label']}")
    print(f"Status:        {m0['status']}")
    print(f"Console user:  {m0['user']} (uid {m0['uid']})")
    print(f"Live RAM:      {m0['live_gib']:.2f} GiB")
    print(f"Displays:      {m0['display_summary']} (source: {m0['display_source']})")
    print("Protection:    read-only host session; GhostDesk never stops, hides, resizes or removes it.")


def print_monitor_human(m: dict) -> None:
    print(f"[{m['id']}] {m['name']} ({m['resolution']}{' HiDPI' if m['hidpi'] else ''}, {m['profile']})")
    print(f"State:         {'ONLINE' if m['online'] else 'OFFLINE'}")
    print(f"User:          {m['user']} | tunnel port: {m['tunnel_port']}")
    print(f"Live RAM:      {m['live_gib']:.2f} GiB")
    print(f"Reserved RAM:  {m['reserved_gib']:.2f} GiB")
    print(f"Pending:       {m['pending_gib']:.2f} GiB")
    print(f"Workspace:     {m['workspace']}")
    print(f"State folder:  {m['dir']}")


PLAN_PRESET_OPTIONS = (
    ("720p", "light"),
    ("900p", "light"),
    ("1080p", "light"),
    ("1440p", "light"),
    ("4k", "light"),
    ("720p", "standard"),
    ("900p", "standard"),
    ("1080p", "standard"),
    ("1440p", "standard"),
    ("4k", "standard"),
    ("720p", "heavy"),
    ("900p", "heavy"),
    ("1080p", "heavy"),
    ("4k", "heavy"),
)


def fitting_options(safe_gib: float, limit: int = 3) -> list[str]:
    """Return up to `limit` preset resolution/profile pairs that fit in safe RAM."""
    options: list[str] = []
    for res_name, profile in PLAN_PRESET_OPTIONS:
        w, h = PRESETS[res_name]
        needed = compute_budget(w, h, False, profile)["total_gib"]
        if needed <= safe_gib + 1e-9 and len(options) < limit:
            options.append(f"{res_name} {profile} ({needed:.2f} GiB)")
    return options


def print_plan_human(plan: dict) -> None:
    host = plan["host"]
    b = plan["budget"]
    needed = plan["needed_gib"]
    safe = plan["safe_allocatable_gib"]
    pressure = host["pressure"]

    def row(label: str, value: str) -> None:
        print(f"  {label + ':':<17}{value}")

    print("== GhostDesk RAM check ==")
    print("")
    print(
        f"Monitor {plan['monitor_id']}: {plan['resolution']}, "
        f"{plan['profile']} profile" + (" (HiDPI)" if plan["hidpi"] else "")
    )
    row("Needs", f"{needed:.2f} GiB")
    row("Free RAM", f"{host['available_gib']:.2f} GiB of {host['total_gib']:.2f} GiB")
    row("Kept for macOS", f"{RESERVE_GIB:.2f} GiB")
    row("Safe to use", f"{safe:.2f} GiB")
    row("Memory pressure", pressure)
    if plan["active_count"]:
        row(
            "Running monitors",
            f"{plan['active_count']} ({plan['active_live_gib']:.2f} GiB live, "
            f"{plan['active_reserved_gib']:.2f} GiB held)",
        )
    if plan["pending_gib"] > 0.005:
        row("Pending reserve", f"{plan['pending_gib']:.2f} GiB")
    print("")

    if plan["fits"]:
        print(f"OK: Monitor {plan['monitor_id']} fits. GhostDesk can create or start it now.")
        print(
            f"  Breakdown: session {b['base_gib']:.2f} GiB + framebuffer "
            f"{b['framebuffer_gib']:.2f} GiB{' HiDPI' if plan['hidpi'] else ''} + RFB "
            f"{b['rfb_gib']:.2f} GiB + {plan['profile']} profile {b['profile_gib']:.2f} GiB"
        )
        return

    pressure_block = plan["pressure_block"]
    ram_short = needed > safe + 1e-9
    if pressure_block and ram_short:
        print(f"REFUSED: Not enough safe RAM, and memory pressure is {pressure}.")
        print(
            f"Monitor {plan['monitor_id']} needs {needed:.2f} GiB, but only {safe:.2f} GiB "
            "is safe to use right now."
        )
        print(
            f"Memory pressure is {pressure}. GhostDesk starts new monitors only when "
            "pressure is NORMAL."
        )
    elif pressure_block:
        print(f"REFUSED: Memory pressure is {pressure}.")
        print(
            "Your Mac has enough free RAM for this monitor, but macOS reports memory "
            f"pressure {pressure}."
        )
        print("GhostDesk starts new monitors only when pressure is NORMAL.")
    else:
        print("REFUSED: Not enough safe RAM.")
        print(
            f"Monitor {plan['monitor_id']} needs {needed:.2f} GiB, but only {safe:.2f} GiB "
            "is safe to use right now."
        )

    print("")
    print("What to do:")
    if pressure_block:
        print("  - Close apps you are not using, then try again.")
        print("  - Wait a minute or two, then try again.")
        print(f"  - If pressure stays {pressure}, restart your Mac.")
    if ram_short:
        options = fitting_options(safe)
        if options:
            print("  - Pick a smaller screen or a lighter profile. Options that fit now:")
            print("      " + ", ".join(options))
        else:
            print("  - Pick a smaller screen or a lighter profile.")
        if plan["hidpi"]:
            print("  - Turn off HiDPI to cut memory use.")
        if plan["active_count"]:
            print("  - Stop a running monitor to free RAM: ghostdesk -m <ID> shutdown")


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", help="Machine-readable JSON output")
    parser.add_argument("--global-dir", default=os.environ.get("GHOSTDESK_GLOBAL_DIR", DEFAULT_GLOBAL_DIR),
                        help=argparse.SUPPRESS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="ram_guard.py",
        description="GhostDesk live RAM inspector and strict hardware-spec gate",
    )
    sub = parser.add_subparsers(dest="command")

    p_status = sub.add_parser("status", help="Host RAM, Monitor 0 and all virtual monitors")
    add_common(p_status)

    p_m0 = sub.add_parser("monitor0", help="Monitor 0 (Original Session — Host Console)")
    add_common(p_m0)

    p_mon = sub.add_parser("monitor", help="One virtual monitor's live RAM record")
    p_mon.add_argument("monitor_id", type=int)
    add_common(p_mon)

    p_plan = sub.add_parser("plan", help="Pre-flight RAM calculation and strict gate")
    p_plan.add_argument("--resolution", "-r", default=None, help="WxH or preset (720p, 900p, 1080p, 1440p, 4k, ultrawide)")
    p_plan.add_argument("--hidpi", action="store_true", help="Use HiDPI (4x compute surfaces)")
    p_plan.add_argument("--profile", default=None, choices=sorted(PROFILES.keys()))
    p_plan.add_argument("--next-id", type=int, default=None, help="Monitor ID to plan for")
    p_plan.add_argument("--monitor", dest="existing", type=int, default=None,
                        help="Plan for an existing monitor's saved configuration")
    add_common(p_plan)

    args = parser.parse_args(argv)
    command = args.command or "status"
    global_dir = Path(getattr(args, "global_dir", DEFAULT_GLOBAL_DIR))

    if command == "status":
        data = status_snapshot(global_dir)
        if args.json:
            print(json.dumps(data, indent=2))
        else:
            print_monitors_human(data)
        return 0

    if command == "monitor0":
        m0 = monitor0_info(global_dir)
        if args.json:
            print(json.dumps(m0, indent=2))
        else:
            print_monitor0_human(m0)
        return 0

    if command == "monitor":
        mid = int(args.monitor_id)
        if mid < 1:
            print("Error: Monitor 0 is the protected host session; use 'monitor0'.", file=sys.stderr)
            return 1
        mdir = global_dir / "monitors" / f"m{mid}"
        if not (mdir / "monitor.env").is_file():
            print(f"Error: Monitor {mid} does not exist.", file=sys.stderr)
            return 1
        rss_map = read_rss_by_uid()
        record = read_monitor_record(mdir, mid, rss_map)
        default_id = resolve_default_monitor(global_dir, discover_monitors(global_dir, rss_map))
        record["default"] = record["id"] == default_id
        if args.json:
            print(json.dumps(record, indent=2))
        else:
            print_monitor_human(record)
        return 0

    if command == "plan":
        if args.existing is not None:
            mid = int(args.existing)
            if mid < 1:
                print("Error: Monitor 0 is the protected host session; nothing to plan.", file=sys.stderr)
                return 1
            mdir = global_dir / "monitors" / f"m{mid}"
            if not (mdir / "monitor.env").is_file():
                print(f"Error: Monitor {mid} does not exist.", file=sys.stderr)
                return 1
            record = read_monitor_record(mdir, mid, read_rss_by_uid())
            width, height = record["width"], record["height"]
            hidpi, profile = record["hidpi"], record["profile"]
            plan = build_plan(global_dir, width, height, hidpi, profile, mid,
                              exclude_pending_id=mid)
        else:
            spec = args.resolution or "1280x720"
            try:
                width, height = parse_resolution(spec)
            except ValueError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                return 1
            profile = args.profile or "standard"
            hidpi = bool(args.hidpi)
            monitor_id = args.next_id if args.next_id is not None else next_monitor_id(global_dir)
            if monitor_id < 1:
                monitor_id = 1
            plan = build_plan(global_dir, width, height, hidpi, profile, monitor_id)
        if args.json:
            print(json.dumps(plan, indent=2))
        else:
            print_plan_human(plan)
        return 0 if plan["fits"] else 1

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
