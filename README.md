# GhostDesk

**Give every agent, macro or test run its own macOS desktop on the Mac you already own.**

[![CI](https://github.com/ashtonfang1/ghostdesk/actions/workflows/ci.yml/badge.svg)](https://github.com/ashtonfang1/ghostdesk/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-4B5FE0.svg)](LICENSE)
[![macOS 12+](https://img.shields.io/badge/macOS-12%2B-111827.svg)](#requirements)
[![Latest release](https://img.shields.io/github/v/release/ashtonfang1/ghostdesk)](https://github.com/ashtonfang1/ghostdesk/releases/latest)

GhostDesk turns one Mac into a multi-desktop command center. **Monitor 0 is your own desktop** (read-only and protected). **Monitors 1..N are separate macOS Aqua sessions**, each with its own local user, virtual display, cursor, keyboard focus, clipboard, workspace, job queue and Screen Sharing tunnel. Create as many as your live RAM safely allows.

[Download the latest source release](https://github.com/ashtonfang1/ghostdesk/releases/latest) · [Read the automation display guide](docs/MAC_AUTOMATION.md) · [Website](https://ashtonfang1.github.io/ghostdesk/)

**Existing CLI macro or TinyRecorder macro?** After `bash install.sh`, one guided command creates the monitor, sets a clean 1920x1080 (or 1366x768) display at 60 Hz, 1x, at the origin, walks through permissions, proves clicks land, and runs your macro unchanged:

```bash
ghostdesk automation start --resolution 1920x1080 --macro /path/to/your-macro
ghostdesk automation start --resolution 1920x1080 --macro /path/to/MyMacro.tinyrec   # TinyRecorder macro
```

![GhostDesk web app](docs/screenshot.png)

## Download and install

GhostDesk is source-distributed and MIT licensed. There is no signed app installer yet.

**Option A: download the source archive.** Open [Releases](https://github.com/ashtonfang1/ghostdesk/releases/latest), download the **Source code (zip)** archive, unzip it, then:

```bash
cd ghostdesk-4.4.0
bash install.sh
```

**Option B: clone and install.**

```bash
git clone https://github.com/ashtonfang1/ghostdesk.git
cd ghostdesk
./install.sh
```

The installer needs an admin password for `sudo`. It installs under `/Users/Shared/ghostdesk`, builds the native helpers with Xcode Command Line Tools, creates Monitor 1 if it fits in RAM, and adds `ghostdesk` to `~/.local/bin`.

Uninstall with `./uninstall.sh` (or `bash uninstall.sh` from a downloaded archive). It stops every virtual monitor, removes runtime files and LaunchAgents, keeps local macOS users, and never touches Monitor 0.

## Why GhostDesk

- **Monitor 0 is untouchable.** Your own desktop is always listed first as `[0] Original Session — Host Console — ACTIVE (Original Session — Protected)`. Any mutating command aimed at `-m 0` exits `1`. GhostDesk never stops, hides, resizes, boots or removes your desktop.
- **Real session isolation, not window tricks.** Every monitor has its own macOS user (`ghostdesk<ID>`), LaunchAgent (`LimitLoadToSessionType = Aqua`), virtual display, loopback Screen Sharing tunnel (`5900 + ID`), workspace and clipboard. Your cursor, focus, windows and secrets stay in your session.
- **No fixed monitor cap.** IDs auto-increment `1, 2, 3, ... N`. Capacity is decided by live RAM through `scripts/ram_guard.py`.
- **Strict live-RAM gate.** Before creating or booting a monitor, GhostDesk reads real memory telemetry and refuses with exit `1` when it does not fit or when memory pressure is `WARN`/`CRITICAL`. There is no `--force` flag.
- **Fast by default.** New monitors start at 1280x720 @ 30 Hz without HiDPI, with reduced motion, no window/Dock/Space animations and a static wallpaper. Screen Sharing encodes on the CPU, so smaller 1x displays are faster. `ghostdesk -m <ID> speed` reapplies this at any time.
- **F9 viewer control.** Press F9 to hide or show the Screen Sharing viewer without stopping the monitor. While visible, the F9 helper locks the cursor inside the viewer. It also selects Adaptive Quality in GhostDesk viewers once it has Accessibility.
- **Automation environment tools.** `ghostdesk automation start` is a guided, resumable setup for an existing macro. It creates or reuses a monitor, signs in, sets 1x, 60 Hz, 1920x1080 or 1366x768 with the main display at `(0, 0)`, walks through permissions, runs an app-agnostic click self-test, hides the viewer, and optionally copies in and runs your macro unchanged. TinyRecorder macro files (`.tinyrec`, `.trm`, `.txt`, `.rec`) install TinyRecorder inside the monitor when needed and run unchanged through its command-line player. A real third-party autoclicker app from your Mac's `/Applications` or `~/Applications` folder (for example `AutoClicker.app`) is copied into and launched inside the monitor with `ghostdesk -m 1 autoclicker`. `automation check`, `automation setup`, `automation test` and `automation run` remain available as separate steps.
- **Local dashboard.** `ghostdesk ui` opens a token-protected web dashboard with live previews, RAM bars, Start/Stop/Hide/Rename/Remove and a RAM-gated Add monitor flow. `GhostDesk Sessions.app` is a native window shell when compiled.

## Requirements

- macOS 12 or later, Apple Silicon or Intel.
- Xcode Command Line Tools: `xcode-select --install` (provides the compiler for native helpers and usually Python 3).
- Remote Login (SSH) and Screen Sharing enabled in **System Settings → General → Sharing**. Keep Remote Management off.
- An administrator account for creating each monitor's local macOS user.
- Accessibility permission for `ghostdesk-hotkey` when macOS asks (F9 helper), plus whichever permissions your macro needs inside its monitor.
- For TinyRecorder macros: macOS 14 or later in the monitor for the automatic TinyRecorder 1.9.0 download, or a compatible local `TinyRecorder.app`.
- For the autoclicker app: a compatible autoclicker `.app` bundle in your Mac's `/Applications` or `~/Applications` folder (for example `AutoClicker.app`), or a path passed with `--autoclicker-app PATH`. Apps in `/Applications` are shared and run in place inside each monitor; apps in your `~/Applications` are copied into the monitor's `~/Applications`.

## Quick start

```bash
ghostdesk monitors                                             # Monitor 0 + virtual monitors + RAM bar
ghostdesk monitor plan --resolution 1080p --profile standard    # pre-flight RAM check, changes nothing
ghostdesk monitor create --resolution 1080p --name "Macro box"  # RAM-gated create
ghostdesk ui                                                    # local app at http://127.0.0.1:4780/
```

If you only need a monitor for an existing CLI macro, skip the manual steps below and use the one-command setup in the next section instead.

For manual monitor control, set a login password for the new monitor in the web app (**More info → Login password**), then:

```bash
ghostdesk -m 1 boot --hide                  # start it; sign in as ghostdesk1 once
ghostdesk -m 1 hide                         # hide the viewer after sign-in (F9 also works)
ghostdesk -m 1 exec "uname -a"              # run a command inside the monitor
ghostdesk -m 1 click 640 360                # click inside the monitor, not on your screen
ghostdesk -m 1 push ./macro /workspace/     # copy your macro and files into the monitor
ghostdesk monitor rename 1 "Macro box"
ghostdesk use "Macro box"
```

## Running an existing macro on a 1920x1080, 60 Hz, 1x display

Your macro does not need code changes. Run it inside a GhostDesk monitor, where its virtual display is the only display in that Aqua session. One guided command does the whole setup:

```bash
# Full guided setup, then copy the macro in and run it unchanged
ghostdesk automation start --resolution 1920x1080 --macro /path/to/your-macro
ghostdesk automation start --resolution 1366x768  --macro /path/to/your-macro   # lower rendering load

# Long-running macro: start it as a background job
ghostdesk automation start --resolution 1920x1080 --macro /path/to/your-macro --background
ghostdesk logs --job macro

# TinyRecorder macro: installs TinyRecorder in the monitor when needed and runs the macro unchanged
ghostdesk automation start --resolution 1920x1080 --macro /path/to/MyMacro.tinyrec

# Prepare a monitor for TinyRecorder first, then run macros later
ghostdesk automation start --resolution 1920x1080 --tinyrecorder
ghostdesk -m 1 automation run /path/to/MyMacro.tinyrec

# Copy your local autoclicker app (for example AutoClicker.app) into the monitor, or prepare it during setup
ghostdesk -m 1 autoclicker
ghostdesk automation start --resolution 1920x1080 --autoclicker
```

`automation start` is safe to re-run and resumes where it stopped. It reuses an existing monitor or creates Monitor 1 (`Macro box`), sets a random login password if the monitor has none, opens the viewer and shows the sign-in details, waits for sign-in (up to 5 minutes; `--wait N` changes this), sets 1x, 60 Hz, 1920x1080 or 1366x768 with the main display at `(0, 0)`, opens the monitor's Privacy & Security panes and re-checks until permissions are granted, runs the click self-test, hides the viewer, and finally runs your macro. `--no-input` never waits for Enter; `--json` sends progress to stderr and the report to stdout. Your host display arrangement is never changed.

**AutoClicker app.** `ghostdesk -m 1 autoclicker` finds a real third-party autoclicker app in this Mac's local Applications folders (`/Applications` or `~/Applications`) and launches it inside Monitor 1, opens the monitor viewer, and opens the monitor's Accessibility pane. An app in `/Applications` is shared and runs in place; an app in your `~/Applications` is copied into Monitor 1's `~/Applications`. It reuses the app already in the monitor, prefers `AutoClicker.app` on this Mac, and otherwise picks the first local bundle whose name looks like an autoclicker (for example `Auto Clicker for Mac.app` or `Fast AutoClicker.app`). GhostDesk does not download an autoclicker. If no local app is found, the command stops and shows the exact commands to try. Pass the app name (`ghostdesk -m 1 autoclicker "Auto Clicker for Mac"`) when the name is unclear, or pass `--autoclicker-app PATH` to copy a specific bundle (an explicit bundle always replaces a same-named app in the monitor). An app installed only inside the monitor is launched by name without installing. Accessibility is not checked automatically (the result is in `autoclicker.check` for `automation start --autoclicker`): add the app path shown by the command (for example `/Users/ghostdesk1/Applications/AutoClicker.app`) under Accessibility in the monitor's System Settings, turn its switch on, then quit and reopen the app there. Use the app's own window to set the click interval and options, place the monitor cursor in the viewer, and start or stop with its buttons or shortcuts (the Auto Clicker app uses Option+Command+S to start and Option+Command+X to stop). The app runs in the monitor's own Aqua session, so it never moves or clicks your host cursor. `automation start --autoclicker` copies it and includes its permission guide during setup.

**TinyRecorder macros.** If `--macro` is a TinyRecorder file (`.tinyrec`, `.trm`, a `.txt` file with a `TINYRECORDER` header, or `.rec`) or you pass `--tinyrecorder`, GhostDesk installs TinyRecorder 1.9.0 inside the monitor when it is missing. It reuses `/Applications/TinyRecorder.app` if the monitor sees it, copies a local `TinyRecorder.app` from `--tinyrecorder-app PATH` or your `~/Applications` when one exists, and otherwise downloads the official release into the monitor after a SHA-256 check. Automatic download requires macOS 14 or later in the monitor. The flow always shows TinyRecorder's own permission guide with the monitor's app path (Accessibility and Input Monitoring), even when helper permissions already pass, and runs an empty-macro `TinyRecorder --play` check to verify Input Monitoring. Accessibility is not checked automatically; confirm that switch in the monitor. `.tinyrec` files run directly with `TinyRecorder --play`; `.trm`, `.txt` and `.rec` files are converted to `.tinyrec` inside the monitor first. No macro edits are needed.

Run a macro later without repeating setup:

```bash
ghostdesk -m 1 automation run /path/to/your-macro                # single file or folder, copied into the monitor
ghostdesk -m 1 automation run /path/to/your-macro -- --flag value  # arguments after -- go to the macro
ghostdesk -m 1 automation run --background /path/to/your-macro   # background job 'macro'
```

For a folder, `automation run` uses the file named like the folder, or the only executable at its top level. When no `-m` is given, `automation setup`, `automation test` and `automation run` use the default monitor.

Manual steps, if you prefer them or need to debug:

```bash
ghostdesk automation check                               # read-only audit of the current login session
ghostdesk -m 1 automation setup --resolution 1920x1080   # 1x, 60 Hz, main at (0, 0)
ghostdesk -m 1 automation check                          # topology + permissions inside the monitor
ghostdesk -m 1 automation test                           # app-agnostic click + alignment test
ghostdesk -m 1 automation run /path/to/your-macro        # copy in and run unchanged
```

`ghostdesk automation check` on its own audits the current login session. That is the first step when a host virtual display (DeskPad, BetterDisplay) has a non-zero origin, HiDPI scaling, 30 Hz or focus problems. See [docs/MAC_AUTOMATION.md](docs/MAC_AUTOMATION.md) for the full walkthrough, the permission table and the realistic isolation options (GhostDesk session vs UTM/Tart VM vs a separate Mac).

## Monitor 0 — Original Session (Host Console)

`ghostdesk monitors` queries Monitor 0 live:

- **Console owner:** `stat -f "%Su" /dev/console` (fallback `id -un`) and its UID.
- **Displays:** `/Users/Shared/ghostdesk/bin/vdisplay --info` (CoreGraphics: logical size, pixels, origin, main flag, refresh rate, scale), with in-process CoreGraphics and cached `system_profiler` fallbacks.
- **Live RSS:** sum of `ps -axo uid=,rss=` for the console user's UID.
- **Status:** `ACTIVE (Original Session — Protected)`.

`ghostdesk -m 0 status` shows those details. `ghostdesk -m 0 automation check` audits the host display and permissions read-only. Every mutating command aimed at Monitor 0 exits `1`.

## Monitors 1..N — lifecycle

```bash
ghostdesk monitors [--json]
ghostdesk monitor plan [--resolution WxH|preset] [--hidpi] [--profile light|standard|heavy] [--json]
ghostdesk monitor create [--resolution ...] [--hidpi] [--profile ...] [--name "<label>"] [--random-password]
ghostdesk monitor remove <ID> [--delete-user]
ghostdesk monitor rename <ID> "<new name>"
ghostdesk monitor password <ID> [--reset [--random | --rebuild-account]]
ghostdesk monitor repair <ID>
```

- **Resolution presets:** `720p` (1280x720, default), `900p` (1600x900), `1080p` (1920x1080), `1440p` (2560x1440), `4k` (3840x2160), `ultrawide` (3440x1440), or `WxH` from 640x480 to 7680x4320. New monitors default to **1280x720 at 30 Hz** without HiDPI. Change it with `resolution` or `automation setup`.
- **Speed and lag:** free RAM is not the cause of viewer lag. Screen Sharing encodes/decodes pixels with the CPU, and the monitor's WindowServer renders them. Each session runs `bin/ghostdesk-speed` (reduced transparency/motion, no window/Dock/Space animations, Stage Manager off) and `bin/ghostdesk-wallpaper` (static wallpaper). `ghostdesk perf` shows display load and top CPU processes.
- **Profiles:** `light` (idle desktop), `standard` (default; headed browser/automation), `heavy` (3D, many tabs, 4K capture).
- **Naming:** stored in `monitors/m<ID>/monitor.env`. `-m` / `--monitor` / `GHOSTDESK_MONITOR` accept an ID, `m<ID>` or a name. `ghostdesk use <ID|name>` sets the default target.
- **Login password:** new monitors have **no saved login password**. The installer creates the account with an internal random password it does not store. Set a password in the web app (**More info → Login password**), or create with `--random-password` / `--mac-password`. GhostDesk never stores your Mac login password; `--mac-password` uses it once. See [SECURITY.md](SECURITY.md).
- **What `monitor create` does:** runs the RAM gate, picks the next free ID and tunnel port, creates `ghostdesk<ID>`, grants SSH and Screen Sharing access, writes the per-user Aqua LaunchAgent, and creates the private state folder with least-privilege ACLs.
- **Viewers:** each boot launches its own Screen Sharing client to `vnc://ghostdesk<ID>@localhost:<TUNNEL_PORT>`. Choose **Log In** as `ghostdesk<ID>` if asked; never *Share Display*. `ghostdesk -m <ID> view` refuses when the monitor is offline, so it cannot mirror your own screen. F7/F8 pass through to monitor apps such as TinyRecorder; F9 is GhostDesk's hide/show key.
- **Remove:** stops jobs, boots out the session, kills the tunnel and deletes the monitor folder. `--delete-user` also deletes the macOS account. Monitor 0 can never be removed.

## Per-monitor commands

Target a monitor with `-m <ID|name>` (default: `default_monitor`, else lowest existing ID, else `1`):

| Command | Purpose |
| :--- | :--- |
| `status [--json]` | Monitor identity, display, jobs, viewer, tunnel, sleep guard, live/reserved RAM |
| `boot [--hide]` / `desktop` | RAM-gate, open tunnel + separate Screen Sharing viewer, wait for the Aqua session |
| `hide` / `view` | Hide all viewer windows / show the online monitor's viewer |
| `peek [--open] [out.png]` / `record [secs] [--open] [out.mov]` | Headless screenshot / video capture inside the monitor |
| `speed [--resolution WxH\|preset] [--refresh 30..120]` | Fast settings now: 1280x720 @ 30 Hz (or keep a smaller display), non-HiDPI, static wallpaper |
| `resolution [WxH\|preset] [--hidpi\|--no-hidpi] [--refresh N]` | View or hot-swap the virtual display |
| `automation start [--resolution 1920x1080\|1366x768] [--macro PATH] [--background] [--tinyrecorder] [--autoclicker] [--autoclicker-app PATH]` | Guided setup: create or reuse a monitor, sign in, set 1x 60 Hz at `(0, 0)`, permissions, click test, hide viewer, run macro. TinyRecorder macro files install TinyRecorder in the monitor when needed and guide its permissions; `--autoclicker` copies an autoclicker app from this Mac's Applications folders into the monitor and guides its Accessibility grant |
| `automation run <path\|command> [args...] [--background]` | Copy a macro into the monitor and run it unchanged in its own session |
| `automation check [--json]` | Audit displays, 1x scaling, refresh, main origin `(0, 0)` and permissions |
| `automation setup [--resolution 1920x1080\|1366x768]` | Set the default (or `-m`) monitor to 1x, 60 Hz, main at `(0, 0)`, then verify inside the monitor |
| `automation test [--target X,Y] [--json]` | Full-screen click probe in the default (or `-m`) monitor with real `gclick`; verifies pixel alignment |
| `shutdown` | Stop jobs, tunnel, sleep guard and the monitor's Aqua session |
| `open-app "<App>" [args...]` | Launch a GUI app inside the monitor |
| `permissions [accessibility\|input\|screen\|all]` | Open the monitor's own Privacy & Security panes |
| `tinyrecorder [App Name]` | Install TinyRecorder 1.9.0 inside the monitor when needed, launch its GUI there, report launch errors, and open its Accessibility and Input Monitoring panes |
| `autoclicker [App Name\|PATH] [--autoclicker-app PATH]` | Find a real autoclicker app in this Mac's Applications folders (`/Applications` or `~/Applications`) and launch it inside the monitor, report launch errors, and open its Accessibility pane. `/Applications` apps run in place; `~/Applications` apps are copied into the monitor's `~/Applications`. With an app name, match that local app; with a local `.app` path or `--autoclicker-app PATH`, copy that bundle. An app installed only in the monitor launches by name. GhostDesk never downloads an autoclicker |
| `exec "<cmd>"` | Synchronous command inside the monitor (up to 10 minutes) |
| `click [x y] [--button left\|right\|middle] [--double] [--count N] [--delay ms]` | Click inside the monitor's own screen |
| `set-cmd`, `start`, `stop [--all]`, `restart`, `jobs`, `logs [--recent\|--clear]` | Background job supervisor |
| `push <path> [subpath]`, `pull <rel> [dest]` | Move files into/out of the monitor workspace |
| `clip-set "<text>"`, `clip-get` | Monitor's isolated clipboard |
| `env {list\|set K=V\|unset K\|import <f>\|clear}` | Environment variables for monitor jobs |

Global commands: `monitors`, `use`, `boot-all`, `shutdown-all`, `ui`, `doctor`, `perf`, `automation`, `version`, `help`.

## Live RAM gate (`scripts/ram_guard.py`)

Standard-library Python 3, no dependencies. Every command prints a clear summary and supports `--json`.

- **Total RAM:** `sysctl -n hw.memsize`.
- **Page size:** `sysctl -n hw.pagesize` (16384 on Apple Silicon, 4096 on Intel).
- **Used RAM:** `vm_stat`: `(active − purgeable + wired + compressor) × pagesize`.
- **Pressure:** `kern.memorystatus_vm_pressure_level`: `1` NORMAL, `2` WARN, `4` CRITICAL.
- **Per-monitor live RAM:** sum of `ps -axo uid=,rss=` for `ghostdesk<ID>`.

RAM needed for one monitor:

| Component | Formula |
| :--- | :--- |
| Base isolated Aqua session | `1.15 GiB` |
| Framebuffer + compositing surfaces | `w × h × (4 if --hidpi else 1) × 4 bytes × 4 surfaces` |
| RFB encoder overhead | `0.12 GiB` |
| Profile allowance | `light +0.65`, `standard +1.45`, `heavy +2.75` GiB |

Examples: 720p light ≈ 1.93 GiB, 720p standard ≈ 2.73 GiB, 1080p standard ≈ 2.75 GiB, 4K HiDPI heavy ≈ 4.51 GiB.

Safety rules:

- Keep `2.00 GiB` free for macOS and Monitor 0.
- Subtract pending reservations for online monitors that have not reached their budget yet.
- Refuse create/boot when `Needed > Safe Allocatable` or memory pressure is `WARN`/`CRITICAL`. There is no `--force`.

```bash
python3 /Users/Shared/ghostdesk/bin/ram_guard.py status
python3 /Users/Shared/ghostdesk/bin/ram_guard.py plan --resolution 1080p --profile standard
```

If macOS refuses another Aqua session (its concurrent GUI login ceiling), `boot` prints a session-limit diagnostic and exits `1` after a bounded wait instead of hanging.

## Web app

```bash
ghostdesk ui                    # http://127.0.0.1:4780/ with a private per-run token
open -a "GhostDesk Sessions"    # native WKWebView shell when compiled, else browser launcher
```

- Monitor 0 is a read-only card; each virtual monitor has a live preview, status, name and RAM use.
- Buttons: **Start monitor / Open screen**, **Hide screen**, **Stop**. **More info** has rename, login password, jobs, **Make default** and **Remove monitor**.
- **Add monitor** runs the RAM gate for the chosen screen and profile, explains *Fits in your memory* or *Not enough memory right now*, and enables creation only when it fits.
- The server binds `127.0.0.1` and requires a token from `~/.ghostdesk_ui_token_<port>` (mode `600`). Monitor 0 actions return HTTP 403.

## State layout

```text
/Users/Shared/ghostdesk/
├── bin/ghostdesk, ghostdesk-automation, ram_guard.py, ghostdesk-speed, ghostdesk-permissions, vdisplay, gclick, ghostdesk-clickprobe, ghostdesk-hotkey, ghostdesk-wallpaper
├── runner.sh
├── ui/
├── examples/
├── default_monitor
└── monitors/m<ID>/
    ├── monitor.env      # MONITOR_ID, NAME, LABEL, BG_USER, TUNNEL_PORT, PROFILE, CREATED_AT
    ├── login_password   # optional, mode 600
    ├── display.env      # VD_WIDTH, VD_HEIGHT, VD_REFRESH, VD_HIDPI
    ├── display_state, vdisplay.pid, runner.pid, worker.env
    ├── queue/, jobs/, workspace/
    └── runner.log
```

`src/vdisplay.m` creates the `CGVirtualDisplay` inside the monitor's Aqua session. `--info` reports every active display with logical size, pixels, origin, main flag, refresh rate and scale. `src/permissions.m` checks Accessibility, Post Event, Input Monitoring and Screen Recording for the calling binary. `src/clickprobe.m` is the full-screen click self-test. `src/gclick.m` posts clicks inside the monitor. `ghostdesk-hotkey` provides F9, the viewer lock and automatic Adaptive Quality.

## Security model

- Each monitor runs as a separate local macOS user. Your home folder is locked to `700`. Monitor state folders are host-owned sticky `1700` with least-privilege ACLs; `login_password` is host-only mode `600`.
- GhostDesk reads env files without evaluating them, so monitor-user-writable state cannot execute commands as your primary user.
- Screen Sharing stays on `127.0.0.1`. The web app requires a per-run token. Monitor 0 is read-only.
- The RAM gate is mandatory.
- A GhostDesk monitor is separate-user session isolation, not a VM or a kernel sandbox. Do not run untrusted code as if it were one.

See [SECURITY.md](SECURITY.md) for details.

## Troubleshooting

- **"Remote Login (SSH) or Screen Sharing is currently OFF"** — enable both in System Settings → General → Sharing; keep Remote Management off.
- **Monitor stays offline after sign-in** — you may have hit the macOS simultaneous GUI session limit. Stop an idle monitor (`ghostdesk -m <ID> shutdown`) or reboot, then boot again.
- **Create or boot refused** — read the `REFUSED` block and the `What to do` steps. Use a smaller `--resolution`, `--profile light`, or stop a monitor. Memory pressure `WARN`/`CRITICAL` blocks even with free RAM.
- **Forgot or refused monitor password** — set it again in the web app (**More info → Login password**) or run `ghostdesk monitor password <ID> --reset --random`. `ghostdesk monitor repair <ID>` re-adds Screen Sharing access.
- **Viewer shows your own screen** — the monitor is offline or Screen Sharing was told to share the host. Boot, then choose **Log In** as `ghostdesk<ID>`.
- **Viewer is slow** — run `ghostdesk -m <ID> speed`, choose **View → Adaptive Quality**, and run `ghostdesk perf`. Check whether `WindowServer`, `screensharingd` or the app is busy. Try `ghostdesk -m <ID> speed --resolution 1024x640`.
- **Macro clicks land on my desktop / cursor is off / clicks do not register** — run `ghostdesk automation start --resolution 1920x1080 --macro /path/to/your-macro`. It moves the macro into its own monitor session, sets the 1x 60 Hz display, guides the permission grants and runs the click self-test. For manual debugging use `ghostdesk automation check`, `automation setup`, `automation test` and `automation run`. See [docs/MAC_AUTOMATION.md](docs/MAC_AUTOMATION.md).
- **F9 does nothing** — run `ghostdesk doctor`; re-run `./install.sh`. Enable *Use F1, F2, etc. keys as standard function keys* or use Fn+F9. Check `/tmp/ghostdesk-hotkey.log`.
- **Cursor is locked to the viewer** — that is the viewer lock. Press F9 to hide/unlock. Grant Accessibility to `ghostdesk-hotkey` if the lock does not engage.
- **Preview unavailable** — grant Screen Recording to `/bin/zsh` (or the capture helper) inside the monitor's session, or check `ghostdesk -m <ID> logs`.
- **TinyRecorder macro does not click or type:** run `ghostdesk -m <ID> permissions` and add TinyRecorder (for example `/Users/ghostdesk1/Applications/TinyRecorder.app`) to both Accessibility and Input Monitoring inside the monitor. If `--play` says `cannot monitor user input`, add `/bin/zsh` to Input Monitoring there too. Then rerun `ghostdesk -m 1 automation run /path/to/macro.tinyrec`.
- **AutoClicker does not click:** run `ghostdesk -m <ID> permissions accessibility` inside the monitor and turn on the switch for the app path shown by `ghostdesk -m <ID> autoclicker` (for example `/Users/ghostdesk1/Applications/AutoClicker.app`, or `/Applications/AutoClicker.app`), then quit and reopen the app in the monitor. If the switch does not stick, remove and re-add the app, then run `ghostdesk -m <ID> autoclicker` again.
- **TinyRecorder GUI does not open in the monitor:** TinyRecorder allows only one running GUI session at a time. Quit TinyRecorder on your host first, then run `ghostdesk -m <ID> tinyrecorder`. Command-line macro playback with `automation run` does not launch the GUI and is not affected.

## Development and checks

```bash
bash scripts/check.sh
```

`check.sh` runs zsh syntax checks, Python compile, JS syntax, the unit tests, the marketing site build, and native helper compilation on macOS. On Linux it skips zsh when absent and native compilation; it still runs every Python test including the automation audit logic. The web server, RAM guard and CLI logic accept fake telemetry binaries in `PATH` and `GHOSTDESK_GLOBAL_DIR` / `GHOSTDESK_USERS_ROOT` overrides.

## Docs

- [docs/MAC_AUTOMATION.md](docs/MAC_AUTOMATION.md) — guided one-command setup, display audit, 1920x1080 / 1366x768 @ 60 Hz setup, permissions, click test and isolation options.
- [docs/CLI_INSTRUCTIONS.md](docs/CLI_INSTRUCTIONS.md) — full command reference.
- [docs/CONTEXT.md](docs/CONTEXT.md) — architecture: Monitor 0, monitors 1..N, RAM telemetry and the gate.
- [docs/SESSIONS.md](docs/SESSIONS.md) — naming, isolation and per-monitor mechanics.
- [AGENTS.md](AGENTS.md) — instructions for AI coding agents driving GhostDesk.
- [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), [brand/README.md](brand/README.md), [docs/DESIGN_SYSTEM.md](docs/DESIGN_SYSTEM.md).

## License

MIT — see [LICENSE](LICENSE).

GhostDesk is independent software and is not affiliated with Apple Inc. macOS, Mac, Screen Sharing and Apple silicon are trademarks of Apple Inc.
