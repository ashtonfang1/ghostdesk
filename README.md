# GhostDesk — Infinite, RAM-Gated Virtual Monitors for macOS

GhostDesk turns one Mac into a multi-monitor command center: **Monitor 0 is your own desktop** (read-only and protected) and **Monitors 1..N are isolated macOS Aqua sessions** that you create on demand, name, and control from the terminal or the GhostDesk web app. There is **no fixed monitor cap** — capacity is bounded strictly by live hardware RAM, enforced by `scripts/ram_guard.py`.

![GhostDesk web app](docs/screenshot.png)

## Why GhostDesk

- **Monitor 0 = your original session.** Always listed first as `[0] Original Session — Host Console — ACTIVE (Original Session — Protected)`. Any mutating command that targets `-m 0` aborts with exit code `1`. GhostDesk never stops, hides, resizes, boots or removes your own desktop.
- **Unbounded monitor IDs.** IDs auto-increment `1, 2, 3, … N`. Every monitor has its own macOS user (`ghostdesk<ID>`), LaunchAgent (`com.ghostdesk.runner.plist`, `LimitLoadToSessionType = Aqua`), loopback tunnel (`5900 + ID`, probing upward if busy), virtual display, workspace, job queue and clipboard.
- **Strict live-RAM gate.** Before creating or booting a monitor, GhostDesk reads real host telemetry and refuses with exit code `1` when the monitor would not fit, or when kernel memory pressure is `WARN`/`CRITICAL`. **There is no `--force` flag.**
- **Named monitors.** `--name "Build box"`, `monitor rename`, or rename right in the web app. `-m` accepts an ID, `m<ID>`, or a name.
- **Dedicated web app.** `ghostdesk ui` (or **GhostDesk Sessions.app**) opens a local, token-protected dashboard with live previews, live/reserved RAM per monitor, RAM bar, Start/Stop/Hide/Rename/Remove, and a RAM-gated "Add monitor" dialog.
- **F9 hide/show + locked viewer.** The installer adds a small host helper: press **F9** to hide the Screen Sharing viewer without moving the mouse, and press **F9** again to bring it back. While the viewer is visible, your cursor is locked inside the viewer's content area: the mouse is disassociated from the cursor and moved only inside the viewer, so moving the mouse cannot take the cursor out of it. Clicks on the title bar/toolbar or underlay/desktop, hide/close/minimize/quit shortcuts, Space/Mission Control swipes and hot corners are blocked. Only **F9** hides or shows the viewer. It hides only the viewer window; monitor macros and processes keep running. When a GhostDesk Screen Sharing viewer opens, the same helper selects **View → Adaptive Quality** automatically (once it has Accessibility) so Screen Sharing uses the fastest quality; personal Screen Sharing sessions are not changed. Grant **Accessibility** to `ghostdesk-hotkey` when macOS asks (System Settings → Privacy & Security → Accessibility). If F9 is a media key on your keyboard, enable *Use F1, F2, etc. keys as standard function keys* or press **Fn+F9**.

## Requirements

- macOS 12+ (Apple Silicon or Intel).
- Xcode Command Line Tools (`xcode-select --install`) for Python 3 (required by the RAM guard and web app) and for the native `vdisplay`, F9 hotkey, monitor click helpers and native app shell.
- Remote Login (SSH) and Screen Sharing enabled in **System Settings → General → Sharing**.
- An admin password for creating each monitor's isolated macOS account (sudo in Terminal, or the standard macOS admin prompt from the web app).
- Accessibility permission for `ghostdesk-hotkey` (the F9 viewer lock helper) when macOS asks.

## Install

```bash
git clone https://gitlab.com/ashtonfang1-group/ghostdesk.git
cd ghostdesk
./install.sh
```

The installer:

1. Installs the shared runtime (`bin/ghostdesk`, `runner.sh`, `bin/ghostdesk-speed`, `bin/ram_guard.py`), the web app (`ui/`) and examples under `/Users/Shared/ghostdesk/`.
2. Compiles `src/vdisplay.m`, `src/hotkey.m` (F9 viewer toggle + cursor lock + automatic Adaptive Quality), `src/gclick.m` (monitor click helper) and `src/wallpaper.m` (static wallpaper helper) when `clang` is available, installs the F9 LaunchAgent, and installs the **GhostDesk Sessions.app** wrapper.
3. Creates the passwordless loopback SSH tunnel key.
4. Locks your primary home folder to `700` so isolated accounts cannot read it.
5. Creates **Monitor 1** through the RAM-gated CLI (`ghostdesk monitor create`). No login password is saved by default; set one in the web app (select Monitor 1 → More info → Login password) before signing in. New monitors start at the fastest display: **1280×720 at 30 Hz** without HiDPI.
6. Monitor sessions apply fast visual defaults on every boot (reduced transparency/motion, no window/Dock/Space animations, solid static wallpaper; see [Troubleshooting](#troubleshooting)). Once `ghostdesk-hotkey` has Accessibility, it selects **View → Adaptive Quality** automatically when a GhostDesk viewer opens (the fastest quality; personal Screen Sharing sessions are unchanged).
7. On updates, stops any old web app server and reloads the F9 viewer lock helper so the updated code is used. Existing monitors keep their saved password until you change or clear it in the web app. Monitors still on the old 1920×1080 default (30 or 60 Hz, no HiDPI) are moved to the fastest default automatically. To apply the fastest settings to a custom-size monitor, run `ghostdesk -m <ID> speed`.

Options: `./install.sh [--resolution <WxH|preset>] [--profile light|standard|heavy] [--hidpi] [--name "<label>"] [--no-create] [--non-interactive]`. `--non-interactive` skips prompts and makes a random monitor password.

Uninstall with `./uninstall.sh` (stops all virtual monitors, removes runtime files and LaunchAgents, keeps local macOS users and never touches Monitor 0).

## Quick start

```bash
ghostdesk monitors                     # Monitor 0 + virtual monitors 1..N + RAM bar
ghostdesk monitor plan --resolution 4k --hidpi --profile heavy
ghostdesk monitor create --resolution 1440p --profile standard --name "Whatever"  # no login password saved by default
ghostdesk -m 1 boot                    # after setting a login password in the web app
ghostdesk monitor password 1           # shows saved password state (--clear removes it)
ghostdesk -m 1 hide                    # invisible after sign-in
ghostdesk -m 1 speed                   # fastest now: 1280x720 @ 30 Hz, no HiDPI, fewer visual effects
ghostdesk perf                         # display load, Screen Sharing quality and top CPU processes
ghostdesk -m 1 exec "uname -a"
ghostdesk -m 1 click 640 360          # click inside the monitor, not on your own screen
ghostdesk -m 1 tinyrecorder            # launch TinyRecorder inside the monitor + open its permission panes
ghostdesk monitor rename 1 "General"
ghostdesk use "General"                # default target for commands without -m
ghostdesk ui                           # web app at http://127.0.0.1:4780/
```

## Monitor 0 — Original Session (Host Console)

`ghostdesk monitors` queries Monitor 0 live on every call:

- **Console owner:** `stat -f "%Su" /dev/console` (fallback `id -un`) and its UID.
- **Displays:** `/Users/Shared/ghostdesk/bin/vdisplay --info`; if it is unavailable, an in-process CoreGraphics query, then a cached `system_profiler SPDisplaysDataType` summary.
- **Live RSS:** sum of `ps -axo uid=,rss=` for the console user's UID.
- **Status:** `ACTIVE (Original Session — Protected)`.

`ghostdesk -m 0 status` shows those details. Every mutating command aimed at Monitor 0 (`boot`, `stop`, `shutdown`, `remove`, `hide`, `resolution`, `view`, `use 0`, `monitor remove 0`, …) exits with code `1` and prints the protection notice.

## Monitors 1..N — lifecycle

```bash
ghostdesk monitors [--json]                                  # alias: ghostdesk list / ghostdesk monitor list
ghostdesk monitor plan [--resolution WxH|preset] [--hidpi] [--profile light|standard|heavy] [--json]
ghostdesk monitor create [--resolution ...] [--hidpi] [--profile ...] [--name "<label>"] [--random-password]
ghostdesk monitor remove <ID> [--delete-user]
ghostdesk monitor rename <ID> "<new name>"
ghostdesk monitor password <ID> [--reset [--random | --rebuild-account]]
ghostdesk monitor repair <ID>
```

- **Resolution presets:** `720p` (1280×720, default), `900p` (1600×900), `1080p` (1920×1080), `1440p` (2560×1440), `4k` (3840×2160), `ultrawide` (3440×1440), or `WxH` from 640×480 to 7680×4320. New monitors default to **1280×720 at 30 Hz** without HiDPI; change the size with `resolution WxH|preset` or `speed --resolution WxH|preset`, and the rate with `--refresh N`.
- **Speed and lag:** free RAM is not the cause of viewer lag. Screen Sharing encodes/decodes pixels with the CPU, so bigger/HiDPI/high-refresh displays and desktop animations are slower. Each monitor session runs `bin/ghostdesk-speed` at boot (reduced transparency/motion, no window open/close/resize animations, calmer Dock and Spaces, Stage Manager off) and `bin/ghostdesk-wallpaper` sets a plain solid wallpaper once the virtual display is active (a custom wallpaper you pick is kept). The fastest display is **1280×720 at 30 Hz, no HiDPI**. `ghostdesk -m <ID> speed` applies the same settings live and updates the display to that fastest default (it keeps a smaller display); pass `--resolution 1600x900` or `--refresh 60` to choose a bigger or faster screen. The runner applies the visual-effect defaults and static wallpaper to existing monitors on their next boot; run `speed` to also reset refresh, HiDPI and resolution. When the F9 helper is running with Accessibility, it selects **View → Adaptive Quality** automatically in each GhostDesk viewer.
- **Profiles:** `light` (idle desktop / CLI-GUI bridge), `standard` (headed browser, automation, dev server — default), `heavy` (3D client, multi-tab Playwright + builds, 4K capture).
- **Naming:** `NAME` and `LABEL` are stored in `monitors/m<ID>/monitor.env`; `-m` / `--monitor` / `GHOSTDESK_MONITOR` accept an ID, `m<ID>`, or a name (case-insensitive). Names are trimmed to 48 characters; control characters and `< > & " ' \` $ / \` are removed and spaces are collapsed. `ghostdesk use <ID|name>` writes `default_monitor`. Legacy `--session/-s` is accepted as an alias for `--monitor`.
- **Login password:** new monitors have **no saved login password by default**. `monitor create` gives the new `ghostdesk<ID>` account an internal random password and does not store or show it. To be able to sign in, set a password in the web app: select the monitor, open **More info → Login password**, enter your Mac login password and press **Change password**, or tick *Generate a new separate password instead* to get a random one. If you want a password at creation time from the CLI, pass `--mac-password` (hidden prompt, not saved; `login_password` holds only the marker `__MAC_LOGIN_PASSWORD__`) or `--random-password` (20-character password saved in `monitors/m<ID>/login_password`, mode `600`). `ghostdesk monitor password <ID>` shows the saved state; `--reset [--random | --rebuild-account]` resets it and `--clear` removes the saved password. GhostDesk verifies that macOS accepts a new password and tries non-destructive fallbacks if `sysadminctl` refuses the reset. If those still fail, the web app offers a **Rebuild monitor account…** button with a confirmation; rebuilding deletes and recreates the monitor's macOS account and home folder (the GhostDesk workspace is kept) and resets that account's app permissions and settings.
- **What `monitor create` does:** runs the RAM gate first (nothing is changed on refusal), picks the next free ID, probes a free tunnel port starting at `5900 + ID`, creates `ghostdesk<ID>` via `sysadminctl -addUser` (with your admin credentials when using the Mac login password, so the new account gets the password and Secure Token correctly; see [SECURITY.md](SECURITY.md)), adds it to `com.apple.access_ssh` and `com.apple.access_screensharing` when those groups exist and checks that the edit worked, writes `/Users/ghostdesk<ID>/Library/LaunchAgents/com.ghostdesk.runner.plist` passing `m<ID>` to `runner.sh` (`LimitLoadToSessionType = Aqua`), and creates the private state folder `/Users/Shared/ghostdesk/monitors/m<ID>/` (host-owned, sticky `1700`, with least-privilege ACLs for the isolated user: read-only on `monitor.env`/`display.env`, read-write only on `workspace/`, `jobs/`, `queue/` and runtime state files) with `jobs/`, `queue/`, `workspace/`, `worker.env`, `display.env`, `display_state`, `runner.log`.
- **Viewers:** each boot launches an independent Screen Sharing client: `open -n -g -a "Screen Sharing" "vnc://ghostdesk<ID>@localhost:<TUNNEL_PORT>"`, so multiple virtual monitors stay alive side by side. The viewer is a separate window for the monitor's own session, not a mirror of your desktop. If Screen Sharing asks whether to share the display or log in, choose **Log In** as `ghostdesk<ID>`. `ghostdesk -m <ID> view` opens the viewer only while the monitor is online; it refuses when the monitor is offline instead of showing your own screen. While the viewer is visible, the F9 helper locks your cursor to it; press **F9** to hide/unlock. The F9 helper also selects **View → Adaptive Quality** automatically when a GhostDesk viewer opens (once `ghostdesk-hotkey` has Accessibility), so Screen Sharing starts at the fastest quality. F7/F8 pass through to the monitor (TinyRecorder).
- **Remove:** stops jobs, boots out the LaunchAgent/session, kills the tunnel, deletes `monitors/m<ID>/`. `--delete-user` also deletes the macOS user. Monitor 0 can never be removed.

## Live RAM gate (`scripts/ram_guard.py`)

Standard-library Python 3, no pip dependencies. Output has a human table and `--json` for every command.

Telemetry:

- Total RAM: `sysctl -n hw.memsize` (1 GiB = 1024³ bytes).
- Page size: `sysctl -n hw.pagesize` (dynamic: 16384 on Apple Silicon, 4096 on Intel).
- Used RAM: `vm_stat` → `((Pages active − Pages purgeable) + Pages wired down + Pages occupied by compressor) × pagesize`; Available = Total − Used.
- Kernel memory pressure: `sysctl -n kern.memorystatus_vm_pressure_level` (`1` NORMAL, `2` WARN, `4` CRITICAL) and `sysctl -n vm.swapusage`.
- Per-monitor live footprint: sum of `ps -axo uid=,rss=` RSS for `ghostdesk<ID>` converted to GiB (shown as *Live*, next to the *Reserved* budget).

RAM needed for one monitor:

| Component | Formula |
| :--- | :--- |
| Base isolated Aqua session (`WindowServer` + `screensharingd` + LaunchAgents) | `1.15 GiB` |
| Framebuffer + Metal compositing surfaces | `width × height × (4 if --hidpi else 1) × 4 bytes × 4 surfaces` |
| RFB encoder overhead | `0.12 GiB` |
| Profile allowance | `light` `+0.65`, `standard` `+1.45`, `heavy` `+2.75` GiB |

Reference totals: 720p light ≈ **1.93 GiB**, 720p standard (default) ≈ **2.73 GiB**, 720p heavy ≈ **4.03 GiB**; 1080p light ≈ **1.95 GiB**, 1080p standard ≈ **2.75 GiB**, 1080p heavy ≈ **4.05 GiB**, 4K HiDPI heavy ≈ **4.51 GiB**.

Safety math:

- `Host Safety Reserve = 2.00 GiB` (kernel + Monitor 0).
- `Pending baseline = Σ max(0, reserved − live)` over already-booted monitors that have not reached their minimum footprint yet.
- `Safe Allocatable = max(0, Available − 2.00 − Pending baseline)`.
- **Hard block (no bypass):** if `Needed > Safe Allocatable` **or** memory pressure `>= 2`, `monitor create` and offline `boot` refuse and exit `1`.

Summary block printed by `monitor plan` / `monitor create` / offline `boot`:

```text
== GhostDesk RAM check ==

Monitor 3: 3840x2160, heavy profile (HiDPI)
  Needs:           4.51 GiB
  Free RAM:        5.50 GiB of 8.00 GiB
  Kept for macOS:  2.00 GiB
  Safe to use:     3.50 GiB
  Memory pressure: NORMAL

REFUSED: Not enough safe RAM.
Monitor 3 needs 4.51 GiB, but only 3.50 GiB is safe to use right now.

What to do:
  - Pick a smaller screen or a lighter profile. Options that fit now:
      720p light (1.93 GiB), 900p light (1.94 GiB), 1080p light (1.95 GiB)
  - Turn off HiDPI to cut memory use.
```

When kernel memory pressure is `WARN` or `CRITICAL`, the check refuses even if free RAM looks sufficient. The message says so in plain words and suggests closing apps or waiting (lowering the resolution does not change memory pressure). Refusals always exit `1` and change nothing.

If macOS refuses to spawn another Aqua session (concurrent GUI login ceiling on high-RAM Macs), `ghostdesk -m <ID> boot` and `boot --hide` wait a bounded time (~24 s) and print a session-limit diagnostic (sign-in reminder + how to stop an idle monitor or restart) with exit code `1` instead of hanging. `ghostdesk doctor` and `status` repeat the hint.

Run the guard directly:

```bash
python3 /Users/Shared/ghostdesk/bin/ram_guard.py status
python3 /Users/Shared/ghostdesk/bin/ram_guard.py plan --resolution 4k --hidpi --profile heavy
python3 /Users/Shared/ghostdesk/bin/ram_guard.py monitor0 --json
```

## Per-monitor commands

Target any virtual monitor with `-m <ID|name>` (default: `default_monitor`, else the lowest existing ID, else `1`):

| Command | Purpose |
| :--- | :--- |
| `status [--json]` | Monitor, display, jobs, viewer, tunnel, sleep guard, live/reserved RAM |
| `boot [--hide]` / `desktop` | RAM-gate (if offline), open tunnel + separate Screen Sharing viewer for the monitor's session, optional hide + session-limit wait |
| `hide` / `view` | Hide all viewer windows / show the online monitor's separate viewer (never mirrors your screen) |
| `peek [--open] [out.png]` / `record [secs] [--open] [out.mov]` | Headless screenshot / video capture inside the monitor |
| `speed [--resolution WxH\|preset] [--refresh 30..120]` | Apply the fastest settings now: 1280x720 @ 30 Hz (or keep a smaller display), non-HiDPI, reduced visual effects, static wallpaper |
| `resolution [WxH\|preset] [--hidpi\|--no-hidpi] [--refresh N]` | View or hot-swap the virtual display size and refresh rate |
| `shutdown` | Stop jobs, tunnel, sleep guard and the monitor's Aqua session (frees RAM) |
| `open-app "<App>" [args…]` | Launch a GUI app inside the monitor |
| `permissions [accessibility\|input\|screen\|all]` | Open the monitor's own Privacy & Security panes (for TinyRecorder, `gclick`, capture) |
| `tinyrecorder [App Name]` | Launch TinyRecorder inside the monitor and open its Accessibility + Input Monitoring panes |
| `exec "<cmd>"` | Synchronous command inside the monitor (up to 10 minutes) |
| `click [x y] [--button left\|right\|middle] [--double] [--count N] [--delay ms]` | Click inside the monitor's own screen (no `x y`: click at the monitor's current cursor) |
| `set-cmd [--job <n>] "<cmd>"`, `start`, `stop [--all]`, `restart`, `jobs`, `logs [--recent\|--clear]` | Background job supervisor |
| `push <path> [subpath]`, `pull <rel> [dest]` | Move files into/out of the monitor workspace |
| `clip-set "<text>"`, `clip-get` | Monitor's isolated clipboard |
| `env {list\|set K=V\|unset K\|import <f>\|clear}` | Environment variables/API keys for monitor jobs |

Global commands: `monitors`, `use`, `boot-all`, `shutdown-all`, `ui`, `doctor`, `perf`, `version`, `help`.

## Web app (dedicated local dashboard)

```bash
ghostdesk ui                 # http://127.0.0.1:4780/ (writes a private link)
open -a "GhostDesk Sessions" # native WKWebView shell when compiled, else browser launcher
```

- Shows **Monitor 0** as a read-only *Your desktop* card, then every virtual monitor with a live preview, name and status.
- The Memory panel shows used/free RAM, safe RAM for new monitors and a plain pressure label: `Memory OK`, `Memory tight` or `Memory very low`.
- Main buttons: **Start monitor / Open screen**, **Hide screen**, **Stop**. *More info* holds the monitor name, account, screen, folder, **Login password**, jobs, **Make default** and **Remove monitor** (with confirmation).
- **Login password** (in *More info*) is the only place to set or change a monitor's account password from the web app. New monitors start with no saved password; enter your Mac login password (used once, not saved) and press **Change password**, or tick *Generate a new separate password instead* for a random one, which is shown once and saved on your Mac. **Clear saved password** removes the saved password and returns the monitor to the default "nothing" state. GhostDesk checks that the account accepts the new password. If macOS refuses the normal reset, it tries `dscl` and the saved old password. If that still fails, the error shows password-redacted details (also printed in the Terminal running `ghostdesk ui`) and a **Rebuild monitor account…** button. Rebuilding asks you to confirm first; it stops the monitor, deletes and recreates its macOS account and home folder, and resets that account's app permissions and settings. Files in the GhostDesk workspace are kept.
- **Add monitor** checks RAM automatically for the chosen screen and workload, shows a plain *Fits in your memory* or *Not enough memory right now* message (with optional details), and enables **Create monitor** only when the RAM gate passes. It does not ask for a password: the new monitor has no saved login password by default. After creation it shows the sign-in name and asks you to set a password in *More info → Login password* before signing in.
- Errors in the web app are shown as short plain sentences. For example, a memory-pressure refusal reads *"Memory pressure is WARN. Close some apps or wait a minute, then try again."*
- Browsing is read-only; only explicit buttons run CLI actions. The server binds `127.0.0.1` and requires the per-run token from `~/.ghostdesk_ui_token_<port>` (mode `600`) for the dashboard, API, previews and actions. Monitor 0 actions are rejected with HTTP 403.
- On macOS, creating or changing a monitor's password requires admin rights. Setting your Mac login password uses it once for `sudo` and `sysadminctl`; the default "no password" path and a separate random password use the standard administrator prompt (`osascript … with administrator privileges`) so `sysadminctl`/`launchctl` work without a terminal.

## State layout

```text
/Users/Shared/ghostdesk/
├── bin/ghostdesk, bin/ram_guard.py, bin/ghostdesk-speed, bin/vdisplay, bin/gclick, bin/ghostdesk-hotkey, bin/ghostdesk-wallpaper (native helpers optional)
├── runner.sh
├── ui/ (session_ui_server.py, index.html, app.js, style.css, assets/)
├── examples/
├── default_monitor
└── monitors/
    └── m<ID>/
        ├── monitor.env      # host-owned metadata: MONITOR_ID, NAME, LABEL, BG_USER=ghostdesk<ID>, TUNNEL_PORT, PROFILE, CREATED_AT
        ├── login_password   # optional, mode 600: random password or __MAC_LOGIN_PASSWORD__; absent when no password is set
        ├── display.env      # VD_WIDTH, VD_HEIGHT, VD_REFRESH, VD_HIDPI
        ├── display_state, vdisplay.pid, runner.pid, worker.env
        ├── queue/, jobs/, workspace/
        └── runner.log
```

`src/vdisplay.m` creates the `CGVirtualDisplay` inside the monitor's Aqua session (`--info` reports any number of active displays; sizes up to 7680×4320; `--serial` gives each monitor a distinct ID; default 1280×720 at 30 Hz without HiDPI). `scripts/runner.sh m<ID>` is started by the per-user LaunchAgent and writes `runner.pid`, exports `GHOSTDESK_MONITOR=<ID>`, and supervises jobs/queue/preview/clipboard inside the isolated session. At start it runs `bin/ghostdesk-speed` (`scripts/speed.sh`) for the monitor user's fast visual defaults and schedules `bin/ghostdesk-wallpaper` (`src/wallpaper.m`, NSWorkspace, no Automation permission) once the virtual display is active; `ghostdesk -m <ID> speed` runs both live.

## Security model

- Each monitor runs as a separate local macOS user; your home folder is locked to `700`. New monitors have no saved login password by default; set one in the web app settings when you want to sign in.
- Each monitor folder is host-owned (`1700`, sticky) with least-privilege ACLs: the monitor user can read `monitor.env`/`display.env` and write only `workspace/`, `jobs/`, `queue/` and runtime state files. `login_password` (mode `600`) stays host-only. GhostDesk does not save your Mac login password.
- GhostDesk reads env files without evaluating them, so monitor-user-writable state cannot execute commands as your primary user.
- Loopback tunnels bind `127.0.0.1`; Screen Sharing stays on localhost.
- The web app requires a per-run random token; tokens are never logged or committed.
- The RAM gate is mandatory and cannot be bypassed.

See [SECURITY.md](SECURITY.md) for details.

## Troubleshooting

- **"Remote Login (SSH) or Screen Sharing is currently OFF"** — enable both in System Settings → General → Sharing and keep Remote Management off.
- **Monitor stays offline after sign-in** — your Mac may have reached its concurrent GUI login session limit. Stop an idle monitor (`ghostdesk -m <ID> shutdown`) or reboot, then `boot` again. Check `ghostdesk doctor`.
- **Create or boot refused** — read the `REFUSED` line and the `What to do` steps. If memory pressure is `WARN`/`CRITICAL`, close apps or wait (GhostDesk starts new monitors only when pressure returns to `NORMAL`). If RAM is short, pick a smaller `--resolution`, use `--profile light`, or stop a running monitor. The check prints `Needs`, `Safe to use` and options that fit right now.
- **Change, clear or forgot a monitor's login password** — open the GhostDesk web app, select the monitor, open **More info → Login password**, and set a new one with your Mac login password or *Generate a new separate password instead*. **Clear saved password** returns it to the default "nothing" state. GhostDesk verifies the new password and shows password-free details if macOS still refuses it. If the monitor account itself is damaged, press **Rebuild monitor account…** and confirm. `ghostdesk monitor password <ID>` shows the saved state; `--reset`, `--reset --random`, `--reset --rebuild-account` and `--clear` remain available in the CLI.
- **Your Mac password is refused in Screen Sharing** — set the password again in the web app, stop the monitor, start it again, and sign in as `ghostdesk<ID>` (not your own account name) with your Mac login password. If it still fails, run `ghostdesk monitor repair <ID>` in Terminal to re-add the Screen Sharing access group.
- **The viewer shows your own screen or looks mirrored** — the monitor is offline or Screen Sharing was told to share the host display. Run `ghostdesk -m <ID> boot` and sign in as `ghostdesk<ID>`; if Screen Sharing asks *Share Display* or *Log In*, choose **Log In** so you get a separate window. `ghostdesk -m <ID> view` refuses to open while the monitor is offline, so it cannot fall back to a mirror.
- **Viewer is slow or laggy even with free RAM** — free RAM is not the limit. Screen Sharing encoding/decoding and the monitor's display size, refresh rate and desktop animations use CPU/GPU. Run `ghostdesk -m <ID> speed`, then hide/show the viewer. When `ghostdesk-hotkey` is running with Accessibility, GhostDesk selects **View → Adaptive Quality** automatically when the viewer opens; otherwise choose it in the Screen Sharing menu bar. If you switched to Full Quality, choose **View → Adaptive Quality** again.
 Run `ghostdesk perf` to see display load, top CPU processes and whether the speed defaults are active: high `WindowServer` means rendering, high `screensharingd` or `Screen Sharing` means encoding/decoding, high app means that app is busy.
 New monitors and `speed` default to the fastest display: 1280×720 at 30 Hz without HiDPI. If it still lags, try fewer pixels: `ghostdesk -m <ID> speed --resolution 1024x640`. During `./install.sh`, monitors still using the old 1920×1080 default (30 or 60 Hz, no HiDPI) move to 1280×720; custom sizes are kept. Existing monitors pick up the session defaults, static wallpaper and automatic Adaptive Quality on their next boot or viewer open.
- **F9 does nothing** — run `ghostdesk doctor` and re-run `./install.sh` to compile and install the F9 helper. If F9 controls media playback, enable *Use F1, F2, etc. keys as standard function keys* in System Settings → Keyboard, or press **Fn+F9**. Check `/tmp/ghostdesk-hotkey.log` for helper messages.
- **Cursor is locked to the viewer / cannot click the underlay** — this is the viewer lock. The cursor cannot move out of the viewer while it is visible. Press **F9** to hide the viewer and free the cursor; press **F9** again to show it and lock it. If the lock does not engage, grant **Accessibility** to `ghostdesk-hotkey` in System Settings → Privacy & Security → Accessibility (run `ghostdesk doctor` to check).
- **TinyRecorder mouse buttons do not register** — TinyRecorder must run inside the monitor, not on your host desktop, and needs **Accessibility** + **Input Monitoring** inside that monitor's own user session. Run `ghostdesk -m <ID> tinyrecorder` (or `ghostdesk -m <ID> permissions`), add TinyRecorder to both lists in the monitor's System Settings, then quit and reopen TinyRecorder inside the monitor. Its keyboard hotkeys (F7/F8) can work without those grants while mouse recording cannot.
- **F8 hides something / F9 should hide the viewer** — F9 is the only key that hides the GhostDesk viewer. F7/F8 pass through to TinyRecorder (defaults: F6 record/stop, F7 stop everything, F8 play; remap in TinyRecorder → Preferences → Hotkeys). TinyRecorder hides its own window during playback by default; turn off *Hide during playback* in its settings if you do not want that.
- **Macro clicks land on your own screen** — a macro running in your own login session clicks your own screen. Run the macro inside the monitor (`ghostdesk -m <ID> exec "..."`) or use `ghostdesk -m <ID> click X Y` (with no coordinates it clicks at the monitor's current cursor). The first time, grant Post Event/Accessibility permission to `/Users/Shared/ghostdesk/bin/gclick` inside the monitor session (System Settings → Privacy & Security → Accessibility; open it with `ghostdesk -m <ID> permissions accessibility`).
- **Preview unavailable** — grant Screen Recording to `/bin/zsh` inside that monitor's user session, or check `ghostdesk -m <ID> logs`.

## Development & checks

```bash
for f in bin/ghostdesk install.sh uninstall.sh publish_github.sh scripts/runner.sh scripts/speed.sh; do zsh -n "$f" || exit 1; done
python3 -m py_compile scripts/ram_guard.py ui/session_ui_server.py examples/*.py examples/hackathon_autopilot/autopilot.py
node --check ui/app.js
clang -O2 -fobjc-arc -framework Foundation -framework CoreGraphics src/vdisplay.m -o /tmp/vdisplay   # macOS + CLT
clang -O2 -fobjc-arc -framework Cocoa -framework Carbon -framework ApplicationServices src/hotkey.m -o /tmp/ghostdesk-hotkey
clang -O2 -framework CoreGraphics -framework ApplicationServices src/gclick.m -o /tmp/gclick
clang -O2 -fobjc-arc -framework Cocoa src/wallpaper.m -o /tmp/ghostdesk-wallpaper
```

On Linux (CI/dev VM) the shell scripts, RAM guard, web server and CLI logic can be tested with fake `sysctl`/`vm_stat`/`ps`/`stat`/`vdisplay`/`sysadminctl` binaries in `PATH` and `GHOSTDESK_GLOBAL_DIR` / `GHOSTDESK_USERS_ROOT` overrides; macOS-only parts (LaunchAgent Aqua sessions, Screen Sharing, `CGVirtualDisplay`, F9 hotkey, monitor click helper, wallpaper helper, native app) need a real Mac.

## Docs

- [docs/CLI_INSTRUCTIONS.md](docs/CLI_INSTRUCTIONS.md) — full command reference and examples.
- [docs/CONTEXT.md](docs/CONTEXT.md) — architecture: Monitor 0, virtual monitors 1..N, RAM telemetry and the gate.
- [docs/SESSIONS.md](docs/SESSIONS.md) — naming, isolation and per-monitor mechanics.
- [AGENTS.md](AGENTS.md) — instructions for AI coding agents driving GhostDesk.
- [SECURITY.md](SECURITY.md), [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT — see [LICENSE](LICENSE).
