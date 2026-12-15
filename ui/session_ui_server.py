#!/usr/bin/env python3
"""GhostDesk Session Switcher UI server.

Serves a local dashboard that previews every isolated GhostDesk session
(Session 1 = general / Whatever, Session 2 = hackathontools) and runs a small
set of explicit actions against them.

Browsing the dashboard is read-only: it only reads session status and takes
headless screenshots with `ghostdesk peek`. Nothing in a session is focused,
typed into, stopped, or restarted while you browse. The only actions that
touch a session are the explicit buttons in the app:
  - Open screen     -> opens the Screen Sharing viewer for that session
  - Hide screens    -> hides the Screen Sharing windows
  - Make default    -> sets which session terminal commands use by default

The server binds 127.0.0.1 only and requires a per-run token for the dashboard,
API reads, previews and actions. The token is written to a 0600 file in the
primary user's home folder (`~/.ghostdesk_ui_token_<port>`) so the app and
`ghostdesk ui` can open the dashboard, while other local accounts cannot read
session data or run actions. Browsing never modifies a running session.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import secrets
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
VERSION = "3.3.0"
DEFAULT_GLOBAL_DIR = "/Users/Shared/ghostdesk"
DEFAULT_PORT = 4780
REFRESH_INTERVAL = 2.0
PASSIVE_REFRESH_INTERVAL = 6.0
MAX_BODY = 4096
TOKEN_FILE_PREFIX = ".ghostdesk_ui_token_"

GATE_HTML = (
    "<!DOCTYPE html><html><head><meta charset='utf-8'><title>GhostDesk Sessions</title>"
    "<meta name='viewport' content='width=device-width, initial-scale=1'>"
    "<style>body{margin:0;background:#080b13;color:#e7eaf1;font-family:-apple-system,system-ui,sans-serif;"
    "display:flex;align-items:center;justify-content:center;height:100vh}"
    ".box{max-width:420px;padding:32px;text-align:center}"
    "img{width:88px;height:88px;border-radius:24px;margin-bottom:18px;"
    "box-shadow:0 18px 40px -18px rgba(138,162,255,.7)}"
    "h1{font-size:22px;margin:0 0 10px}p{color:#8b93a5;line-height:1.6;margin:0;font-size:14px}"
    "code{color:#c7d2fe;background:rgba(138,162,255,.12);padding:2px 6px;border-radius:6px}</style></head>"
    "<body><div class='box'><img src='/assets/ghost.png' alt=''>"
    "<h1>GhostDesk Sessions is locked</h1>"
    "<p>Open <strong>GhostDesk Sessions.app</strong> or run <code>ghostdesk ui</code> "
    "to get your private link.</p></div></body></html>"
)

CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'; form-action 'none'"
)

ENV_LINE_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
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
        text = path.read_text(encoding="utf-8")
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


def detect_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    head = data[:512].lstrip()
    if head.startswith(b"<svg") or head.startswith(b"<?xml") or head.startswith(b"<!DOCTYPE svg"):
        return "image/svg+xml"
    return "application/octet-stream"


class SessionService:
    def __init__(self, global_dir: Path, cli_path: str | None = None,
                 refresh_interval: float = REFRESH_INTERVAL):
        self.global_dir = Path(global_dir)
        self.sessions_dir = self.global_dir / "sessions"
        self.asset_dir = Path(__file__).resolve().parent
        self.refresh_interval = refresh_interval
        uid = getattr(os, "getuid", lambda: 0)()
        self.cache_dir = Path(tempfile.gettempdir()) / f"ghostdesk-ui-{uid}"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cli_path = cli_path or self._find_cli()
        self._lock = threading.Lock()
        self._preview_locks: dict[str, threading.Lock] = {}
        self._previews: dict[str, dict] = {}
        self._status_cache: dict[str, tuple[float, dict]] = {}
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

    def default_session_name(self) -> str:
        try:
            raw = (self.global_dir / "default_session").read_text(encoding="utf-8").strip()
            return raw.splitlines()[0].strip() if raw else ""
        except OSError:
            return ""

    def discover_sessions(self) -> list[dict]:
        items: list[dict] = []
        if not self.sessions_dir.is_dir():
            return items
        default_name = self.default_session_name()
        for env_file in sorted(self.sessions_dir.glob("*/session.env")):
            sid = env_file.parent.name
            if not SAFE_ID_RE.match(sid):
                continue
            env = parse_env_file(env_file)
            try:
                number = int(env.get("SESSION_NUMBER", "0") or 0)
            except ValueError:
                number = 0
            try:
                port = int(env.get("SESSION_TUNNEL_PORT", "0") or 0)
            except ValueError:
                port = 0
            if not port and number:
                port = 5900 + number
            items.append({
                "id": sid,
                "label": env.get("SESSION_LABEL") or sid.replace("-", " ").title(),
                "number": number or (len(items) + 1),
                "user": env.get("SESSION_USER") or env.get("BG_USER") or "ghostdesk",
                "tunnel_port": port or 5901,
                "default": sid == default_name,
                "workspace": str(env_file.parent / "workspace"),
            })
        items.sort(key=lambda s: (s["number"], s["id"]))
        if items and not any(s["default"] for s in items):
            items[0]["default"] = True
        return items

    # ---------- CLI bridge ----------
    def _run_cli(self, args: list[str], timeout: float = 5.0):
        if not self.cli_path:
            return None
        try:
            return subprocess.run(
                [self.cli_path, *args],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None

    def _status_for(self, sid: str, use_cache: bool = True) -> dict:
        now = time.time()
        with self._lock:
            cached = self._status_cache.get(sid)
            if use_cache and cached and now - cached[0] < 1.0:
                return dict(cached[1])
        status: dict = {}
        proc = self._run_cli(["--session", sid, "status", "--json"], timeout=4.0)
        if proc is not None and proc.returncode == 0:
            for line in proc.stdout.splitlines():
                line = line.strip()
                if line.startswith("{"):
                    try:
                        status = json.loads(line)
                        break
                    except json.JSONDecodeError:
                        continue
        with self._lock:
            self._status_cache[sid] = (now, dict(status))
        return status

    # ---------- previews ----------
    def _refresh_one(self, sid: str) -> None:
        lock = self._preview_locks.setdefault(sid, threading.Lock())
        if not lock.acquire(blocking=False):
            return
        try:
            out = self.cache_dir / f"{sid}.preview"
            try:
                out.unlink()
            except FileNotFoundError:
                pass
            proc = self._run_cli(["--session", sid, "peek", str(out)], timeout=8.0)
            if proc is None or proc.returncode != 0 or not out.is_file():
                err = "Preview unavailable"
                if proc is not None:
                    err = (proc.stderr.strip() or proc.stdout.strip() or err)
                # Drop the old image so the dashboard shows the error instead of
                # a stale screenshot that looks current.
                with self._lock:
                    self._previews[sid] = {"error": err[:200]}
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
                old = self._previews.get(sid, {})
                if old.get("bytes") == data and old.get("bytes"):
                    # Same pixels: keep the image URL stable, but record that a
                    # fresh screenshot was taken just now.
                    old["error"] = ""
                    old["updated_at"] = now_ts
                    self._previews[sid] = old
                else:
                    self._previews[sid] = {
                        "bytes": data,
                        "mime": mime,
                        "mtime": now_ts,
                        "updated_at": now_ts,
                        "error": "",
                    }
        except Exception as exc:  # noqa: BLE001 - preview failures must never crash the server
            with self._lock:
                self._previews[sid] = {"error": str(exc)[:200]}
        finally:
            lock.release()

    def _refresh_previews(self, sessions: list[dict], active_id: str) -> None:
        try:
            now = time.time()
            for session in sessions:
                sid = session["id"]
                status = self._status_for(sid)
                if not status.get("online"):
                    continue
                is_active = (not active_id) or (sid == active_id)
                interval = (self.refresh_interval if is_active
                            else max(self.refresh_interval * 3.0, PASSIVE_REFRESH_INTERVAL))
                with self._lock:
                    last = self._last_preview_refresh.get(sid, 0.0)
                if now - last < interval:
                    continue
                with self._lock:
                    self._last_preview_refresh[sid] = now
                self._refresh_one(sid)
        finally:
            with self._lock:
                self._refreshing = False

    def get_preview(self, sid: str) -> tuple[bytes, str] | None:
        with self._lock:
            pv = self._previews.get(sid)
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
        sessions = self.discover_sessions()
        if should_refresh:
            threading.Thread(target=self._refresh_previews, args=(sessions, active_id), daemon=True).start()
        out: list[dict] = []
        token_q = f"token={quote(token, safe='')}&" if token else ""
        for session in sessions:
            status = self._status_for(session["id"])
            with self._lock:
                pv = dict(self._previews.get(session["id"], {}))
            has_preview = bool(pv.get("bytes"))
            preview = {
                "available": has_preview,
                "url": f"/api/sessions/{session['id']}/preview?{token_q}v={int(pv.get('mtime', 0) * 1000)}" if has_preview else "",
                "updated_at": pv.get("updated_at", pv.get("mtime", 0)),
                "error": pv.get("error", ""),
            }
            out.append({
                **session,
                "online": bool(status.get("online")),
                "viewer": status.get("viewer", "CLOSED"),
                "tunnel": bool(status.get("tunnel")),
                "sleep_guard": bool(status.get("sleep_guard")),
                "display": status.get("display") or "OFFLINE",
                "workspace": status.get("workspace") or session["workspace"],
                "jobs": status.get("jobs") or [],
                "preview": preview,
            })
        return {
            "ok": True,
            "app": APP_NAME,
            "version": VERSION,
            "sessions": out,
            "server_time": now,
        }

    # ---------- actions ----------
    def run_action(self, sid: str, action: str) -> tuple[int, dict]:
        sessions = {s["id"] for s in self.discover_sessions()}
        if sid not in sessions:
            return 404, {"ok": False, "error": "Unknown session"}
        if action == "view":
            proc = self._run_cli(["--session", sid, "view"], timeout=20.0)
        elif action == "hide":
            proc = self._run_cli(["hide"], timeout=10.0)
        elif action == "use":
            proc = self._run_cli(["use", sid], timeout=10.0)
        else:
            return 400, {"ok": False, "error": "Unsupported action"}
        if proc is None:
            return 502, {"ok": False, "error": "GhostDesk CLI did not respond"}
        output = proc.stdout.strip() or proc.stderr.strip()
        if proc.returncode != 0:
            return 500, {"ok": False, "error": output[-600:] or f"GhostDesk CLI exited with {proc.returncode}"}
        return 200, {"ok": True, "message": output[-600:]}

    # ---------- static assets ----------
    def asset(self, name: str) -> tuple[bytes, str] | None:
        if name in ASSET_MIME:
            try:
                return (self.asset_dir / name).read_bytes(), ASSET_MIME[name]
            except OSError:
                return None
        if name.startswith("assets/"):
            filename = name[len("assets/"):]
            if not SAFE_ASSET_RE.match(filename) or ".." in filename:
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
            page = "<!DOCTYPE html><title>GhostDesk Sessions</title><h1>GhostDesk Sessions UI files are missing.</h1>"
        page = page.replace("__GHOSTDESK_TOKEN__", html.escape(token, quote=True))
        return page.encode("utf-8")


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

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        route = parsed.path
        if route == "/api/health":
            return self._send_json(200, {"ok": True, "app": APP_NAME, "version": VERSION})
        if route == "/api/sessions":
            if not self._authorized(parsed, allow_query=True):
                return self._send_json(403, {"ok": False, "error": "Missing or invalid UI token"})
            active = parse_qs(parsed.query).get("active", [""])[0]
            return self._send_json(200, self.server.service.snapshot(active_id=active, token=self.server.token))  # type: ignore[attr-defined]
        m = re.fullmatch(r"/api/sessions/([A-Za-z0-9_-]+)/preview", route)
        if m:
            if not self._authorized(parsed, allow_query=True):
                return self._send_json(403, {"ok": False, "error": "Missing or invalid UI token"})
            result = self.server.service.get_preview(m.group(1))  # type: ignore[attr-defined]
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
        m = re.fullmatch(r"/api/sessions/([A-Za-z0-9_-]+)/action", route)
        if not m:
            return self._send_json(404, {"ok": False, "error": "Not found"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            return self._send_json(400, {"ok": False, "error": "Invalid request body"})
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self._send_json(400, {"ok": False, "error": "Invalid JSON"})
        action = payload.get("action") if isinstance(payload, dict) else None
        if not isinstance(action, str):
            return self._send_json(400, {"ok": False, "error": "Missing action"})
        status, body = self.server.service.run_action(m.group(1), action)  # type: ignore[attr-defined]
        return self._send_json(status, body)


def make_server(host: str, port: int, service: SessionService) -> ThreadingHTTPServer:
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
    parser = argparse.ArgumentParser(description="GhostDesk Session Switcher UI server")
    parser.add_argument("--port", type=int, default=int(os.environ.get("GHOSTDESK_UI_PORT", DEFAULT_PORT)))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--open", action="store_true", help="Open the dashboard in the default browser")
    parser.add_argument("--refresh-interval", type=float, default=REFRESH_INTERVAL)
    parser.add_argument("--token-file", default=None, help="Where to write the private access token (default: ~/.ghostdesk_ui_token_<port>)")
    args = parser.parse_args(argv)

    global_dir = Path(os.environ.get("GHOSTDESK_GLOBAL_DIR", DEFAULT_GLOBAL_DIR))
    service = SessionService(global_dir, None, refresh_interval=args.refresh_interval)
    try:
        httpd = make_server(args.host, args.port, service)
    except OSError as exc:
        print(f"Could not start GhostDesk Session UI on {args.host}:{args.port}: {exc}", file=sys.stderr)
        return 1
    actual_port = httpd.server_address[1]
    token_file = (Path(args.token_file).expanduser() if args.token_file
                  else Path.home() / f"{TOKEN_FILE_PREFIX}{actual_port}")
    write_token_file(token_file, httpd.token)
    token_url = f"http://127.0.0.1:{actual_port}/?token={quote(httpd.token, safe='')}"
    print(f"GhostDesk Session UI running at http://127.0.0.1:{actual_port}/ (private link in {token_file})", flush=True)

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
