# Monitors, Naming & Isolation (v4)

GhostDesk v4 replaces the fixed two-session model (`general`, `hackathontools`) with **Monitor 0 + unbounded virtual monitors `1..N`**.

## Monitor 0 — Original Session

- Label: `[0] Original Session — Host Console`
- Status: `ACTIVE (Original Session — Protected)`
- Read-only: any mutating `-m 0` command exits `1`.
- Queried live on every list: console user, UID, displays (`vdisplay --info`, then CoreGraphics, then cached `system_profiler`), RSS.

## Virtual monitors 1..N

Create as many as fit:

```bash
ghostdesk monitor create --resolution 1080p --profile standard --name "General"
ghostdesk monitor create --resolution 1440p --profile heavy --name "Build box"
ghostdesk monitors
```

Each monitor gets:

| Property | Value |
| :--- | :--- |
| ID | auto-increment `1, 2, 3, …` (no software cap) |
| Account | `ghostdesk<ID>` (no saved login password by default). Set one in the web app: More info → Login password (Mac login password used once and not stored, or a random password saved in `monitors/m<ID>/login_password`, mode 600). Clear it there or with `ghostdesk monitor password <ID> --clear` |
| Name / Label | `--name` or `monitor rename`; default `Monitor <ID>` |
| Tunnel port | first free port from `5900 + ID` upward |
| LaunchAgent | `/Users/ghostdesk<ID>/Library/LaunchAgents/com.ghostdesk.runner.plist` with argument `m<ID>`, `LimitLoadToSessionType = Aqua` |
| State | `/Users/Shared/ghostdesk/monitors/m<ID>/` — `monitor.env`, `display.env`, `display_state`, `vdisplay.pid`, `runner.pid`, `worker.env`, `login_password` (optional), `queue/`, `jobs/`, `workspace/`, `runner.log` |
| Viewer | separate `Screen Sharing` client on `vnc://ghostdesk<ID>@localhost:<TUNNEL_PORT>` for the monitor's own session (not a mirror of the host). `view` opens it only while the monitor is online; if Screen Sharing asks, choose **Log In** as `ghostdesk<ID>` |
| Speed | 1280×720 at 30 Hz without HiDPI by default; the runner runs `bin/ghostdesk-speed` (reduced transparency/motion, no window/Dock/Space animations) and `bin/ghostdesk-wallpaper` (solid static wallpaper) on boot. `ghostdesk -m <ID> speed` applies these live. The F9 helper selects View → Adaptive Quality automatically for GhostDesk viewers when it has Accessibility |

## Naming and selecting

```bash
ghostdesk use "Build box"            # default target for commands without -m
ghostdesk -m "Build box" status      # by name
ghostdesk -m 2 status                # by ID
ghostdesk -m m2 status               # m<ID> form
ghostdesk monitor rename 2 "Release" # rename
ghostdesk monitors                   # list all, current default marked
```

- Names are trimmed to 48 characters; control characters and `< > & " ' \` $ /` are removed; quotes are allowed.
- If several monitors share a name, an exact numeric ID always wins; otherwise the lowest matching ID is used.
- `GHOSTDESK_MONITOR` or `-m` overrides the default only for that command.

## Isolation guarantees

- Separate local macOS users and separate Aqua `WindowServer` sessions.
- Primary home folder locked to `700`; each monitor folder is host-owned (`1700`, sticky) with least-privilege ACLs: the monitor user can read `monitor.env`/`display.env` and write only `workspace/`, `jobs/`, `queue/` and runtime state files. `monitor.env`, `display.env` and `login_password` are never writable by the monitor user. `login_password` is optional and holds only a random password or the marker `__MAC_LOGIN_PASSWORD__`; the Mac login password is never stored.
- Shared loopback ports: bind jobs to free ports (`4100–4999` or port `0`).
- Separate clipboards (`clip-set`/`clip-get`) and env files (`worker.env`).
- Separate browser profiles, Dock, Cmd+Tab switcher and windows per monitor.
- Removing a monitor deletes only `monitors/m<ID>/` and its LaunchAgent/tunnel; `--delete-user` also deletes the `ghostdesk<ID>` account. Monitor 0 is never affected.

## Speed defaults

- Viewer lag is not caused by free RAM. Each monitor session applies fast visual defaults as its own user: reduced transparency/motion, no window open/close/resize animations, calmer Dock/Spaces and Stage Manager off (`bin/ghostdesk-speed`), plus a solid static wallpaper via NSWorkspace (`bin/ghostdesk-wallpaper`, no Automation permission; a custom wallpaper you chose is kept). The runner schedules these at every boot and after a display reload.
- New monitors start at the fastest display: **1280×720 at 30 Hz**, no HiDPI. During `./install.sh`, existing monitor display sizes are kept. Running `ghostdesk -m <ID> speed` applies the fastest default (or keeps a smaller display) to any monitor. `ghostdesk automation start --resolution 1920x1080` (or `1366x768`) is one guided command that creates or reuses a monitor, waits for sign-in, sets a 1x, 60 Hz display whose main origin is `(0, 0)`, guides permissions, runs the click test, hides the viewer and runs your macro with `--macro`. `ghostdesk -m <ID> automation setup --resolution 1920x1080` does just the display part. When the F9 helper has Accessibility, it selects **View → Adaptive Quality** automatically when a GhostDesk viewer opens (the fastest quality; Full Quality is heavier; personal Screen Sharing sessions are unchanged). `ghostdesk perf` and `ghostdesk doctor` show display load and CPU-heavy processes.

## Viewer hotkey, lock and clicks

- **F9** hides the Screen Sharing viewer without moving the mouse; press **F9** again to show and focus it. It hides only the viewer window; monitor jobs and processes keep running. The host helper is installed by `./install.sh` (`com.ghostdesk.hotkey`). When a GhostDesk viewer opens, the helper also selects **View → Adaptive Quality** in its View menu (once it has Accessibility) so the viewer uses the fastest quality. If F9 is a media key on your keyboard, enable standard function keys or press **Fn+F9**.
- While the viewer is visible, the helper locks your cursor inside the viewer's content area: the mouse is disassociated from the cursor, so moving the mouse cannot take the cursor out of the viewer; clicks on the title bar/toolbar or underlay/desktop, hide/close/minimize/quit shortcuts, Space/Mission Control swipes and hot corners are blocked. Only **F9** hides or shows the viewer and frees the cursor. Grant **Accessibility** to `ghostdesk-hotkey` when macOS asks (System Settings → Privacy & Security → Accessibility); `ghostdesk doctor` checks it. F7/F8 pass through to the monitor.
- **AutoClicker app:** `ghostdesk -m <ID> autoclicker` finds a real third-party autoclicker app in this Mac's local Applications folders (`/Applications` or `~/Applications`), launches it in the monitor, and opens its Accessibility pane. Apps in `/Applications` run in place; apps in `~/Applications` are copied into the monitor's `~/Applications` when missing there. GhostDesk never downloads an autoclicker. It reuses an autoclicker already in the monitor; otherwise it prefers `AutoClicker.app`, then any local bundle whose name looks like an autoclicker. An app name (for example `"Auto Clicker for Mac"`) is matched to a local app in those folders; an app installed only in the monitor launches by name. A local `.app` path or `--autoclicker-app PATH` is copied in and launched, replacing a same-named monitor copy. The app needs Accessibility inside the monitor; enable the switch for the app path shown by the command, then quit and reopen it. Use the app's own window or shortcuts in the viewer (the Auto Clicker app uses Option+Command+S to start and Option+Command+X to stop). `automation start --autoclicker` copies it and includes its Accessibility guide. The app runs in the monitor session and never clicks your host screen.
- **TinyRecorder** must run inside the monitor, not on the host. `ghostdesk -m <ID> tinyrecorder` installs TinyRecorder 1.9.0 in the monitor when missing, launches its GUI there and opens the monitor's Accessibility + Input Monitoring panes. Add TinyRecorder to both lists in the monitor's System Settings, then quit and reopen it. `automation start --tinyrecorder` or `automation start --macro <TinyRecorder file>` always shows the TinyRecorder permission guide, opens its panes, and checks its Input Monitoring with an empty-macro `--play`; Accessibility is not checked automatically. TinyRecorder macro files run unchanged with `ghostdesk -m <ID> automation run /path/to/macro.tinyrec` (or `.trm`, `.txt`, `.rec`); GhostDesk converts non-`.tinyrec` formats inside the monitor first. Keyboard hotkeys (F7/F8) can work without those grants while mouse recording cannot.
- A macro that runs in your own login session clicks your own screen. Run it inside the monitor (`ghostdesk automation start --resolution 1920x1080 --macro /path/to/your-macro` or `ghostdesk automation run /path/to/your-macro`), run it directly there (`ghostdesk -m <ID> exec "..."`) or use `ghostdesk -m <ID> click X Y` (no coordinates clicks at the monitor's current cursor). The click helper runs inside the monitor's Aqua session and may need Post Event/Accessibility permission there (`ghostdesk -m <ID> permissions accessibility`).

## Legacy data

Older `sessions/general` and `sessions/hackathontools` data is not used by v4. `install.sh` retires legacy `com.ghostdesk.session.*` LaunchAgents and copies any legacy workspace/`worker.env` into `monitors/m1/` when Monitor 1 is created, keeping old macOS accounts untouched. Use `ghostdesk monitor remove <ID>` and delete old accounts manually if you no longer need them.
