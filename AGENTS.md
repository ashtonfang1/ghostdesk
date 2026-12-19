# AI CLI Agent Context & Instructions (`GhostDesk` v4)

Use this specification whenever an AI CLI coding agent (Claude Code, Gemini CLI, Codex CLI, Cursor, Aider, or the GhostDesk web app agent) operates GhostDesk from the user's primary macOS account.

## Core model

GhostDesk manages **an unbounded set of virtual monitors**. Each monitor is a separate macOS Aqua desktop session with its own local user, virtual display, Screen Sharing tunnel, workspace, job queue and clipboard — so mouse, keyboard, windows, browsers and recordings never touch the user's desktop or another monitor.

| ID | Label | Account | State folder |
| :--- | :--- | :--- | :--- |
| `0` | `[0] Original Session — Host Console` | console user (host) | none — **read-only, protected** |
| `1..N` | user-chosen names (default `Monitor <ID>`) | `ghostdesk<ID>` | `/Users/Shared/ghostdesk/monitors/m<ID>/` |

IDs auto-increment with no software cap. How many monitors can run at once is decided **only** by live hardware RAM via `scripts/ram_guard.py` (and macOS simultaneous GUI session limits).

## Monitor 0 — never mutate

- Monitor 0 is the host's primary physical login session. It appears first in `ghostdesk monitors`, `ghostdesk monitor list` and `ghostdesk -m 0 status`.
- Any mutating or destructive command aimed at `-m 0` / `--monitor 0` (`boot`, `stop`, `shutdown`, `remove`, `hide`, `resolution`, `view`, `use 0`, `monitor remove 0`, …) fails immediately with exit code `1` and prints a protection message. Do not try to work around this.
- Do not stop, log out, resize, hide or reconfigure the user's desktop.

## Choosing and naming monitors

- Target a monitor on any per-monitor command with `-m <ID|name>` (also `--monitor`, `-s`, `--session`, or `GHOSTDESK_MONITOR`). Names match case-insensitively.
- Without a flag, commands use the monitor saved in `/Users/Shared/ghostdesk/default_monitor` (set with `ghostdesk use <ID|name>`); if unset they use the lowest existing monitor ID, or `1`.
- Name or rename with `ghostdesk monitor rename <ID> "<new name>"` or `ghostdesk monitor create --name "<label>"` (also in the web app's *More info → Rename*). Names are trimmed, spaces collapsed, max 48 chars; control characters and `< > & " ' \` $ / \` are removed by both the CLI and the web server.
- List with `ghostdesk monitors` (aliases `list`, `sessions`, `monitor list`), adding `--json` for machine-readable output.
- `ghostdesk boot-all` / `shutdown-all` act on every virtual monitor; Monitor 0 is never included.

## Live RAM gate — hard rule, no bypass

Before **creating** a monitor (`monitor create`) or **booting an offline monitor** (`-m <ID> boot`), GhostDesk runs `scripts/ram_guard.py`:

- Reads `sysctl -n hw.memsize`, dynamic `hw.pagesize`, `vm_stat` (active − purgeable + wired + compressor), `kern.memorystatus_vm_pressure_level` (`1` NORMAL, `2` WARN, `4` CRITICAL) and `vm.swapusage`.
- RAM needed = `1.15` GiB base session + `w*h*(4 if hidpi else 1)*4*4` bytes framebuffer + `0.12` GiB RFB + profile (`light 0.65`, `standard 1.45`, `heavy 2.75`).
- `Safe Allocatable = max(0, Available − 2.00 GiB reserve − pending baseline of online monitors)`.
- If `Needed > Safe Allocatable` **or** pressure `>= 2`: **refuse with exit code 1**. **There is no `--force` flag.**
- Never attempt to bypass, edit around, or disable the RAM guard. When a create/boot is refused, do not retry it repeatedly; report the printed numbers and suggest stopping an existing monitor (`ghostdesk -m <ID> shutdown`), lowering `--resolution`, or using `--profile light`.

Pre-flight without changes: `ghostdesk monitor plan --resolution 4k --hidpi --profile heavy` (exit `1` when it does not fit). If macOS fails to spawn an Aqua session (concurrent GUI login ceiling), `boot` waits a bounded time and prints a session-limit diagnostic; stop an idle monitor or reboot instead of retrying in a loop.

## Agent operating primitives

- **Inspect:** `ghostdesk monitors`, `ghostdesk -m <ID> status [--json]`, `ghostdesk doctor`, `ghostdesk perf`, `ghostdesk monitor plan ...`, `ghostdesk automation check [--json]` (current session) and `ghostdesk -m <ID> automation check` (inside that monitor).
- **Automation display environment:** `ghostdesk -m <ID> automation setup [--resolution 1920x1080|1366x768]` sets 1x, 60 Hz, main at (0, 0) and verifies it. `ghostdesk -m <ID> automation test [--target X,Y]` runs an app-agnostic full-screen synthetic click test through `gclick`. Never change the user's host display arrangement; run macros inside a monitor with `exec` so their coordinates and input stay in that session. TinyRecorder macro files (`.tinyrec`, `.trm`, `.txt` with a `TINYRECORDER` header, `.rec`) run unchanged through `TinyRecorder --play` inside the monitor; `automation start --tinyrecorder` or passing such a file to `--macro` installs TinyRecorder 1.9.0 in the monitor if missing, always shows TinyRecorder's own permission guide, and checks its Input Monitoring with an empty `--play` macro; Accessibility is not checked automatically. Never edit the user's TinyRecorder macro.
- **Speed / lag:** viewer lag is not a RAM problem. New monitors default to the fastest display: 1280×720 at 30 Hz without HiDPI; monitor sessions run reduced transparency/motion, no window/Dock/Space animations and a static wallpaper. The F9 viewer helper selects **View → Adaptive Quality** automatically when a Screen Sharing viewer opens (it needs Accessibility). If the viewer is slow, run `ghostdesk -m <ID> speed` (sets 1280×720 @ 30 Hz, no HiDPI, or keeps a smaller display; applies the session defaults live). Use `ghostdesk perf` to see display load and top CPU processes before blaming RAM; never suggest lowering RAM or bypassing the RAM gate for speed.
- **Create / remove:** `ghostdesk monitor create [--resolution 720p|900p|1080p|1440p|4k|ultrawide|WxH] [--hidpi] [--profile light|standard|heavy] [--name "..."] [--random-password]` (default 720p, 1280×720 at 30 Hz without HiDPI), `ghostdesk monitor remove <ID> [--delete-user]` (never Monitor 0). New monitors have no saved login password by default; set one only in the web app (More info > Login password) or with explicit CLI flags. Creation may require sudo/admin approval — do not store or echo the monitor login password except when the user asks (`ghostdesk monitor password <ID>`), and never ask for or pass the user's Mac login password as a command-line argument. The web app's Login password panel can set the monitor password to the user's Mac login password via stdin (not stored) or generate a random one; **Clear saved password** returns it to the default "nothing" state. The user can change an existing monitor in the web app (More info > Login password) or with `ghostdesk monitor password <ID> --reset` in their own Terminal. Account rebuilds are destructive (they replace the monitor's macOS account and home folder) and only run when the user explicitly confirms the **Rebuild monitor account…** button or passes `--rebuild-account`.
- **Stage files:** `ghostdesk -m <ID> push <local_path> <workspace_subpath>` writes into `/Users/Shared/ghostdesk/monitors/m<ID>/workspace/...`; never execute paths inside the primary user's private `$HOME`.
- **Secrets:** `ghostdesk -m <ID> env set KEY=VALUE` or `ghostdesk -m <ID> env import <.env>` — per monitor, never copied between monitors.
- **Run work:** `ghostdesk -m <ID> exec "<cmd>"` (synchronous, ≤10 min) or background jobs: `start --job <name> "<cmd>"`, `jobs`, `logs --job <name> --recent`, `stop --job <name>`, `restart`.
- **Visual checks:** `ghostdesk -m <ID> peek /tmp/gd_<ID>.png` (add `--open` to view), `record 12 /tmp/gd_<ID>.mov`. Keep the viewer hidden (`hide`) during autonomous work; call `view` only when the user must complete a one-time login/CAPTCHA, then `hide` again. `view` opens only an online monitor; for sign-in use `boot`, sign in as `ghostdesk<ID>`, and choose **Log In** (not *Share Display*) so the viewer is a separate session. While the viewer is visible, the F9 helper locks the host cursor inside the viewer's content area so it cannot leave the viewer; press F9 to hide/unlock.
- **Clicks inside a monitor:** `ghostdesk -m <ID> click [x y] [--button left|right|middle] [--double] [--count N]` sends a click inside the monitor's own Aqua session. A host-level click macro clicks Monitor 0; run the macro inside the monitor (`exec`) or use `click`. Verify alignment and click delivery with `automation check` and `automation test`; `gclick` needs Accessibility inside the monitor session. F9 toggles the host Screen Sharing viewer hide/show and locks the cursor inside the viewer's content area while visible; hiding the viewer does not stop monitor jobs. F7/F8 pass through to the monitor.
- **AutoClicker app:** `ghostdesk -m <ID> autoclicker [App Name|PATH] [--autoclicker-app PATH]` finds a real third-party autoclicker app in this Mac's local Applications folders (`/Applications` or `~/Applications`) and launches it inside the monitor, opens its Accessibility pane, and reports launch errors. Apps in `/Applications` run in place; apps from `~/Applications` or `--autoclicker-app PATH` are copied into the monitor's `~/Applications` (`--autoclicker-app PATH` replaces a same-named monitor copy). It reuses an autoclicker already in the monitor, or prefers `AutoClicker.app`, then any local `.app` whose name looks like an autoclicker. GhostDesk never downloads an autoclicker. `ghostdesk -m <ID> autoclicker "Auto Clicker for Mac"` matches a local app by name; an app installed only in the monitor launches by name without installing. The app needs Accessibility inside the monitor; confirm the switch for the app path shown by the command, then quit and reopen the app there. Use the app's own window or shortcuts in the viewer (the Auto Clicker app uses Option+Command+S / Option+Command+X). `automation start --autoclicker` copies it and always shows its Accessibility guide; an unconfirmed grant stops a `--no-input` run. Never make an autoclicker click on the host session (Monitor 0).
- **TinyRecorder / AutoClicker / GUI permissions:** TCC grants are per macOS user. Run `ghostdesk -m <ID> tinyrecorder` (installs TinyRecorder 1.9.0 in the monitor when needed, launches its GUI there, and opens the monitor's Privacy & Security panes), `ghostdesk -m <ID> autoclicker` (launches your local autoclicker app in the monitor, Accessibility guidance), or `permissions [accessibility|input|screen|all]`. TinyRecorder needs Accessibility + Input Monitoring inside the monitor, including for command-line playback (`automation run <file.tinyrec>`); `gclick` needs Accessibility there; `peek`/`record` need Screen Recording there. Do not grant these on the host account for monitor work. TinyRecorder's GUI allows only one running session at a time, so quit it on the host before launching the GUI in a monitor. `automation start` and `automation run` stop the automatic 1.9.0 download on monitors older than macOS 14; these commands report TinyRecorder GUI launch errors.
- **Ports:** macOS loopback is shared across accounts. Bind services on free ports (`4100–4999` or dynamic `0`) to avoid the host's `3000`/`5173`.
- **Viewer mechanics:** each boot runs `open -n -g -a "Screen Sharing" "vnc://ghostdesk<ID>@localhost:<TUNNEL_PORT>"` where `TUNNEL_PORT` is `5900 + ID` probing upward if busy. Multiple monitors stay connected independently. When a GhostDesk Screen Sharing viewer opens and the F9 helper has Accessibility, it selects **View → Adaptive Quality** automatically so the viewer uses the fastest quality (personal Screen Sharing sessions are unchanged).

## Web app rules

- `ghostdesk ui` serves the dashboard on `127.0.0.1:4780` (or `--port`), protected by the per-run token in `~/.ghostdesk_ui_token_<port>` (mode `600`).
- Do not read, print, copy or commit the token. Clicking cards is **read-only**; only explicit buttons run CLI actions. Monitor 0 actions are rejected with HTTP 403.
- Leave `view` / `hide` / `use` / `remove` / create decisions to the user; use `ghostdesk -m <ID> ...` in the terminal for actual work.
- The native `GhostDesk Sessions.app` shell is optional; `open -a "GhostDesk Sessions"` launches the same local UI.

## Never do

- Mutate Monitor 0, or touch another monitor's state folder except through GhostDesk commands.
- Bypass the RAM gate (no fake `--force`, no direct LaunchAgent loading to skip the check).
- Run `sysadminctl`, `dseditgroup`, `launchctl` or `vdisplay` directly against a monitor when a `ghostdesk` subcommand exists.
- Copy secrets or private `$HOME` files between monitors or into a monitor workspace without the user's explicit request.
