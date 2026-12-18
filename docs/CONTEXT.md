# GhostDesk Architecture & Context (v4.2.0)

GhostDesk turns one Mac into a manager for an unbounded set of isolated virtual monitors, bounded only by live RAM. This document explains the model, the isolation mechanics, the RAM telemetry and gate, and the web app.

## 1. Why separate Aqua sessions

A virtual display created inside your own login session shares the cursor, keyboard focus, window grid, Dock, Cmd+Tab switcher, clipboard and browser profiles with your work. GhostDesk avoids this by running each virtual monitor as a separate macOS user in its own Aqua `WindowServer` session, with a `CGVirtualDisplay` attached inside that session. Screen Sharing reaches it over localhost, so mouse/keys/windows inside a monitor never reach Monitor 0 or another monitor.

## 2. Monitor 0 — Original Session (Host Console)

Monitor 0 represents your primary physical login session. It is **read-only and protected**:

- Console owner from `stat -f "%Su" /dev/console` (fallback `id -un`), plus UID.
- Display list from `/Users/Shared/ghostdesk/bin/vdisplay --info`; if that binary is unavailable, an in-process CoreGraphics query, then a `system_profiler SPDisplaysDataType` summary (3 s limit, result cached for 30 s).
- Live RSS = sum of `ps -axo uid=,rss=` for the console user's UID.
- Status string: `ACTIVE (Original Session — Protected)`.
- Every mutating command targeting `-m 0` exits `1` with a protection notice.

## 3. Virtual monitors `1..N` — unbounded IDs

IDs auto-increment with no fixed cap in code (`next_monitor_id` finds the highest existing `m<ID>` + 1; removed IDs are reused only if they were the highest). Each monitor `m<ID>` has:

| Item | Location / mechanism |
| :--- | :--- |
| State folder | `/Users/Shared/ghostdesk/monitors/m<ID>/` (host-owned, mode `1700` sticky; monitor user gets read-only ACL on `monitor.env`/`display.env` and read-write ACL only on `workspace/`, `jobs/`, `queue/` and runtime state files; `login_password` is host-only mode `600`) |
| Identity | `monitor.env`: `MONITOR_ID`, `NAME`, `LABEL`, `BG_USER=ghostdesk<ID>`, `TUNNEL_PORT`, `PROFILE`, `CREATED_AT` |
| Local account | `ghostdesk<ID>` created with `sysadminctl -addUser` (with `-adminUser <Mac user> -adminPassword <Mac password>` when using the optional Mac login password, so the account gets the password and Secure Token correctly); by default there is no saved login password, so the created account keeps an internal random password GhostDesk does not store or show. A password can be set in the web app (More info → Login password) or with explicit CLI flags (`--mac-password` marker `__MAC_LOGIN_PASSWORD__`, or `--random-password` saved in `login_password`, mode `600`); added to `com.apple.access_ssh` and `com.apple.access_screensharing` via `dseditgroup` when those groups exist and membership is checked |
| LaunchAgent | `/Users/ghostdesk<ID>/Library/LaunchAgents/com.ghostdesk.runner.plist` (`LimitLoadToSessionType = Aqua`, `RunAtLoad`), running `/Users/Shared/ghostdesk/runner.sh m<ID>` |
| Tunnel | Loopback forward `127.0.0.1:<TUNNEL_PORT> -> 127.0.0.1:5900`, port probed from `5900 + ID` upward if occupied |
| Viewer | `open -n -g -a "Screen Sharing" "vnc://ghostdesk<ID>@localhost:<TUNNEL_PORT>"` — one separate client per monitor, opened by `view` only while the monitor is online; choose Log In if Screen Sharing asks (never mirrors the host). The F9 helper selects View → Adaptive Quality automatically for GhostDesk viewers when it has Accessibility |
| Virtual display | `vdisplay --serial <ID>` inside the Aqua session; geometry in `display.env` (`VD_WIDTH`, `VD_HEIGHT`, `VD_REFRESH` default 30, `VD_HIDPI`), runtime state in `display_state` |
| Runner | `runner.sh m<ID>` writes `runner.pid`, exports `GHOSTDESK_MONITOR`, runs `bin/ghostdesk-speed` for fast session defaults and `bin/ghostdesk-wallpaper` for a static wallpaper, and serves `queue/`, `jobs/`, `workspace/`, clipboard, peek/record |
| Default monitor | `/Users/Shared/ghostdesk/default_monitor` (set by `ghostdesk use`) |

`src/vdisplay.m` queries the active display count dynamically (`CGGetActiveDisplayList(0, NULL, &count)`), clamps sizes to 7680×4320, accepts `--serial`, `--info`, `--refresh`, `--hidpi`, and writes state to the monitor folder. There is no 1-monitor or 4-monitor cap anywhere.

### Automation environment

`ghostdesk automation check` uses `vdisplay --info` (now including refresh rate and 1x/HiDPI), the compiled `permissions` helper (Accessibility, Post Events, Input Monitoring, Screen Recording) and a comparison with `display.env`. `ghostdesk -m <ID> automation setup` runs `speed --resolution WxH --refresh 60`, requires the live state to report `ACTIVE <W>x<H>@60Hz 1x`, and verifies inside the monitor that the main display is at `(0, 0)` with no HiDPI. `ghostdesk -m <ID> automation test` runs `src/clickprobe.m` inside the monitor: a full-screen target window receives clicks posted by `gclick` at `(0, 0)` and the display center, then reports per-click pixel error. `ghostdesk automation start` orchestrates the whole flow in `scripts/automation_env.py`: it picks the default monitor or runs `monitor create ... --random-password`, resets a missing login password with `monitor password <ID> --reset --random`, starts `ghostdesk -m <ID> boot` and polls `status --json` until the session is online while showing the sign-in details, then runs the same display setup, opens the monitor's permission panes and re-checks after Enter (or reports what is missing with `--no-input`), runs the click test, calls `hide` on success, and with `--macro` runs `automation run`. `ghostdesk -m <ID> automation run` pushes a local file or folder to `workspace/macro/` and runs it with `exec` (or `start --job macro` with `--background`); the CLI wrapper passes the hidden helper options before user arguments so macro arguments after the path reach the macro. None of these commands changes the macro or the host display arrangement. See `docs/MAC_AUTOMATION.md`.

### Speed defaults

Screen Sharing lag is CPU/GPU-bound, not RAM-bound. `scripts/speed.sh` (installed as `/Users/Shared/ghostdesk/bin/ghostdesk-speed`) runs as the monitor user at session start: it sets `com.apple.universalaccess reduceTransparency`/`reduceMotion`, disables `NSAutomaticWindowAnimationsEnabled` and `NSWindowResizeTime` animations, calms the Dock/Spaces and turns Stage Manager off for that user only, then restarts that session's Dock/SystemUIServer/WindowManager. `src/wallpaper.m` (installed as `bin/ghostdesk-wallpaper`) creates a solid 32×32 PNG in the monitor user's Caches and calls `NSWorkspace setDesktopImageURL:forScreen:options:error:` for every screen in the session (no Automation permission; only Apple's own `/System/` and `/Library/` wallpapers are replaced, so any picture the user picked is kept). The runner schedules the wallpaper helper after `start_vdisplay` and after `reload-display`. The fastest default display is 1280×720 at 30 Hz without HiDPI: new monitors write `VD_WIDTH=1280`, `VD_HEIGHT=720`, `VD_REFRESH=30` and `VD_HIDPI=0`, and `ghostdesk -m <ID> speed` applies the same settings live via a monitor `exec` plus display reload (it keeps a display that is already smaller than 1280×720). `ghostdesk perf` reports display load, App Nap state and top CPU processes.
 For each GhostDesk Screen Sharing viewer (visible or hidden; the window title or document shows `localhost` or `ghostdesk`, so personal Screen Sharing sessions are left unchanged), the F9 helper (`src/hotkey.m`) uses its Accessibility permission to press View → Adaptive Quality in that viewer's menu bar once per Screen Sharing process, so Screen Sharing uses the fastest quality by default. It retries while the viewer connects and leaves the viewer unchanged if the item is missing (for example a High Performance connection) or the menu is not in English.

### Naming

- `monitor create --name "<label>"` or `monitor rename <ID> "<new name>"` update `NAME` and `LABEL` in `monitor.env`. Names are trimmed, spaces collapsed, clipped to 48 characters, and stripped of control characters and `< > & " ' \` $ / \` in both the CLI and the web server.
- `-m` / `--monitor` resolves ID, `m<ID>`, or name (case-insensitive, also matches the account name). A name may be reused only if unique for the chosen monitor; commands prefer an exact ID match.
- `ghostdesk monitors --json` exposes `name`, `label`, `id`, `default`, `online`, `live_gib`, `reserved_gib`, and display/job details for scripts and the web app.

## 4. Live RAM telemetry (`scripts/ram_guard.py`)

Pure standard-library Python 3, invoked by the CLI and the web server. Subcommands: `status`, `monitor0`, `monitor <ID>`, `plan`, all with `--json`.

- **Total RAM:** `sysctl -n hw.memsize` → GiB (`1024^3` bytes).
- **Page size:** `sysctl -n hw.pagesize` read dynamically (16384 Apple Silicon, 4096 Intel).
- **Used:** `vm_stat` pages: `(Pages active − Pages purgeable + Pages wired down + Pages occupied by compressor) × pagesize`.
- **Available:** `Total − Used`.
- **Pressure:** `sysctl -n kern.memorystatus_vm_pressure_level` → `1` NORMAL, `2` WARN, `4` CRITICAL; swap from `sysctl -n vm.swapusage`.
- **Per-monitor live RSS:** `ps -axo uid=,rss=` summed per `ghostdesk<ID>` UID. Shown as *Live* beside the *Reserved* budget.
- **Monitor 0 RSS:** same method for the console user's UID.
- On Linux dev hosts, `/proc/meminfo` is the fallback; telemetry commands are resolved through `PATH`, so fake binaries can simulate any Mac.

## 5. RAM budget & strict gate

For a requested monitor (width × height, HiDPI flag, profile):

1. Base isolated Aqua session: **1.15 GiB**.
2. Framebuffer + Metal compositing surfaces: `w × h × (4 if hidpi else 1) × 4 bytes × 4 surfaces` → GiB.
3. RFB encoder overhead: **0.12 GiB**.
4. Workload profile: `light` **+0.65**, `standard` **+1.45**, `heavy` **+2.75** GiB.

Resulting examples: 1080p light ≈ 1.95 GiB, 1080p standard ≈ 2.75 GiB, 1080p heavy ≈ 4.05 GiB, 1440p standard ≈ 3.11 GiB, 4K HiDPI heavy ≈ 4.51 GiB.

Safety calculation:

- **Host Safety Reserve:** `2.00 GiB` for the kernel and Monitor 0.
- **Pending baseline:** for online monitors, `Σ max(0, reserved − live)` (monitors that have not reached their minimum footprint yet).
- **Safe Allocatable:** `max(0, Available − 2.00 − Pending baseline)`.
- **Max additional monitors fit now:** `floor(Safe Allocatable / Needed)`.

The plan/create/boot summary block prints the monitor's config, `Needs`, `Free RAM`, `Kept for macOS`, `Safe to use`, `Memory pressure` (plus `Running monitors` and `Pending reserve` when they are not zero), then either `OK` or a plain-language `REFUSED` reason with `What to do` steps that match the cause (memory pressure vs. RAM shortage, including smaller options that fit now). The JSON output still exposes `max_additional` and all raw numbers.

**Hard refusal, no bypass:** create or offline boot exits `1` when `Needed > Safe Allocatable + tolerance` or `pressure_level >= 2`. There is no `--force` flag. `monitor plan` also exits `1` on refusal so scripts can branch on it.

Monitor 0 is never counted as pending or removable; its live RSS is part of the host used RAM, and its reserve is the fixed 2.00 GiB safety layer.

## 6. Boot flow & session-limit diagnostic

Offline `ghostdesk -m <ID> boot`:

1. Run the RAM gate for that monitor's stored config (`exclude_pending_id=<ID>`). On refusal: exit `1`, nothing changes.
2. Ensure the LaunchAgent is loaded (`launchctl bootstrap gui/<uid>` / `asuser`) and the monitor's SSH tunnel is up.
3. Signal/wait for `runner.sh m<ID>` to start `vdisplay` and write `display_state`.
4. Open an independent Screen Sharing viewer (hidden with `--hide`).
5. Wait up to ~24 s for `runner.pid` and display state. If the monitor user's Dock/Finder never appears (macOS concurrent GUI login ceiling or not yet signed in), print a session-limit diagnostic and exit `1`: the monitor stays offline, check `log show` / `ghostdesk doctor`, stop an idle monitor or reboot, instead of hanging.

`shutdown` reverses this: stops jobs, kills the viewer link and tunnel, boots out the LaunchAgent, and boots out the user's Aqua session, freeing live RAM so `Safe Available` grows again.

## 7. Web app (`ui/session_ui_server.py`)

- Python 3 `ThreadingHTTPServer` on `127.0.0.1:4780` (configurable), with a per-run token written to `~/.ghostdesk_ui_token_<port>` (mode `600`).
- Unauthorized requests get a 403 JSON error or the token-gate page. The dashboard, `/api/state` (alias `/api/sessions`), previews `/api/monitors/<id>/preview` (alias sessions), and action/create endpoints all require the token.
- `GET /api/state` returns host RAM, Monitor 0 info, every monitor with name/label/profile/display/live/reserved/online/default/jobs, `password_mode` (`mac`, `random` or `none`, never the password), and preview URLs. Each refresh runs one `ghostdesk monitors --json` call (shared for 0.75 s across concurrent requests) and reads job files and the sleep-guard PID locally; tunnel state uses a cached `lsof` listener check and viewer state uses `pgrep` + `lsappinfo`, so it does not spawn a `status --json` call per online monitor.
- `POST /api/monitors/<id>/action` supports `view`, `hide`, `use`, `boot`, `shutdown`, `rename`, `remove` and `set_password`; Monitor 0 returns **HTTP 403**. The CLI bridge sends output to temporary files and gives non-password commands an empty stdin, so a background child cannot block the response and `sudo` cannot wait at a hidden prompt in the server's Terminal. `shutdown` and `remove` run through one `osascript … with administrator privileges` prompt on macOS; timeouts stop the helper's whole process group and return a clear "did not finish within N seconds" message. Actions that may show a macOS password allow up to 60 seconds (`shutdown`/`remove` up to 180 seconds); viewer status uses `lsappinfo` when available; AppleScript calls for the status fallback, hide, activation and quit are limited to 2–10 seconds in the CLI, so a pending Automation prompt cannot stall a status check or action for a minute. `set_password` takes `mac_password` (default), `random: true`, `rebuild: true` (Mac password only, after the user confirms in the UI), or `clear: true` (removes the saved password and returns the monitor to the default "nothing" state). The Mac-password path sends the password only on stdin (`monitor password <ID> --reset --mac-password-stdin`, plus `--rebuild-account` only for an explicit rebuild), never logs or returns it, uses fixed messages for wrong/empty/non-admin passwords, and returns password-redacted diagnostic details for other CLI failures (also written to the server's terminal log). Normal changes verify the password and fall back to `dscl` without deleting anything; generic failures return `can_rebuild: true` so the UI can offer a confirmed rebuild button. Successful responses include sanitized stderr as `warning` when present and `rebuilt: true` after an explicit rebuild. The random path returns the new random password once for the UI to show.
- `POST /api/monitors` supports `action: plan|create` (resolution, hidpi, profile, name). `create` never takes a Mac password: it runs the CLI elevated via `osascript … with administrator privileges` and creates the monitor with no saved login password by default (the new account gets an internal random password that GhostDesk does not store or show), since `sysadminctl`/`launchctl` need admin rights; the elevated shell keeps the login user's `HOME` and `GHOSTDESK_LOGIN_USER`. Set a login password later in *More info → Login password*. The UI disables **Create** when the plan refuses.
- `GHOSTDESK_BIN` overrides the CLI path for tests/mock demos.
- Front end (`index.html`, `app.js`, `style.css`): clean dark dashboard with a read-only *Your desktop* card (Monitor 0), virtual monitor cards with previews and name/status, a compact Memory panel (used/free/safe + plain pressure label), a selected-monitor dock (Start/Open screen, Hide screen, Stop), a collapsed *More info* drawer (rename, account/screen/memory/folder details, **Login password** panel, jobs when present, Make default, Remove monitor), and a friendly Add monitor modal that checks RAM automatically, shows a plain fits/refused message with optional details, and does not ask for a password: new monitors have no saved login password by default. The **Login password** panel is the only place to set one (Mac login password used once, not saved, or a new random password), and **Clear saved password** returns the monitor to the default "nothing" state. Keyboard shortcuts `0-9`/arrows; responsive to mobile widths.

## 8. Viewer hotkey, lock and monitor clicks

- **F9 viewer toggle + lock:** `src/hotkey.m` compiles to `/Users/Shared/ghostdesk/bin/ghostdesk-hotkey` and runs as the host user from `~/Library/LaunchAgents/com.ghostdesk.hotkey.plist` (`LimitLoadToSessionType = Aqua`). It registers F9 with Carbon `RegisterEventHotKey` and toggles Screen Sharing with `NSRunningApplication` hide/unhide/activate. While the viewer is visible, a 0.25 s timer finds the on-screen Screen Sharing window with the largest visible area with `CGWindowListCopyWindowInfo` (bounds need no Screen Recording permission) and computes its content area: window bounds minus the title bar/toolbar when windowed, inset 1 px, intersected with the display inset 2 px (3 px total) so hot corners, the menu bar and the Dock stay out of reach. It installs two active `CGEventTap`s (both need **Accessibility** for `ghostdesk-hotkey`): an annotated session tap (`kCGAnnotatedSessionEventTap`) for mouse events and a session tap (`kCGSessionEventTap`) for keys, F9 and private gesture events. It disassociates the mouse from the cursor with `CGAssociateMouseAndMouseCursorPosition(false)`, so hardware mouse motion cannot move the cursor by itself. The tap adds each mouse event's deltas to a synthesized cursor position, clamps it to the content rect, warps the cursor there with `CGWarpMouseCursorPosition` (recording each warp and cancelling the warp-induced delta on the next event, like Wine's cursor clipping), and rewrites the event's location; the local events suppression interval is set to 0 so warps are not delayed. Clicks/drags/scrolls on the title bar, close/minimize/zoom buttons and toolbar (via AX frames) are dropped, hide/close/minimize/quit shortcuts (Cmd+H/Q/W/M, Cmd+Space, Cmd+Option+D/Esc/X, Ctrl+arrows, F3/F4/F11) are blocked, the viewer is kept frontmost, and private DockSwipe/FluidTouchGesture events (types 29/30/31, HID type 23/24) are dropped so Spaces, Mission Control, App Exposé, Show Desktop and Launchpad swipes do not fire. Windowed viewers are also recognized as full-screen when their bounds cover the display. F9 is handled by the tap while locked (and by the Carbon hotkey when unlocked), so it is the only key that hides/shows the viewer; F7/F8 pass through. Hiding the viewer re-associates the mouse and removes the tap, freeing the cursor; the helper also re-associates when Accessibility is revoked and on normal exit or SIGTERM/SIGINT/SIGHUP, and clears any stale disassociation on startup. If no Screen Sharing instance is running, F9 runs `ghostdesk view` for the default monitor, which opens only if that monitor is online (never a mirror of the host screen). The helper also uses Accessibility to press View → Adaptive Quality in each GhostDesk Screen Sharing viewer (window connected to localhost/ghostdesk; personal sessions are left unchanged) once per Screen Sharing process, so Screen Sharing uses the fastest quality by default. It never touches Monitor 0 or monitor state. `ghostdesk-hotkey --check` reports Accessibility trust for `ghostdesk doctor`.
- **Viewer:** `boot` opens a separate Screen Sharing session for the monitor's own user. If Screen Sharing asks *Share Display* vs *Log In*, choose **Log In** as `ghostdesk<ID>`. `view` checks `runner_alive` first and refuses when offline, so it cannot show a mirror of the host console.
- **Monitor permissions helper:** `ghostdesk -m <ID> permissions [accessibility|input|screen|all]` opens the monitor's own System Settings Privacy & Security panes through the runner's `exec` request. `ghostdesk -m <ID> tinyrecorder [App Name]` launches TinyRecorder inside the monitor (`open-app`) and opens Accessibility + Input Monitoring there. TCC grants are per macOS user, so TinyRecorder, `gclick` and capture tools must be granted inside the monitor session, not on the host.
- **Monitor click helper:** `src/gclick.m` compiles to `/Users/Shared/ghostdesk/bin/gclick`. `ghostdesk -m <ID> click [x y]` sends it through the monitor's runner (`exec` request), so it runs inside that monitor's Aqua session and posts CoreGraphics mouse events to the monitor's own screen. With no coordinates it clicks at the monitor's current cursor. macOS may require Post Event/Accessibility permission for `gclick` inside the monitor session. A macro running on the host still clicks the host; run it inside the monitor or use `ghostdesk -m <ID> click`.

## 9. Installer changes

`install.sh` installs the runtime (`bin/ghostdesk`, `scripts/runner.sh`, `scripts/ram_guard.py`, `ui/`), compiles `src/vdisplay.m`, `src/hotkey.m` (with `-framework ApplicationServices`), `src/gclick.m` and the native app wrapper when `clang` exists, installs the host `com.ghostdesk.hotkey` LaunchAgent for F9, creates the SSH tunnel key, secures the primary home (`chmod 700`), retires legacy `com.ghostdesk.session.*` LaunchAgents while migrating best-effort workspace/worker.env into `monitors/m1/`, and creates Monitor 1 through the RAM-gated CLI with no saved login password by default (set one in the web app). `uninstall.sh` stops every `monitors/m*/monitor.env` monitor (and legacy sessions), removes the host hotkey LaunchAgent, monitor LaunchAgents and runtime files, and keeps macOS users unless asked; Monitor 0 is never touched.
