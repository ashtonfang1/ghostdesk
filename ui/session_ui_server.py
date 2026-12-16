#!/usr/bin/env python3
"""GhostDesk web app server (multi-monitor manager).

Serves a local dashboard that shows Monitor 0 (the host's original desktop,
read-only and protected) and every virtual GhostDesk monitor 1..N with live
preview screenshots, live RAM readings, names, and a RAM-gated "Add monitor"
flow.

Browsing is read-only. Explicit buttons run these CLI actions:
  - Start / Open screen / Hide screen / Stop; Make default, Rename and Remove in More info
  - Create monitor (strictly gated by ``ghostdesk monitor plan/create``; there is no
    force option); the RAM check runs automatically and returns plain-language
    summaries from ``describe_plan_short`` plus structured plan JSON. The create
    form can pass the user's Mac login password (sent to the CLI on stdin only,
    never logged or stored) so the new monitor account uses the same password.

The server binds 127.0.0.1 and requires a per-run token for the dashboard,
API reads, previews and actions. The token is written to a 0600 file in the
primary user's home folder (``~/.ghostdesk_ui_token_<port>``), which the
desktop app and ``ghostdesk ui`` read to open the private link.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import secrets
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

APP_NAME = "ghostdesk-ui"
VERSION = "4.0.0"
DEFAULT_GLOBAL_DIR = "/Users/Shared/ghostdesk"
DEFAULT_PORT = 4780
REFRESH_INTERVAL = 2.0
PASSIVE_REFRESH_INTERVAL = 6.0
SNAPSHOT_CACHE_TTL = 0.75
TUNNEL_PROBE_TTL = 5.0
MAX_BODY = 4096
TOKEN_FILE_PREFIX = ".ghostdesk_ui_token_"
MAX_NAME_LEN = 48
MAC_PW_MARKER = "__MAC_LOGIN_PASSWORD__"
PROFILES = ("light", "standard", "heavy")
RESOLUTION_PRESETS = ("1080p", "1440p", "4k", "ultrawide")
HOST_LABEL = "Original Session — Host Console"
HOST_STATUS = "ACTIVE (Original Session — Protected)"

GATE_HTML = (
    "<!DOCTYPE html><html><head><meta charset='utf-8'><title>GhostDesk</title>"
    "<meta name='viewport' content='width=device-width, initial-scale=1'>"
    "<style>body{margin:0;background:#080b13;color:#e7eaf1;font-family:-apple-system,system-ui,sans-serif;"
    "display:flex;align-items:center;justify-content:center;height:100vh}"
    ".box{max-width:420px;padding:32px;text-align:center}"
    "img{width:88px;height:88px;border-radius:24px;margin-bottom:18px;"
    "box-shadow:0 18px 40px -18px rgba(138,162,255,.7)}"
    "h1{font-size:22px;margin:0 0 10px}p{color:#8b93a5;line-height:1.6;margin:0;font-size:14px}"
    "code{color:#c7d2fe;background:rgba(138,162,255,.12);padding:2px 6px;border-radius:6px}</style></head>"
    "<body><div class='box'><img src='/assets/ghost.png' alt=''>"
    "<h1>GhostDesk is locked</h1>"
    "<p>Open <strong>GhostDesk Sessions.app</strong> or run <code>ghostdesk ui</code> "
    "to get your private link.</p></div></body></html>"
)

CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'; form-action 'none'"
)

ENV_LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
SAFE_ASSET_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
ASSET_MIME = {
    "app.js": "application/javascript; charset=utf-8",
    "style.css": "text/css; charset=utf-8",
}
IMAGE_MIME = {
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


def parse_env_file(path: Path) -> dict:
    data: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return data
    for line in text.splitlines():
        m = ENV_LINE_RE.match(line)
        if not m:
            continue
        key, val = m.groups()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        data[key] = val
    return data


def to_float(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def to_int(value, default=0) -> int:
    try:
        return int(str(value).strip(), 10)
    except (TypeError, ValueError):
        return default


def clean_name(value) -> str:
    if not isinstance(value, str):
        return ""
    text = re.sub(r"[\x00-\x1f\x7f]", " ", value)
    text = re.sub(r"[<>&\"'`$/\\]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:MAX_NAME_LEN].strip()


def clean_resolution(value) -> str | None:
    v = str(value or "").strip().lower()
    if v in RESOLUTION_PRESETS:
        return v
    m = re.fullmatch(r"(\d{2,4})x(\d{2,4})", v)
    if not m:
        return None
    w, h = int(m.group(1)), int(m.group(2))
    if 640 <= w <= 7680 and 480 <= h <= 4320:
        return f"{w}x{h}"
    return None


def read_first_line(path: Path) -> str:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            return handle.readline().rstrip("\r\n")
    except OSError:
        return ""


def pid_is_alive(pid_text: str) -> bool:
    try:
        pid = int(str(pid_text).strip())
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _run_short(argv: list[str], timeout: float = 0.6) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            text=True,
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def parse_lsappinfo_hidden(output: str) -> bool | None:
    m = re.search(r'"?hidden"?\s*=\s*(true|false|1|0)\b', output or "", re.I)
    if not m:
        return None
    return m.group(1).lower() in ("true", "1")


def viewer_status() -> str:
    """Return the Screen Sharing viewer state without sending Apple events."""
    proc = _run_short(["pgrep", "-x", "Screen Sharing"], timeout=0.5)
    if proc is None or proc.returncode != 0:
        return "CLOSED"
    lsappinfo = shutil.which("lsappinfo") or "/usr/bin/lsappinfo"
    if os.path.isfile(lsappinfo) and os.access(lsappinfo, os.X_OK):
        info = _run_short(
            [lsappinfo, "info", "-only", "hidden", "-app", "Screen Sharing"], timeout=0.5
        )
        if info is not None and info.returncode == 0:
            hidden = parse_lsappinfo_hidden(info.stdout)
            if hidden is True:
                return "HIDDEN (zero-clutter headless stream)"
            if hidden is False:
                return "VISIBLE"
    return "VISIBLE"


def detect_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    head = data[:512].lstrip()
    if head.startswith(b"<svg") or head.startswith(b"<?xml") or head.startswith(b"<!DOCTYPE svg"):
        return "image/svg+xml"
    return "application/octet-stream"


def parse_json_output(text: str) -> dict:
    text = (text or "").strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            data = json.loads(text[start:end + 1])
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def format_gib(value) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = 0.0
    return f"{number:.2f} GiB"


def login_user_name() -> str:
    login_user = os.environ.get("SUDO_USER") or os.environ.get("USER") or ""
    if not login_user:
        try:
            import pwd
            login_user = pwd.getpwuid(os.getuid()).pw_name
        except Exception:  # noqa: BLE001
            login_user = ""
    return login_user


def login_user_home() -> str:
    login_user = login_user_name()
    if login_user:
        try:
            import pwd
            return pwd.getpwnam(login_user).pw_dir
        except Exception:  # noqa: BLE001
            pass
    return str(Path.home())


def mac_password_error(value) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        return "Enter your Mac login password, or choose a separate password."
    if "\n" in value or "\r" in value:
        return "The password cannot contain a line break."
    if "\x00" in value:
        return "The password contains a character that cannot be used."
    if len(value) > 1024:
        return "That password is too long."
    return None


def describe_plan_short(plan: dict) -> str:
    """Plain-language one-liner for a RAM plan (toasts and error boxes)."""
    needed = to_float(plan.get("needed_gib"))
    safe = to_float(plan.get("safe_allocatable_gib"))
    host = plan.get("host") or {}
    pressure = str(host.get("pressure") or "NORMAL")
    pressure_block = bool(plan.get("pressure_block"))
    if plan.get("fits"):
        return f"Fits: needs {format_gib(needed)}, and {format_gib(safe)} is safe to use."
    if pressure_block and needed > safe + 1e-9:
        return (
            f"Not enough safe RAM ({format_gib(needed)} needed, {format_gib(safe)} safe to use), "
            f"and memory pressure is {pressure}. Close some apps and try again."
        )
    if pressure_block:
        return f"Memory pressure is {pressure}. Close some apps or wait a minute, then try again."
    return (
        f"Not enough safe RAM: {format_gib(needed)} needed, but only {format_gib(safe)} "
        "is safe to use. Try a smaller screen or a lighter profile."
    )


def plan_details_text(plan: dict) -> str:
    host = plan.get("host") or {}
    budget = plan.get("budget") or {}
    swap = host.get("swap") or {}
    lines = [
        f"GhostDesk RAM check for Monitor {plan.get('monitor_id', '?')}",
        f"Screen: {plan.get('resolution', '?')}  Profile: {plan.get('profile', '?')}"
        + ("  HiDPI" if plan.get("hidpi") else ""),
        f"Needs: {format_gib(plan.get('needed_gib'))}"
        f" (session {to_float(budget.get('base_gib')):.2f} + framebuffer "
        f"{to_float(budget.get('framebuffer_gib')):.2f} + RFB "
        f"{to_float(budget.get('rfb_gib')):.2f} + profile "
        f"{to_float(budget.get('profile_gib')):.2f})",
        f"Host RAM: {to_float(host.get('total_gib')):.2f} GiB total, "
        f"{to_float(host.get('used_gib')):.2f} GiB used, "
        f"{to_float(host.get('available_gib')):.2f} GiB free",
        f"Memory pressure: {host.get('pressure', '?')} "
        f"(level {host.get('pressure_level', '?')})  Swap used: "
        f"{to_float(swap.get('used_gib')):.2f} GiB",
        f"Kept for macOS: {to_float(plan.get('reserve_gib')):.2f} GiB  "
        f"Pending reserve: {to_float(plan.get('pending_gib')):.2f} GiB  "
        f"Safe to use: {format_gib(plan.get('safe_allocatable_gib'))}",
        f"Active virtual monitors: {int(plan.get('active_count') or 0)}",
    ]
    return "\n".join(lines)


def summarize_cli_error(text: str) -> str:
    low_all = (text or "").lower()
    if "user canceled" in low_all or "(-128)" in low_all:
        return "Canceled. Nothing was changed."
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    for line in lines:
        low = line.lower()
        if low.startswith(("refused:", "error:", "invalid ")):
            return re.sub(r"^(refused|error):\s*", "", line, flags=re.I).strip()
    return lines[0] if lines else "GhostDesk could not finish that action."


def sanitize_mac_details(out: str, secret: str = "") -> str:
    """Make CLI output safe to show: remove the password, control characters and excess length."""
    text = out or ""
    if secret:
        text = text.replace(secret, "[redacted]")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines)[-1500:]


def log_ui_error(message: str) -> None:
    print(f"[ghostdesk-ui] {message}", file=sys.stderr, flush=True)


def mac_password_failure(out: str, empty_friendly: str):
    """Map known CLI Mac-password errors to fixed responses without raw output."""
    low = (out or "").lower()
    if "did not match your mac login password" in low:
        friendly = "That did not match your Mac login password. Nothing was changed."
        return 400, {
            "ok": False,
            "error": "Error: that did not match your Mac login password. Nothing was changed.",
            "friendly": friendly,
        }
    if "no mac login password was received" in low:
        return 400, {
            "ok": False,
            "error": "Error: no Mac login password was received. Nothing was changed.",
            "friendly": empty_friendly,
        }
    if "could not get administrator access" in low:
        friendly = "GhostDesk needs an administrator Mac user. Nothing was changed."
        return 400, {
            "ok": False,
            "error": "Error: GhostDesk could not get administrator access for the Mac user. Nothing was changed.",
            "friendly": friendly,
        }
    return None


class MonitorService:
    def __init__(self, global_dir: Path, cli_path: str | None = None,
                 refresh_interval: float = REFRESH_INTERVAL):
        self.global_dir = Path(global_dir)
        self.monitors_dir = self.global_dir / "monitors"
        self.asset_dir = Path(__file__).resolve().parent
        self.refresh_interval = refresh_interval
        uid = getattr(os, "getuid", lambda: 0)()
        self.cache_dir = Path(tempfile.gettempdir()) / f"ghostdesk-ui-{uid}"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cli_path = cli_path or self._find_cli()
        self._lock = threading.Lock()
        self._preview_locks: dict[str, threading.Lock] = {}
        self._previews: dict[str, dict] = {}
        self._snapshot_lock = threading.Lock()
        self._snapshot_cache: tuple[float, dict] = (0.0, {})
        self._snapshot_gen = 0
        self._tunnel_cache: dict[int, tuple[float, bool]] = {}
        self._last_preview_refresh: dict[str, float] = {}
        self._last_refresh = 0.0
        self._refreshing = False

    # ---------- discovery ----------
    def _find_cli(self) -> str:
        candidates: list[str] = []
        env_bin = os.environ.get("GHOSTDESK_BIN", "").strip()
        if env_bin:
            candidates.append(env_bin)
        candidates.append(str(Path.home() / ".local/bin/ghostdesk"))
        candidates.append(str(self.global_dir / "bin/ghostdesk"))
        found = shutil.which("ghostdesk")
        if found:
            candidates.append(found)
        for candidate in candidates:
            if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
        return candidates[0] if candidates else "ghostdesk"

    def _password_mode(self, mid: int) -> str:
        """Return mac, random or none without ever returning the saved password."""
        try:
            raw = (self.monitors_dir / f"m{mid}" / "login_password").read_text(
                encoding="utf-8", errors="replace"
            ).strip()
        except OSError:
            return "none"
        if raw == MAC_PW_MARKER:
            return "mac"
        return "random" if raw else "none"

    def _default_monitor_id(self, monitors: list[dict]) -> int:
        raw = ""
        try:
            raw = (self.global_dir / "default_monitor").read_text(encoding="utf-8").strip().splitlines()[0].strip()
        except (OSError, IndexError):
            raw = ""
        if raw:
            key = raw[1:] if re.fullmatch(r"m\d+", raw) else raw
            if key.isdigit():
                wanted = int(key)
                if any(m["id"] == wanted for m in monitors):
                    return wanted
            lowered = raw.lower()
            for m in monitors:
                if lowered in (m.get("name", "").lower(), m.get("label", "").lower(), m.get("user", "").lower()):
                    return m["id"]
        if monitors:
            return min(m["id"] for m in monitors)
        return 1

    def discover_monitors(self) -> list[dict]:
        """Filesystem discovery (fast fallback and validation source)."""
        items: list[dict] = []
        if not self.monitors_dir.is_dir():
            return items
        for env_file in sorted(self.monitors_dir.glob("m*/monitor.env")):
            m = re.fullmatch(r"m(\d+)", env_file.parent.name)
            if not m:
                continue
            mid = int(m.group(1))
            if mid < 1:
                continue
            env = parse_env_file(env_file)
            disp = parse_env_file(env_file.parent / "display.env")
            name = clean_name(env.get("NAME") or env.get("LABEL")) or f"Monitor {mid}"
            width = to_int(disp.get("VD_WIDTH"), 1920) or 1920
            height = to_int(disp.get("VD_HEIGHT"), 1080) or 1080
            try:
                online = False
                pid_file = env_file.parent / "runner.pid"
                if pid_file.is_file():
                    os.kill(int(pid_file.read_text().strip()), 0)
                    online = True
            except (OSError, ValueError):
                online = False
            profile = (env.get("PROFILE") or "standard").lower()
            if profile not in PROFILES:
                profile = "standard"
            items.append({
                "id": mid,
                "key": f"m{mid}",
                "name": name,
                "label": name,
                "user": env.get("BG_USER") or f"ghostdesk{mid}",
                "tunnel_port": to_int(env.get("TUNNEL_PORT"), 0) or (5900 + mid),
                "profile": profile,
                "width": width,
                "height": height,
                "hidpi": str(disp.get("VD_HIDPI", "0")).strip() in ("1", "true", "yes"),
                "resolution": f"{width}x{height}",
                "online": online,
                "live_gib": 0.0,
                "reserved_gib": 0.0,
                "display_state": "",
                "workspace": str(env_file.parent / "workspace"),
                "default": False,
                "created_at": env.get("CREATED_AT", ""),
                "password_mode": self._password_mode(mid),
            })
        items.sort(key=lambda x: x["id"])
        default_id = self._default_monitor_id(items)
        for item in items:
            item["default"] = item["id"] == default_id
        return items

    # ---------- CLI bridge ----------
    @staticmethod
    def _terminate_process(proc: subprocess.Popen) -> None:
        """Stop a timed-out helper and every child in its process group."""
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            try:
                proc.terminate()
            except OSError:
                pass
        try:
            proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            pass
        # Always force the whole group: a child can ignore SIGTERM or outlive its parent.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            if proc.poll() is None:
                try:
                    proc.kill()
                except OSError:
                    pass
        if proc.poll() is None:
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass

    @staticmethod
    def _run_process(argv: list[str], timeout: float = 5.0, input_text: str | None = None,
                     env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
        """Run a helper without pipes or a shared terminal.

        Output goes to temporary files, so a background child that inherits
        stdout/stderr cannot keep the call waiting. Stdin is only connected for
        a supplied password; otherwise it is empty, so sudo cannot sit at a
        hidden prompt in the Terminal that started the web app.
        """
        with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
            stdin_f = None
            try:
                if input_text is not None:
                    stdin_f = tempfile.TemporaryFile()
                    stdin_f.write(input_text.encode("utf-8", "replace"))
                    stdin_f.seek(0)
                    stdin_arg = stdin_f
                else:
                    stdin_arg = subprocess.DEVNULL
                try:
                    proc = subprocess.Popen(
                        argv,
                        stdin=stdin_arg,
                        stdout=out_f,
                        stderr=err_f,
                        env=env,
                        start_new_session=True,
                    )
                except OSError as exc:
                    reason = exc.strerror or str(exc) or exc.__class__.__name__
                    return subprocess.CompletedProcess(
                        argv, 127, "",
                        f"Error: GhostDesk could not start its helper ({reason}). Run ./install.sh again.",
                    )
                try:
                    rc = proc.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    MonitorService._terminate_process(proc)
                    out_f.seek(0)
                    err_f.seek(0)
                    stdout = out_f.read().decode("utf-8", "replace")
                    stderr = err_f.read().decode("utf-8", "replace").rstrip()
                    note = (
                        f"Error: GhostDesk did not finish within {int(timeout)} seconds. "
                        "Check for a macOS prompt, then try again."
                    )
                    stderr = (stderr + "\n" + note) if stderr else note
                    return subprocess.CompletedProcess(argv, 124, stdout, stderr)
                out_f.seek(0)
                err_f.seek(0)
                return subprocess.CompletedProcess(
                    argv, rc,
                    out_f.read().decode("utf-8", "replace"),
                    err_f.read().decode("utf-8", "replace"),
                )
            finally:
                if stdin_f is not None:
                    stdin_f.close()

    def _run_cli(self, args: list[str], timeout: float = 5.0):
        if not self.cli_path:
            return subprocess.CompletedProcess(
                args, 127, "",
                "Error: GhostDesk CLI path was not found. Run ./install.sh again.",
            )
        return self._run_process([self.cli_path, *args], timeout=timeout)

    def _run_cli_elevated(self, args: list[str], timeout: float = 180.0):
        """Run a mutating CLI command, using macOS admin authorization when needed.

        Creating a monitor, stopping it or removing it needs root for
        ``sysadminctl``/``launchctl``. The web app can show macOS's standard
        administrator prompt via ``osascript``. The CLI keeps file ownership on
        the login user through ``GHOSTDESK_LOGIN_USER`` and ``HOME``.
        """
        if sys.platform == "darwin" and os.geteuid() != 0 and shutil.which("osascript"):
            login_user = login_user_name()
            parts: list[str] = []
            home = login_user_home()
            if home:
                parts.append(f"HOME={shlex.quote(home)}")
            if login_user:
                parts.append(f"GHOSTDESK_LOGIN_USER={shlex.quote(login_user)}")
            for key in ("GHOSTDESK_GLOBAL_DIR", "GHOSTDESK_USERS_ROOT", "GHOSTDESK_RAM_GUARD"):
                val = os.environ.get(key)
                if val:
                    parts.append(f"{key}={shlex.quote(val)}")
            parts.extend(shlex.quote(str(c)) for c in [self.cli_path, *args])
            shell_cmd = " ".join(parts)
            apple = shell_cmd.replace("\\", "\\\\").replace('"', '\\"')
            script = f'do shell script "{apple}" with administrator privileges'
            return self._run_process(["osascript", "-e", script], timeout=timeout)
        return self._run_cli(args, timeout=timeout)

    def _run_cli_with_password(self, args: list[str], password: str, timeout: float = 240.0):
        """Run the CLI with the Mac login password supplied on stdin only."""
        env = os.environ.copy()
        login_user = login_user_name()
        if login_user:
            env["GHOSTDESK_LOGIN_USER"] = login_user
        if not self.cli_path:
            return subprocess.CompletedProcess(
                args, 127, "",
                "Error: GhostDesk CLI path was not found. Run ./install.sh again.",
            )
        return self._run_process(
            [self.cli_path, *args, "--mac-password-stdin"],
            timeout=timeout, input_text=password + "\n", env=env,
        )

    def _monitors_snapshot(self) -> dict:
        """Run the CLI list once per short window; concurrent calls share it.

        Starting the CLI launches Python and probes memory. Running it once
        per browser poll instead of adding a ``status`` call per online
        monitor keeps the dashboard responsive.
        """
        with self._snapshot_lock:
            with self._lock:
                gen = self._snapshot_gen
                cached_at, cached = self._snapshot_cache
                if cached and time.monotonic() - cached_at < SNAPSHOT_CACHE_TTL:
                    return cached
            proc = self._run_cli(["monitors", "--json"], timeout=8.0)
            snap = (parse_json_output(proc.stdout)
                    if proc is not None and proc.returncode == 0 else {})
            if snap:
                with self._lock:
                    if gen == self._snapshot_gen:
                        self._snapshot_cache = (time.monotonic(), snap)
            return snap

    def _invalidate(self, _mid: int) -> None:
        with self._lock:
            self._snapshot_gen += 1
            self._snapshot_cache = (0.0, {})
            self._tunnel_cache.clear()

    def _tunnel_listening(self, port: int) -> bool:
        if port < 1 or port > 65535:
            return False
        now = time.monotonic()
        with self._lock:
            cached = self._tunnel_cache.get(port)
            if cached and now - cached[0] < TUNNEL_PROBE_TTL:
                return cached[1]
        up = False
        lsof = shutil.which("lsof") or ("/usr/sbin/lsof" if os.path.isfile("/usr/sbin/lsof") else "")
        if lsof:
            proc = _run_short([lsof, "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"], timeout=0.8)
            up = proc is not None and proc.returncode == 0 and bool(proc.stdout.strip())
        with self._lock:
            self._tunnel_cache[port] = (time.monotonic(), up)
        return up

    def _jobs_for(self, mid: int) -> list[dict]:
        jobs_dir = self.monitors_dir / f"m{mid}" / "jobs"
        try:
            cmd_files = sorted(jobs_dir.glob("*.cmd"))
        except OSError:
            return []
        jobs: list[dict] = []
        for cmd_file in cmd_files:
            name = cmd_file.name[:-4]
            if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
                continue
            jobs.append({
                "name": name,
                "state": read_first_line(jobs_dir / f"{name}.state") or "STOPPED",
                "pid": read_first_line(jobs_dir / f"{name}.pid"),
                "command": read_first_line(cmd_file),
            })
        return jobs

    # ---------- previews ----------
    def _refresh_one(self, mid: int) -> None:
        key = str(mid)
        lock = self._preview_locks.setdefault(key, threading.Lock())
        if not lock.acquire(blocking=False):
            return
        try:
            out = self.cache_dir / f"m{mid}.preview"
            try:
                out.unlink()
            except FileNotFoundError:
                pass
            proc = self._run_cli(["-m", str(mid), "peek", str(out)], timeout=8.0)
            if proc is None or proc.returncode != 0 or not out.is_file():
                err = "Preview unavailable"
                if proc is not None:
                    err = (proc.stderr.strip() or proc.stdout.strip() or err)
                with self._lock:
                    self._previews[key] = {"error": err[:200]}
                return
            data = out.read_bytes()
            try:
                out.unlink()
            except OSError:
                pass
            if not data:
                raise ValueError("Empty preview image")
            mime = detect_mime(data)
            now_ts = time.time()
            with self._lock:
                old = self._previews.get(key, {})
                if old.get("bytes") == data and old.get("bytes"):
                    old["error"] = ""
                    old["updated_at"] = now_ts
                    self._previews[key] = old
                else:
                    self._previews[key] = {
                        "bytes": data,
                        "mime": mime,
                        "mtime": now_ts,
                        "updated_at": now_ts,
                        "error": "",
                    }
        except Exception as exc:  # noqa: BLE001 - preview failures must never crash the server
            with self._lock:
                self._previews[key] = {"error": str(exc)[:200]}
        finally:
            lock.release()

    def _refresh_previews(self, monitors: list[dict], active_id: str) -> None:
        try:
            now = time.time()
            for monitor in monitors:
                mid = monitor["id"]
                if not monitor.get("online"):
                    continue
                is_active = (not active_id) or (str(mid) == str(active_id))
                interval = (self.refresh_interval if is_active
                            else max(self.refresh_interval * 3.0, PASSIVE_REFRESH_INTERVAL))
                key = str(mid)
                with self._lock:
                    last = self._last_preview_refresh.get(key, 0.0)
                if now - last < interval:
                    continue
                with self._lock:
                    self._last_preview_refresh[key] = now
                self._refresh_one(mid)
        finally:
            with self._lock:
                self._refreshing = False

    def get_preview(self, mid: str) -> tuple[bytes, str] | None:
        with self._lock:
            pv = self._previews.get(str(mid))
            if pv and pv.get("bytes"):
                return pv["bytes"], pv.get("mime", "application/octet-stream")
        return None

    # ---------- snapshot ----------
    def snapshot(self, active_id: str = "", token: str = "") -> dict:
        now = time.time()
        with self._lock:
            should_refresh = (
                not self._refreshing
                and (now - self._last_refresh >= self.refresh_interval)
            )
            if should_refresh:
                self._refreshing = True
                self._last_refresh = now

        snap = self._monitors_snapshot()
        if snap:
            host_raw = snap.get("host") or {}
            m0_raw = snap.get("monitor0") or {}
            raw_monitors = snap.get("monitors") or []
            safe_alloc = to_float(snap.get("safe_allocatable_gib"), 0.0)
            pending_gib = to_float(snap.get("pending_gib"), 0.0)
            reserve_gib = to_float(snap.get("reserve_gib"), 2.0)
            active_count = to_int(snap.get("active_count"), 0)
        else:
            host_raw = {}
            m0_raw = {}
            raw_monitors = self.discover_monitors()
            safe_alloc = 0.0
            pending_gib = 0.0
            reserve_gib = 2.0
            active_count = sum(1 for m in raw_monitors if m.get("online"))
        swap = host_raw.get("swap") or {}
        host = {
            "total_gib": round(to_float(host_raw.get("total_gib"), 0.0), 2),
            "used_gib": round(to_float(host_raw.get("used_gib"), 0.0), 2),
            "available_gib": round(to_float(host_raw.get("available_gib"), 0.0), 2),
            "pressure": host_raw.get("pressure") or "NORMAL",
            "pressure_level": to_int(host_raw.get("pressure_level"), 1),
            "swap_used_gib": round(to_float(swap.get("used_gib"), 0.0), 2),
            "swap_total_gib": round(to_float(swap.get("total_gib"), 0.0), 2),
        }
        monitor0 = {
            "id": 0,
            "label": m0_raw.get("label") or HOST_LABEL,
            "name": m0_raw.get("name") or HOST_LABEL,
            "status": m0_raw.get("status") or HOST_STATUS,
            "online": True,
            "readonly": True,
            "protected": True,
            "user": m0_raw.get("user") or "",
            "uid": to_int(m0_raw.get("uid"), 0),
            "live_gib": round(to_float(m0_raw.get("live_gib"), 0.0), 2),
            "display_summary": m0_raw.get("display_summary") or "display info unavailable",
            "display_count": to_int(m0_raw.get("display_count"), 0),
            "displays": m0_raw.get("displays") or [],
        }

        monitors: list[dict] = []
        token_q = f"token={quote(token, safe='')}&" if token else ""
        viewer = viewer_status() if any(
            bool(raw.get("online")) for raw in raw_monitors if to_int(raw.get("id"), 0) >= 1
        ) else "CLOSED"
        for raw in raw_monitors:
            mid = to_int(raw.get("id"), 0)
            if mid < 1:
                continue
            online = bool(raw.get("online"))
            port = to_int(raw.get("tunnel_port"), 0) or (5900 + mid)
            ctl_dir = self.monitors_dir / f"m{mid}"
            with self._lock:
                pv = dict(self._previews.get(str(mid), {}))
            has_preview = bool(pv.get("bytes"))
            preview = {
                "available": has_preview,
                "url": f"/api/monitors/{mid}/preview?{token_q}v={int(pv.get('mtime', 0) * 1000)}" if has_preview else "",
                "updated_at": pv.get("updated_at", pv.get("mtime", 0)),
                "error": pv.get("error", ""),
            }
            monitors.append({
                "id": mid,
                "key": f"m{mid}",
                "name": raw.get("name") or f"Monitor {mid}",
                "label": raw.get("label") or raw.get("name") or f"Monitor {mid}",
                "user": raw.get("user") or f"ghostdesk{mid}",
                "tunnel_port": port,
                "profile": raw.get("profile") or "standard",
                "resolution": raw.get("resolution") or "1920x1080",
                "hidpi": bool(raw.get("hidpi")),
                "online": online,
                "default": bool(raw.get("default")),
                "readonly": False,
                "live_gib": round(to_float(raw.get("live_gib"), 0.0), 2),
                "reserved_gib": round(to_float(raw.get("reserved_gib"), 0.0), 2),
                "viewer": viewer if online else "CLOSED",
                "tunnel": self._tunnel_listening(port) if online else False,
                "sleep_guard": pid_is_alive(read_first_line(ctl_dir / "caffeinate.pid")) if online else False,
                "display": raw.get("display_state") or ("OFFLINE" if not online else "Active"),
                "workspace": raw.get("workspace") or str(ctl_dir / "workspace"),
                "jobs": self._jobs_for(mid) if online else [],
                "password_mode": self._password_mode(mid),
                "preview": preview,
            })
        monitors.sort(key=lambda x: x["id"])
        default_id = to_int(snap.get("default_monitor_id"), 0) or self._default_monitor_id(monitors)
        if monitors and not any(m["default"] for m in monitors):
            for m in monitors:
                m["default"] = m["id"] == default_id

        if should_refresh:
            threading.Thread(target=self._refresh_previews, args=(monitors, active_id), daemon=True).start()

        return {
            "ok": True,
            "app": APP_NAME,
            "version": VERSION,
            "host": host,
            "monitor0": monitor0,
            "monitors": monitors,
            "default_monitor_id": default_id,
            "active_count": active_count,
            "safe_allocatable_gib": round(safe_alloc, 2),
            "pending_gib": round(pending_gib, 2),
            "reserve_gib": round(reserve_gib, 2),
            "server_time": now,
        }

    # ---------- actions ----------
    def _find_monitor(self, mid: int) -> dict | None:
        for monitor in self.discover_monitors():
            if monitor["id"] == mid:
                return monitor
        return None

    def run_action(self, mid: int, action: str, payload: dict | None = None) -> tuple[int, dict]:
        if mid == 0:
            return 403, {"ok": False, "error": "Monitor 0 is your Mac's original desktop — read-only and protected."}
        monitor = self._find_monitor(mid)
        if monitor is None:
            return 404, {"ok": False, "error": "Unknown monitor"}
        payload = payload or {}
        if action == "set_password":
            random_pw = bool(payload.get("random"))
            rebuild = bool(payload.get("rebuild")) and not random_pw
            mac_password = payload.get("mac_password")
            if random_pw:
                if payload.get("rebuild"):
                    msg = "Use your Mac login password to rebuild the account."
                    return 400, {"ok": False, "error": msg, "friendly": msg}
                proc = self._run_cli_elevated(
                    ["monitor", "password", str(mid), "--reset", "--random"], timeout=240.0
                )
            else:
                pw_error = mac_password_error(mac_password)
                if pw_error:
                    return 400, {"ok": False, "error": pw_error, "friendly": pw_error}
                if not isinstance(mac_password, str) or mac_password == "":
                    msg = "Enter your Mac login password, or generate a new password."
                    return 400, {"ok": False, "error": msg, "friendly": msg}
                args = ["monitor", "password", str(mid), "--reset"]
                if rebuild:
                    args.append("--rebuild-account")
                proc = self._run_cli_with_password(args, mac_password, timeout=240.0)
            out = ((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr and proc.stderr.strip() else "")).strip()
            if proc.returncode != 0:
                if random_pw:
                    message = out or f"ghostdesk monitor password exited with {proc.returncode}"
                    log_ui_error(f"password reset failed for Monitor {mid}: {message.replace(chr(10), ' | ')[:600]}")
                    return 500, {"ok": False, "error": message[-1200:], "friendly": summarize_cli_error(message)}
                details = sanitize_mac_details(out, mac_password) or f"ghostdesk monitor password exited with code {proc.returncode}."
                action_label = "account rebuild" if rebuild else "password change"
                log_ui_error(f"{action_label} failed for Monitor {mid}: {details.replace(chr(10), ' | ')[:800]}")
                failure = mac_password_failure(out, "Enter your Mac login password, or generate a new password.")
                if failure:
                    return failure
                # Return only sanitized details: sysadminctl output must never include the Mac password.
                if proc.returncode == 124:
                    friendly = "GhostDesk did not finish in time. Check for a macOS prompt, then try again."
                elif rebuild:
                    friendly = "GhostDesk could not rebuild the monitor account. See the details below."
                else:
                    friendly = "GhostDesk could not change the password. See the details below."
                can_rebuild = (not rebuild) and monitor.get("user") == f"ghostdesk{mid}"
                return 500, {
                    "ok": False,
                    "error": details,
                    "friendly": friendly,
                    "can_rebuild": can_rebuild,
                }
            self._invalidate(mid)
            result = {
                "ok": True,
                "message": out[-1200:],
                "password_mode": "random" if random_pw else "mac",
            }
            warning = sanitize_mac_details((proc.stderr or "").strip(), "" if random_pw else mac_password)
            if warning:
                result["warning"] = warning
            if random_pw:
                m = re.search(r"Reset password for '[^']+' \(Monitor \d+\): (\S+)", out)
                if m:
                    result["new_password"] = m.group(1)
            elif "recreated the" in out.lower():
                result["rebuilt"] = True
            return 200, result
        if action == "view":
            proc = self._run_cli(["-m", str(mid), "view"], timeout=60.0)
        elif action == "hide":
            proc = self._run_cli(["-m", str(mid), "hide"], timeout=60.0)
        elif action == "use":
            proc = self._run_cli(["use", str(mid)], timeout=60.0)
        elif action == "boot":
            proc = self._run_cli(["-m", str(mid), "boot"], timeout=60.0)
        elif action == "shutdown":
            proc = self._run_cli_elevated(["-m", str(mid), "shutdown"], timeout=180.0)
        elif action == "rename":
            name = clean_name(payload.get("name"))
            if not name:
                return 400, {"ok": False, "error": "Name cannot be empty (max 48 characters)."}
            proc = self._run_cli(["monitor", "rename", str(mid), name], timeout=60.0)
        elif action == "remove":
            proc = self._run_cli_elevated(["monitor", "remove", str(mid)], timeout=180.0)
        else:
            return 400, {"ok": False, "error": "Unsupported action"}
        output = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        if proc.returncode != 0:
            message = "\n".join(part for part in (err, output) if part) or f"GhostDesk CLI exited with {proc.returncode}"
            log_ui_error(f"action {action} failed for Monitor {mid}: {message.replace(chr(10), ' | ')[:600]}")
            friendly = summarize_cli_error(message)
            if action == "boot" and "refused:" in message.lower():
                plan_proc = self._run_cli(["monitor", "plan", "--monitor", str(mid), "--json"], timeout=15.0)
                plan_data = parse_json_output(plan_proc.stdout) if plan_proc is not None else {}
                if "fits" in plan_data and not plan_data.get("fits"):
                    friendly = describe_plan_short(plan_data)
            return 500, {"ok": False, "error": message[-900:], "friendly": friendly}
        self._invalidate(mid)
        if action == "remove":
            with self._lock:
                self._previews.pop(str(mid), None)
                self._last_preview_refresh.pop(str(mid), None)
        return 200, {"ok": True, "message": (output or f"Done: {action}")[-900:]}

    def run_monitor_job(self, kind: str, payload: dict) -> tuple[int, dict]:
        if kind == "plan":
            raw_res = payload.get("resolution", "1080p")
            resolution = clean_resolution(raw_res)
            if not resolution:
                return 400, {"ok": False, "error": "Invalid resolution. Use 1080p, 1440p, 4k, ultrawide, or WxH."}
            profile = str(payload.get("profile") or "standard").lower()
            if profile not in PROFILES:
                return 400, {"ok": False, "error": "Invalid profile. Use light, standard, or heavy."}
            hidpi = bool(payload.get("hidpi"))
            args = ["monitor", "plan", "--resolution", resolution, "--profile", profile]
            if hidpi:
                args.append("--hidpi")
            proc = self._run_cli(args + ["--json"], timeout=15.0)
            out = ((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr and proc.stderr.strip() else "")).strip()
            if proc.returncode not in (0, 1):
                return 500, {"ok": False, "error": out[-1500:] or f"ghostdesk monitor plan exited with {proc.returncode}"}
            plan = parse_json_output(proc.stdout)
            if "fits" not in plan:
                return 500, {"ok": False, "error": out[-1500:] or "ghostdesk monitor plan gave no result"}
            return 200, {
                "ok": True,
                "fits": bool(plan.get("fits")),
                "plan": plan,
                "details": plan_details_text(plan),
            }
        if kind == "create":
            raw_res = payload.get("resolution", "1080p")
            resolution = clean_resolution(raw_res)
            if not resolution:
                return 400, {"ok": False, "error": "Invalid resolution. Use 1080p, 1440p, 4k, ultrawide, or WxH."}
            profile = str(payload.get("profile") or "standard").lower()
            if profile not in PROFILES:
                return 400, {"ok": False, "error": "Invalid profile. Use light, standard, or heavy."}
            hidpi = bool(payload.get("hidpi"))
            name = clean_name(payload.get("name"))
            mac_password = payload.get("mac_password")
            pw_error = mac_password_error(mac_password)
            if pw_error:
                return 400, {"ok": False, "error": pw_error, "friendly": pw_error}
            use_mac_password = isinstance(mac_password, str) and mac_password != ""
            args = ["monitor", "create", "--resolution", resolution, "--profile", profile]
            if hidpi:
                args.append("--hidpi")
            if name:
                args += ["--name", name]
            if use_mac_password:
                proc = self._run_cli_with_password(args, mac_password, timeout=240.0)
            else:
                proc = self._run_cli_elevated(args, timeout=240.0)
            out = ((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr and proc.stderr.strip() else "")).strip()
            if proc.returncode != 0:
                message = out or f"ghostdesk monitor create exited with {proc.returncode}"
                low = message.lower()
                if use_mac_password:
                    failure = mac_password_failure(message, "Enter your Mac login password, or choose a separate password.")
                    if failure:
                        return failure
                friendly = summarize_cli_error(message)
                if "refused:" in low:
                    plan_args = ["monitor", "plan", "--resolution", resolution, "--profile", profile]
                    if hidpi:
                        plan_args.append("--hidpi")
                    plan_proc = self._run_cli(plan_args + ["--json"], timeout=15.0)
                    plan_data = parse_json_output(plan_proc.stdout) if plan_proc is not None else {}
                    if "fits" in plan_data and not plan_data.get("fits"):
                        friendly = describe_plan_short(plan_data)
                    return 500, {"ok": False, "error": message[-1500:], "friendly": friendly}
                if use_mac_password:
                    details = sanitize_mac_details(message, mac_password) or f"ghostdesk monitor create exited with code {proc.returncode}."
                    log_ui_error(f"monitor creation failed: {details.replace(chr(10), ' | ')[:800]}")
                    # Return only sanitized details: sysadminctl output must never include the Mac password.
                    friendly = "GhostDesk could not create the monitor. See the details below."
                    if proc.returncode == 124:
                        friendly = "GhostDesk did not finish in time. Check for a macOS prompt, then try again."
                    return 500, {
                        "ok": False,
                        "error": details,
                        "friendly": friendly,
                    }
                log_ui_error(f"monitor creation failed: {message.replace(chr(10), ' | ')[:600]}")
                return 500, {"ok": False, "error": message[-1500:], "friendly": friendly}
            self._invalidate(0)
            with self._lock:
                self._last_refresh = 0.0
            return 200, {"ok": True, "output": out[-3000:]}
        return 400, {"ok": False, "error": "Unsupported monitor action"}

    # ---------- static assets ----------
    def asset(self, name: str) -> tuple[bytes, str] | None:
        if name in ASSET_MIME:
            try:
                return (self.asset_dir / name).read_bytes(), ASSET_MIME[name]
            except OSError:
                return None
        if name.startswith("assets/"):
            filename = name[len("assets/"):]
            if filename == "AppIcon.icns" or not SAFE_ASSET_RE.match(filename) or ".." in filename:
                return None
            mime = IMAGE_MIME.get(Path(filename).suffix.lower())
            if not mime:
                return None
            try:
                return (self.asset_dir / "assets" / filename).read_bytes(), mime
            except OSError:
                return None
        return None

    def render_index(self, token: str) -> bytes:
        try:
            page = (self.asset_dir / "index.html").read_text(encoding="utf-8")
        except OSError:
            page = "<!DOCTYPE html><title>GhostDesk</title><h1>GhostDesk web app files are missing.</h1>"
        page = page.replace("__GHOSTDESK_TOKEN__", html.escape(token, quote=True))
        return page.encode("utf-8")


# Backward-compatible class name for older scripts.
SessionService = MonitorService


class Handler(BaseHTTPRequestHandler):
    server_version = "GhostDeskUI/" + VERSION
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:  # keep logs compact
        msg = fmt % args
        msg = re.sub(r"(token=)[^&\s\"]+", r"\1<redacted>", msg)
        sys.stderr.write("[ghostdesk-ui] " + msg + "\n")

    def _send(self, status: int, body, content_type: str = "application/json; charset=utf-8",
              extra_headers: dict[str, str] | None = None) -> None:
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if not (extra_headers and "Cache-Control" in extra_headers):
            self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except BrokenPipeError:
            pass

    def _send_json(self, status: int, obj: dict) -> None:
        self._send(status, json.dumps(obj), "application/json; charset=utf-8")

    def _authorized(self, parsed, allow_query: bool = False) -> bool:
        token = self.headers.get("X-GhostDesk-Token", "")
        if allow_query and not token:
            token = parse_qs(parsed.query).get("token", [""])[0]
        return secrets.compare_digest(token, self.server.token)  # type: ignore[attr-defined]

    def _read_json_body(self) -> dict | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            return None
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None
        return payload if isinstance(payload, dict) else None

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        route = parsed.path
        if route == "/api/health":
            return self._send_json(200, {"ok": True, "app": APP_NAME, "version": VERSION})
        if route in ("/api/state", "/api/sessions"):
            if not self._authorized(parsed, allow_query=True):
                return self._send_json(403, {"ok": False, "error": "Missing or invalid UI token"})
            active = parse_qs(parsed.query).get("active", [""])[0]
            return self._send_json(200, self.server.service.snapshot(active_id=active, token=self.server.token))  # type: ignore[attr-defined]
        m = re.fullmatch(r"/api/(?:monitors|sessions)/([0-9]+|host)/preview", route)
        if m:
            if not self._authorized(parsed, allow_query=True):
                return self._send_json(403, {"ok": False, "error": "Missing or invalid UI token"})
            key = m.group(1)
            result = self.server.service.get_preview(key)  # type: ignore[attr-defined]
            if not result:
                return self._send_json(404, {"ok": False, "error": "No preview yet"})
            data, mime = result
            return self._send(200, data, mime, {"Cache-Control": "no-cache"})
        if route in ("/", "/index.html"):
            if not self._authorized(parsed, allow_query=True):
                gate = GATE_HTML.encode("utf-8")
                return self._send(403, gate, "text/html; charset=utf-8", {
                    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src 'self'",
                    "X-Frame-Options": "SAMEORIGIN",
                })
            page = self.server.service.render_index(self.server.token)  # type: ignore[attr-defined]
            return self._send(200, page, "text/html; charset=utf-8", {
                "Content-Security-Policy": CSP,
                "X-Frame-Options": "SAMEORIGIN",
            })
        if route in ("/app.js", "/style.css") or route.startswith("/assets/"):
            found = self.server.service.asset(route.lstrip("/"))  # type: ignore[attr-defined]
            if found is None:
                return self._send_json(404, {"ok": False, "error": "Not found"})
            data, mime = found
            return self._send(200, data, mime)
        return self._send_json(404, {"ok": False, "error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        route = parsed.path
        if not self._authorized(parsed):
            return self._send_json(403, {"ok": False, "error": "Missing or invalid UI token"})

        if route == "/api/monitors":
            payload = self._read_json_body()
            if payload is None:
                return self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
            action = payload.get("action")
            if action not in ("plan", "create"):
                return self._send_json(400, {"ok": False, "error": "Unsupported monitor action"})
            status, body = self.server.service.run_monitor_job(action, payload)  # type: ignore[attr-defined]
            return self._send_json(status, body)

        m = re.fullmatch(r"/api/(?:monitors|sessions)/([0-9]+)/action", route)
        if not m:
            return self._send_json(404, {"ok": False, "error": "Not found"})
        mid = int(m.group(1))
        payload = self._read_json_body()
        if mid != 0 and payload is None:
            return self._send_json(400, {"ok": False, "error": "Invalid JSON body"})
        action = payload.get("action") if isinstance(payload, dict) else "hide"
        if not isinstance(action, str):
            return self._send_json(400, {"ok": False, "error": "Missing action"})
        status, body = self.server.service.run_action(mid, action, payload or {})  # type: ignore[attr-defined]
        return self._send_json(status, body)


def make_server(host: str, port: int, service: MonitorService) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    httpd.service = service  # type: ignore[attr-defined]
    httpd.token = secrets.token_urlsafe(24)  # type: ignore[attr-defined]
    return httpd


def write_token_file(path: Path, token: str) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
        tmp.write_text(token + "\n", encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        return True
    except OSError as exc:
        print(f"Warning: could not write UI access token file {path}: {exc}", file=sys.stderr)
        return False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GhostDesk multi-monitor web app server")
    parser.add_argument("--port", type=int, default=int(os.environ.get("GHOSTDESK_UI_PORT", DEFAULT_PORT)))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--open", action="store_true", help="Open the dashboard in the default browser")
    parser.add_argument("--refresh-interval", type=float, default=REFRESH_INTERVAL)
    parser.add_argument("--token-file", default=None, help="Where to write the private access token (default: ~/.ghostdesk_ui_token_<port>)")
    args = parser.parse_args(argv)

    global_dir = Path(os.environ.get("GHOSTDESK_GLOBAL_DIR", DEFAULT_GLOBAL_DIR))
    service = MonitorService(global_dir, None, refresh_interval=args.refresh_interval)
    try:
        httpd = make_server(args.host, args.port, service)
    except OSError as exc:
        print(f"Could not start GhostDesk web UI on {args.host}:{args.port}: {exc}", file=sys.stderr)
        return 1
    actual_port = httpd.server_address[1]
    token_file = (Path(args.token_file).expanduser() if args.token_file
                  else Path.home() / f"{TOKEN_FILE_PREFIX}{actual_port}")
    write_token_file(token_file, httpd.token)
    token_url = f"http://127.0.0.1:{actual_port}/?token={quote(httpd.token, safe='')}"
    print(f"GhostDesk web app running at http://127.0.0.1:{actual_port}/ (private link in {token_file})", flush=True)

    def _request_stop(signum, frame) -> None:  # noqa: ARG001
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _request_stop)
    signal.signal(signal.SIGINT, _request_stop)
    if args.open:
        threading.Timer(0.3, lambda: webbrowser.open(token_url)).start()
    try:
        httpd.serve_forever(poll_interval=0.25)
    finally:
        httpd.server_close()
        try:
            if token_file.is_file() and token_file.read_text(encoding="utf-8").strip() == httpd.token:
                token_file.unlink()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
