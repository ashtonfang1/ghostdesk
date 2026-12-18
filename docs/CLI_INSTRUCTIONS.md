# GhostDesk CLI Instructions (v4.2.0)

Complete command reference for `ghostdesk`, the unbounded RAM-gated multi-monitor manager for macOS. `ghostdesk help` prints the short version.

## Global syntax

```text
ghostdesk [-m <ID|name>] <command> [options]
```

- `-m`, `--monitor`, `-s`, `--session` select a virtual monitor by ID (`2`), `m<ID>` (`m2`) or name (`"Build box"`, case-insensitive). They work before or after the subcommand and as `-m2`.
- `GHOSTDESK_MONITOR` is used when no flag is given.
- Fallback order: flag / env → `/Users/Shared/ghostdesk/default_monitor` → lowest existing monitor ID → `1`.
- `-m 0` targets **Monitor 0** (host console). Only `status` is allowed; every mutating command exits `1`.
- Installed binary: `/Users/Shared/ghostdesk/bin/ghostdesk` (a `ghostdesk` symlink is placed on your `PATH` by `install.sh`).

## Automation environment (`automation`)

Set up a virtual monitor for an existing macro with one guided command, audit the display and privacy permissions, test synthetic clicks, and run the macro unchanged. Full guide: [MAC_AUTOMATION.md](MAC_AUTOMATION.md).

| Command | Description |
| :--- | :--- |
| `ghostdesk automation start [--resolution 1920x1080\|1366x768] [--macro PATH] [--background] [--wait SECONDS] [--no-input] [--json]` | Guided, resumable setup. Uses the default monitor (or `-m <ID>`) or creates Monitor 1 named `Macro box` with a random saved login password. Sets a random password if the monitor has none, boots the monitor and waits for sign-in in the viewer, runs `setup`, opens the monitor's permission panes and re-checks until granted (press Enter to re-check, `s` to skip), runs `test`, hides the viewer on success, and with `--macro` copies the macro into the monitor workspace and runs it. Exit `0` verified, `1` not verified or macro failed, `2` usage/prerequisite error. |
| `ghostdesk [ -m <ID> ] automation run [--background] <path\|command> [args...]` | Copies a local file to `macro/<name>` or a folder to `macro/<name>/` in the monitor workspace and runs it unchanged through `exec`. A folder uses the file named like the folder or its only executable top-level file. Non-path text runs as a command inside the monitor. Arguments after the path go to the macro. `--background` starts job `macro` (replacing a previous one). Foreground exit code is passed through. Uses the default monitor when `-m` is omitted. |
| `ghostdesk automation check [--json]` | Read-only audit of the current login session: display logical/pixel size, origin, main flag, refresh rate, 1x/HiDPI, and Accessibility, Post Events, Input Monitoring, Screen Recording for the helper process. |
| `ghostdesk -m <ID> automation check [--json]` | Runs the same audit inside that monitor's Aqua session (`--inside` internally) and compares the main display with `display.env`. Requires the monitor to be online. |
| `ghostdesk -m 0 automation check` | Read-only host audit using the same format as `check` without a monitor. |
| `ghostdesk [ -m <ID> ] automation setup [--resolution 1920x1080\|1366x768] [--json]` | Requires an online monitor; uses the default monitor when `-m` is omitted. Runs `speed --resolution ... --refresh 60` (non-HiDPI), waits for `ACTIVE <W>x<H>@60Hz 1x`, then verifies main at `(0, 0)`. Permissions are reported but do not fail display setup. |
| `ghostdesk [ -m <ID> ] automation test [--target X,Y ...] [--timeout SECONDS] [--json]` | Runs `ghostdesk-clickprobe` inside the default (or `-m`) monitor. Default targets are `(0, 0)` and the display center. Opens a full-screen target window, clicks with real `gclick`, and passes when every click lands within 2 px. |

Exit codes: `0` pass, `1` check/test/start not verified or macro failed, `2` usage or prerequisite error (monitor offline, helper missing). `--json` returns the full report; for `start`, progress goes to stderr and the report goes to stdout. `ghostdesk-permissions --request` shows the macOS prompts for the helper; `ghostdesk -m <ID> permissions` opens the monitor's panes.

## Monitor 0 (host)

```bash
ghostdesk -m 0 status            # live console user, displays, RSS, ACTIVE (Original Session — Protected)
ghostdesk -m 0 status --json
ghostdesk -m 0 shutdown          # exit 1 — protected
ghostdesk monitor remove 0       # exit 1 — protected
```

Monitor 0 is also the first row of `ghostdesk monitors`.

## Monitors & lifecycle

| Command | Description |
| :--- | :--- |
| `ghostdesk monitors [--json]` | Monitor 0 + all virtual monitors `1..N` + Total/Used/Available/Safe RAM bar. Aliases: `list`, `sessions`, `monitor list`. |
| `ghostdesk monitor plan [--resolution WxH\|preset] [--hidpi] [--profile light\|standard\|heavy] [--monitor <ID>] [--json]` | Pre-flight RAM calculation. Creates nothing. Exit `0` if the next monitor (or the given existing monitor) fits, `1` otherwise. |
| `ghostdesk monitor create [--resolution ...] [--hidpi] [--profile ...] [--name "<label>"] [--random-password]` | RAM-gated creation of the next ID. Refuses with exit `1` if it does not fit or pressure ≥ 2. No `--force`. By default no login password is saved; set one in the web app (More info > Login password). `--random-password` makes a saved random password; `--mac-password` uses your Mac login password once (hidden prompt, not saved). |
| `ghostdesk monitor remove <ID> [--delete-user]` | Stops jobs, tunnel, LaunchAgent and Aqua session, deletes `monitors/m<ID>/`; never Monitor 0. `--delete-user` also deletes the macOS account. |
| `ghostdesk monitor rename <ID> "<new name>"` | Name/rename a monitor (stored as `NAME` and `LABEL` in `monitor.env`). |
| `ghostdesk monitor password <ID> [--clear \| --reset [--random \| --rebuild-account]]` | Show the login password state, clear it, or reset it. `--clear` removes the saved password (default "nothing"). `--reset` sets your Mac login password (asks once, hidden input, not saved); with no terminal attached it makes a random password instead. `--reset --random` sets a new random password saved in `login_password` (mode 600). `--reset --rebuild-account` stops the monitor and rebuilds a damaged `ghostdesk<ID>` account and home folder (the GhostDesk workspace is kept); the web app asks for confirmation first. `--mac-password` is an explicit form of `--reset` for a Terminal; `--mac-password-stdin` reads the password from one stdin line for the web app. |
| `ghostdesk monitor repair <ID>` | Re-apply folder ACLs, access groups and the Aqua LaunchAgent. |
| `ghostdesk use <ID\|name>` | Set the default monitor (writes `/Users/Shared/ghostdesk/default_monitor`). `use 0` exits `1`. |
| `ghostdesk boot-all [--hide]` / `ghostdesk shutdown-all` | Apply to every virtual monitor; Monitor 0 is never touched. |
| `ghostdesk ui [--port 4780] [--no-open]` | Start the local web app. |

Resolution presets: `720p` = 1280×720 (default), `900p` = 1600×900, `1080p` = 1920×1080, `1440p` = 2560×1440, `4k` = 3840×2160, `ultrawide` = 3440×1440, or `WxH` (min 640×480, max 7680×4320). New monitors default to 1280×720 at 30 Hz without HiDPI.

Profiles: `light`, `standard` (default), `heavy`.

## Monitor login passwords

- **Default: no saved login password.** `ghostdesk monitor create` gives the new `ghostdesk<ID>` account an internal random password and does not store or show it. `monitors/m<ID>/login_password` is absent, so you cannot sign in until you set one in the web app settings.
- **Set it in the web app:** select the monitor, open *More info → Login password*, enter your Mac login password and press *Change password*, or tick *Generate a new separate password instead*. The browser sends the Mac password only to the local GhostDesk server on `127.0.0.1`, which passes it to the CLI on stdin (`--mac-password-stdin`); it is not stored or logged. **Clear saved password** removes the saved password and returns the monitor to the default "nothing" state.
- **CLI creation options:** `ghostdesk monitor create --random-password` makes a 20-character password and saves it in `monitors/m<ID>/login_password` (mode 600). `--mac-password` asks once for your Mac login password (hidden) and does not save it; `monitors/m<ID>/login_password` then holds only the marker `__MAC_LOGIN_PASSWORD__`. `--mac-password-stdin` reads it from stdin for scripts.
- **Show, clear or reset:** `ghostdesk monitor password <ID>` shows the saved password or says `same as your Mac login password` / `(not stored)`. `ghostdesk monitor password <ID> --clear` removes the saved password. `--reset` sets your Mac login password (asks once, hidden input); `--reset --random` makes a new random password; `--reset --rebuild-account` rebuilds a damaged account. GhostDesk verifies a new password with `dscl . -authonly` and, if `sysadminctl` refuses, tries `dscl . -passwd` (including the saved old password). If that still fails, the web app shows password-free details and offers a confirmed **Rebuild monitor account…** button, which stops the monitor, rebuilds its dedicated macOS account and home folder, keeps the GhostDesk workspace, and resets that account's app permissions and settings.

## RAM guard

```bash
python3 /Users/Shared/ghostdesk/bin/ram_guard.py status
python3 /Users/Shared/ghostdesk/bin/ram_guard.py monitor0 [--json]
python3 /Users/Shared/ghostdesk/bin/ram_guard.py monitor <ID> [--json]
python3 /Users/Shared/ghostdesk/bin/ram_guard.py plan --resolution 4k --hidpi --profile heavy [--json]
```

Standard library only. Telemetry: `sysctl -n hw.memsize`, `hw.pagesize`, `vm_stat`, `kern.memorystatus_vm_pressure_level`, `vm.swapusage`, `ps -axo uid=,rss=`, `stat -f "%Su" /dev/console`, `vdisplay --info` (fallbacks: in-process CoreGraphics query, cached `system_profiler SPDisplaysDataType`). On non-macOS development hosts it falls back to `/proc/meminfo` and fake commands in `PATH` can simulate any Mac.

Sample output when the monitor fits (16.00 GiB Mac, no virtual monitors yet):

```text
== GhostDesk RAM check ==

Monitor 1: 1280x720, standard profile
  Needs:           2.73 GiB
  Free RAM:        13.50 GiB of 16.00 GiB
  Kept for macOS:  2.00 GiB
  Safe to use:     11.50 GiB
  Memory pressure: NORMAL

OK: Monitor 1 fits. GhostDesk can create or start it now.
  Breakdown: session 1.15 GiB + framebuffer 0.01 GiB + RFB 0.12 GiB + standard profile 1.45 GiB
```

When the monitor does not fit, the check exits `1` and lists smaller options that do:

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

When kernel memory pressure is `WARN`/`CRITICAL`, the check also exits `1`, even if free RAM looks sufficient, and gives advice for that cause (lowering the resolution does not change memory pressure):

```text
REFUSED: Memory pressure is WARN.
Your Mac has enough free RAM for this monitor, but macOS reports memory pressure WARN.
GhostDesk starts new monitors only when pressure is NORMAL.

What to do:
  - Close apps you are not using, then try again.
  - Wait a minute or two, then try again.
  - If pressure stays WARN, restart your Mac.
```

Running monitors and pending reserve are printed only when they are not zero. `--json` output is unchanged (`fits`, `reasons`, `pressure_block`, `needed_gib`, `safe_allocatable_gib`, `max_additional`, `host`, `monitors`, `budget`, ...).

## Per-monitor commands

| Command | Description |
| :--- | :--- |
| `status [--json]` | Monitor identity, display state, tunnel port, viewer, sleep guard, jobs and live/reserved RAM. |
| `boot [--hide]` | RAM-gates boot (offline monitors), starts tunnel/sleep guard, opens a separate Screen Sharing viewer for the monitor's session, waits for the Aqua session; on timeout prints a session-limit diagnostic. Alias: `desktop`. |
| `hide` | Hide every Screen Sharing viewer window (no Dock icon, no focus, no throttling). Monitor jobs keep running. |
| `view` | Open/bring the online monitor's separate viewer on screen. Refuses when the monitor is offline so it never opens a mirror of your own screen. |
| `desktop` | Alias of `boot`. |
| `peek [--open] [out.png]` | Headless screenshot inside the monitor (default `/tmp/ghostdesk_view_<ID>.png`). |
| `record [seconds] [--open] [out.mov]` | Headless screen recording (default 10 s). |
| `speed [--resolution WxH\|preset] [--refresh 30..120]` | Apply the fastest settings now and for future boots: 1280×720 (720p) at 30 Hz (or keep a smaller display), no HiDPI, reduced transparency/motion, no window/Dock/Space animations, static wallpaper.
 An explicit `--resolution` or `--refresh` overrides the defaults. Print `$ speed --help` for details. |
| `resolution [WxH\|preset] [--hidpi\|--no-hidpi] [--refresh N]` | Show or change the virtual display size and refresh rate (new monitors default to 1280×720 at 30 Hz without HiDPI). |
| `shutdown` | Stop jobs, tunnel, sleep guard and the monitor's Aqua session (frees RAM). |
| `open-app "<App>" [args...]` | Open a GUI app inside the monitor. |
| `permissions [accessibility\|input\|screen\|all]` | Open the monitor's own System Settings Privacy & Security panes (Accessibility, Input Monitoring, Screen Recording). |
| `tinyrecorder [App Name]` | Launch TinyRecorder inside the monitor and open its Accessibility + Input Monitoring panes. |
| `exec "<cmd>"` | Run a synchronous command inside the monitor (≤10 min). |
| `click [x y] [--button left\|right\|middle] [--double] [--count N] [--delay ms]` | Click inside the monitor's own screen. With no `x y`, clicks at the monitor's current cursor. Use this (or run the macro inside the monitor) instead of a host-level click macro. |
| `set-cmd [--job <name>] "<cmd>"` | Set the default workload command or a named job. |
| `start [--job <name>] ["<cmd>"]` | Start a job (continuous, supervised). |
| `stop [--job <name>\|--all]` | Stop a job or all jobs. |
| `restart [--job <name>]` | Restart a job. |
| `jobs` | List jobs and their status. |
| `logs [--job <name>] [--recent\|--clear [--lines N]]` | Show job logs. |
| `push <local_path> [workspace_subpath]` | Copy files into the monitor workspace with monitor-user permissions. |
| `pull <workspace_rel_path> [local_dest]` | Copy files out of the monitor workspace. |
| `clip-set "<text>"` / `clip-get` | Set/get the monitor's own clipboard. |
| `env {list\|set K=V\|unset K\|import <file>\|clear}` | Manage env vars injected into that monitor's jobs. |

## Examples

```bash
# Plan and create named monitors
ghostdesk monitor plan --resolution 1440p --profile standard
ghostdesk monitor create --resolution 1440p --profile standard --name "Build box"
ghostdesk monitor create --resolution 1080p --profile light --name "Scratch"
ghostdesk monitors

# Work inside a monitor by name
ghostdesk -m "Build box" boot --hide
ghostdesk -m "Build box" exec "sw_vers && pwd"
ghostdesk -m "Build box" click 640 360
ghostdesk -m "Build box" click --double 640 360
ghostdesk -m "Build box" push ./project app
ghostdesk -m "Build box" start --job dev "cd ~/workspace/app && npm run dev"
ghostdesk -m "Build box" logs --job dev --recent
ghostdesk -m "Build box" peek --open /tmp/build.png

# Fastest viewer (the defaults)
ghostdesk -m 1 speed
ghostdesk -m 1 speed --resolution 1024x640   # even fewer pixels
ghostdesk -m 1 speed --resolution 1600x900   # bigger screen
ghostdesk perf

# Manage monitors
ghostdesk monitor rename 2 "Release box"
ghostdesk use "Release box"
ghostdesk -m 2 shutdown
ghostdesk monitor remove 2 --delete-user
```

## Desktop & web app

```bash
ghostdesk ui                    # http://127.0.0.1:4780/ with private token link
ghostdesk ui --port 4781 --no-open
open -a "GhostDesk Sessions"    # optional native WKWebView shell
```

The web app shows Monitor 0 (read-only *Your desktop*) and every virtual monitor with live previews, a Memory panel, Start/Open screen, Hide screen, Stop, *More info* (rename, details, Login password, jobs when present, Make default, Remove), and a RAM-gated Add monitor dialog with a plain-language fits/refused message (Details shows the raw numbers). The dialog does not ask for a password: new monitors have no saved login password by default. *More info → Login password* is the only place to set or change a monitor's password: enter your Mac login password (used once, not saved) or tick *Generate a new separate password instead*. **Clear saved password** returns the monitor to the default "nothing" state.

## Speed and lag

Viewer lag is not caused by free RAM. Screen Sharing encodes the monitor's pixels on the CPU (`screensharingd`), decodes them in the Screen Sharing app, and the monitor's WindowServer renders them first; larger displays, HiDPI, high refresh rates and animated desktops add work.

- During `./install.sh`, existing monitor display sizes are kept. Nothing is migrated to 1280×720 automatically. Use `ghostdesk -m <ID> speed` to apply the fast defaults, or `ghostdesk -m <ID> automation setup` for a 1920×1080 or 1366×768 1x 60 Hz automation display.
- New monitors default to the fastest display: **1280×720 (720p) at 30 Hz without HiDPI**. They also run `bin/ghostdesk-speed` on boot for the isolated monitor user: reduced transparency and motion, no window open/close/resize animations, calmer Dock/Spaces, Stage Manager off. `bin/ghostdesk-wallpaper` sets a plain solid wallpaper once the virtual display is active (a custom wallpaper you pick in the monitor is kept).
- When the F9 viewer helper is running and has Accessibility, it selects **View → Adaptive Quality** automatically for each GhostDesk viewer (one connected to localhost/ghostdesk); personal Screen Sharing sessions are not changed. Apple describes Adaptive Quality as the faster option (Full Quality is heavier). If you switch to Full Quality yourself, choose **View → Adaptive Quality** again.
- `ghostdesk -m <ID> speed` applies these settings live to an existing monitor: it reloads the display to **1280×720 at 30 Hz, no HiDPI** (it keeps a smaller display), runs the speed defaults, and sets the static wallpaper. Use `--resolution 1600x900` or `--resolution 1080p` for a bigger screen, or `--refresh 60` for a higher rate.
- `ghostdesk perf` prints load average, memory/CPU summary, the top 8 CPU processes, the App Nap state, and each monitor's configured display load (MP per frame and MP/s) plus whether the monitor session has the speed defaults. `ghostdesk doctor` also reports the display and warns when it is larger than the fastest default (1280×720 @ 30 Hz, no HiDPI).
- If lag remains, try fewer pixels: `ghostdesk -m <ID> speed --resolution 1024x640`. Check whether the top CPU process is `WindowServer` (monitor rendering), `screensharingd`/`Screen Sharing` (encoding/decoding), or an app inside the monitor.

## Viewer hotkey and lock (F9)

`./install.sh` compiles `src/hotkey.m` and installs the host LaunchAgent `com.ghostdesk.hotkey`. Press **F9** to hide the Screen Sharing viewer without moving the mouse; press **F9** again to show and focus it. It hides only the viewer window; monitor macros and processes keep running. If no viewer is open, F9 runs `ghostdesk view` for the default monitor, which opens only when that monitor is online.

While the viewer is visible, the helper locks your cursor inside the viewer's content area:

- The mouse is disassociated from the cursor while locked: hardware mouse motion moves the cursor only inside the viewer, so moving the mouse cannot take the cursor out of the viewer.
- The viewer's title bar, close/minimize/zoom buttons and toolbar are outside the lock area; clicks, drags and scrolls there or on the underlay/desktop are dropped.
- Hide/close/minimize/quit shortcuts are blocked: Cmd+H/Q/W/M, Cmd+Space, Cmd+Option+D/Esc/X, Ctrl+arrows, F3, F4 and F11. Cmd+Tab, Cmd+` and Cmd+Ctrl+F still pass through so you can switch apps/windows inside the monitor and toggle full screen; the helper keeps the viewer in front.
- Trackpad Space, Mission Control, App Exposé, Show Desktop and Launchpad swipes are blocked.
- Hot corners, the menu bar and the Dock are kept out of reach by a 2 px screen-edge margin.
- Pressing **F9** to hide the viewer re-associates the mouse with the cursor and frees it.

Only **F9** hides or shows the viewer. F7/F8 and other keys pass through to the monitor (TinyRecorder). When a GhostDesk Screen Sharing viewer opens, the same helper also selects **View → Adaptive Quality** in its View menu (the fastest quality) once it has **Accessibility** permission (System Settings → Privacy & Security → Accessibility); personal Screen Sharing sessions are not changed. `ghostdesk doctor` checks it; `/tmp/ghostdesk-hotkey.log` has helper messages. If F9 controls media playback on your keyboard, enable *Use F1, F2, etc. keys as standard function keys* in System Settings → Keyboard, or press **Fn+F9**.

## TinyRecorder inside a monitor

TinyRecorder must run inside the monitor's own Aqua session, not on your host desktop. Its keyboard hotkeys can work without permissions while mouse recording cannot, because recording uses an event tap that needs **Input Monitoring** and playback needs **Accessibility**.

```bash
ghostdesk -m <ID> tinyrecorder            # launches TinyRecorder + opens Accessibility and Input Monitoring in the monitor
# or, if the app has a different name:
ghostdesk -m <ID> tinyrecorder "TinyTask"
ghostdesk -m <ID> permissions             # open Accessibility, Input Monitoring and Screen Recording in the monitor
ghostdesk -m <ID> permissions input       # open only Input Monitoring
```

In the monitor's System Settings, add TinyRecorder to **Privacy & Security → Accessibility** and **Privacy & Security → Input Monitoring**, turn both switches on, then quit and reopen TinyRecorder inside the monitor. Install it in `/Applications` (or the monitor user's `~/Applications`) so the monitor account can open it. TinyRecorder's defaults are F6 record/stop, F7 stop everything and F8 play; remap them in TinyRecorder → Preferences → Hotkeys. **F9** is the GhostDesk viewer hide/show key. TinyRecorder hides its own window during playback by default (*Hide during playback* in its settings); turn that off if you want its window to stay visible.

## Macro clicks

A macro that runs in your own login session sends clicks to your own screen. To click inside a GhostDesk monitor, run the macro inside that monitor (`ghostdesk -m <ID> exec "..."`) or call `ghostdesk -m <ID> click X Y`. The first click may need Post Event/Accessibility permission for `/Users/Shared/ghostdesk/bin/gclick` inside the monitor session (System Settings → Privacy & Security → Accessibility; open it with `ghostdesk -m <ID> permissions accessibility`).

## Exit codes

- `0` success.
- `1` refusal/error: RAM gate refusal, memory pressure WARN/CRITICAL, protected Monitor 0 target, invalid arguments, missing monitor, failed command.

## Diagnostics

```bash
ghostdesk doctor
ghostdesk perf
ghostdesk version
ghostdesk -m 1 status --json
ghostdesk monitors --json
```
