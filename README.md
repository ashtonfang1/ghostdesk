# GhostDesk

**A separate, zero-interference virtual second monitor and GUI workspace for macOS — controlled from your primary Terminal.**

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Platform: macOS](https://img.shields.io/badge/platform-macOS-black?logo=apple&logoColor=white)](#requirements)
[![Shell: Zsh](https://img.shields.io/badge/shell-Zsh-4e9a06?logo=gnu-bash&logoColor=white)](#quick-start)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

GhostDesk provisions independent macOS Aqua desktop sessions — each with its own virtual monitor (`1920x1080`, `2560x1440`, `4K`, or custom HiDPI), dedicated mouse cursor, independent keyboard focus, separate clipboard, isolated browser profiles, and a multi-job process supervisor.

By default it sets up **two isolated sessions**: Session 1 `general` (**Whatever**) and Session 2 `hackathontools` (**Hackathon Tools**, with your `ashtonfang1/hackathontools` repository cloned into the Session 2 workspace). A local **GhostDesk Sessions** app lets you preview both sessions and switch between them without touching a running session until you explicitly press a button.

## Why GhostDesk?

- **Unlike `DeskPad`, `BetterDisplay`, or `Yomado`:** GhostDesk does not extend your active desktop. Your mouse never slips off-screen, windows never reflow on your monitor, and background clicks never hijack your cursor.
- **Unlike `SpaceO` or `Cua Driver`:** GhostDesk runs inside a separate macOS `WindowServer` user session. Electron apps (VS Code, Cursor), 3D apps, modal popups, and raw `CGEvent`/`PyAutoGUI` macros work with full compatibility without ever touching your personal `~/` files or stealing focus.
- **Unlike `SandVault`:** You get a real, hardware-accelerated `1080p`–`4K` GUI monitor with live `peek`, `view`, `hide`, and `record` commands — not only a headless terminal.
- **Unlike `Tart` or `UTM` VMs:** No 25–50 GB VM disk images, no anti-VM blocks, native Metal speed, and no Apple 2-VM license cap because GhostDesk is a lightweight user session, not a virtual machine.

Unlike an HDMI dummy plug or a same-session virtual display, **GhostDesk is not stitched to the edge of your main screen**:

- Your physical mouse **can never slip off the edge** of your monitor onto it.
- Windows and alerts **never randomly spawn off-screen**.
- Automated clicks, typing, window switching, and full-screen apps **never steal focus** from your active work.
- Background apps **never clutter** your `Cmd + Tab` switcher, Mission Control, Dock, or clipboard.

---

## Comparison: Why GhostDesk Acts Like a Separate Computer's Monitor

| Capability | Same-session virtual display (Dummy plug / DeskPad / BetterDisplay / Yomado) | Same-session agent driver (SpaceO / Cua Driver) | Full desktop VM (Tart / UTM / Parallels) | **GhostDesk** |
| :--- | :--- | :--- | :--- | :--- |
| **Separate `WindowServer` / Aqua session** | No | No | Yes (guest OS) | **Yes (100% detached session)** |
| **Your cursor, keyboard focus & clipboard stay yours** | No (hijacks your cursor/focus) | Partial (apps can still steal focus) | Yes | **Yes** |
| **Runs any app unmodified (Electron, 3D apps, popups)** | Yes, but steals cursor and focus | Partial (blocks some Electron apps; 3D apps need real focus) | No for anti-VM apps | **Yes** |
| **Isolated from personal files & credentials** | No (same login session) | No (runs as your user) | Yes | **Yes (separate macOS user; home folder locked to `700`)** |
| **Separate Chrome/Safari profiles & logins** | No (collides with open browser) | No | Yes | **Yes** |
| **Separate `Cmd+Tab`, Dock & clipboard** | No | No | Yes | **Yes (with explicit CLI bridge)** |
| **Disk & RAM overhead** | Very low | Low | 25–50 GB disk + 4–8 GB RAM | **~0 MB extra disk (shares `/Applications`)** |
| **Native macOS Metal / hardware performance** | Yes | Yes | Reduced / virtualized | **Yes (native shared macOS kernel)** |
| **Headless PNG screenshot & video recording** | Captures main session only | Headless browser only | Requires guest tools | **Built-in (`peek` & `record`)** |
| **Multi-job CLI supervisor + env forwarding** | No | No | Manual SSH setup | **Built-in (`start --job`, `env`)** |
| **Auditable source, zero telemetry** | Mixed / proprietary | Open source | Open source | **Yes (Zsh, Python, one small `.m` file)** |

---

## Architecture

```text
+------------------------------------------+  /Users/Shared/ghostdesk/sessions +-----------------------------------------------+
|       Primary Physical Monitor (You)     | <==============================> |   GhostDesk Separate Sessions (Aqua GUI)      |
|                                          |  atomic IPC / workspace / jobs   |  Session 1: general / Session 2: hackathontools|
|  - Disjoint display geometry (no bleed)  |                                  |  - Dedicated CGVirtualDisplay (1080p - 4K)    |
|  - Untouched cursor, focus & clipboard   | Loopback Tunnel 5901 / 5902      |  - Own cursor, focus, clipboard & keychain    |
|  - `ghostdesk start|peek|record|exec`    | ===============================> |  - Concurrent jobs: dev servers, browsers,    |
|  - Zero windows when `ghostdesk hide`    |  Hidden / On-Demand Viewer Link  |    AI agents, UI macros, E2E pipelines        |
+------------------------------------------+                                  +-----------------------------------------------+
```

How it works:

1. **Separate macOS users + Aqua sessions.** `./install.sh` creates one dedicated macOS account per session (default `ghostdesk` for Session 1 and `ghostdesk2` for Session 2) and a LaunchAgent that runs only inside each user's graphical (`Aqua`) session.
2. **Loopback viewer tunnels.** A passwordless `ed25519` SSH key forwards `127.0.0.1:5901 -> 5900` for Session 1 and `127.0.0.1:5902 -> 5900` for Session 2. Screen Sharing in **"Log in as yourself"** mode starts an off-console desktop that stays alive while your physical display stays dedicated to your primary user.
3. **Virtual monitor inside each session.** `src/vdisplay.m` compiles locally and creates a `CGVirtualDisplay` (1080p, 1440p, 4K, ultrawide, or custom HiDPI) inside each isolated session.
4. **Queue-based CLI bridge.** Every `ghostdesk --session <name>` command writes a request file to `/Users/Shared/ghostdesk/sessions/<name>/queue/`. The isolated `runner.sh <name>` daemon executes it and writes state, logs, screenshots, and videos back to that session's folder.
5. **Invisible by default.** `ghostdesk hide` hides the viewer window without minimizing it, while App Nap is disabled so GPU rendering stays at 60 FPS. Use `ghostdesk boot-all` and `ghostdesk shutdown-all` to drive both sessions together.

### Session Switcher App & Safe Switching

- **Zero-impact browsing.** `GhostDesk Sessions.app` (installed to `~/Applications`) shows both sessions as big picture cards with live read-only previews taken by `ghostdesk --session <name> peek`. Selecting a card only changes the app window — nothing is typed, clicked, stopped, or started in either session.
- **Explicit actions only.** A session is touched only when you press **Open screen** (opens the real Screen Sharing viewer for that session), **Hide screens**, or **Make default**. Closing the app leaves both sessions running.
- **Local and token-protected.** The UI server (`ui/session_ui_server.py`, Python 3 standard library only) listens on `127.0.0.1:4780` and requires a per-run token for the dashboard, status, previews, and button actions. The token lives in a `0600` file in your home folder (`~/.ghostdesk_ui_token_<port>`). Previews pause when the window is hidden or closed; the selected session refreshes about every 2 seconds and the other about every 6 seconds.

For a deeper dive, read [`docs/CONTEXT.md`](docs/CONTEXT.md) and [`docs/SESSIONS.md`](docs/SESSIONS.md).

---

## Features

- **Two isolated sessions by default:** Session 1 `general` (Whatever) and Session 2 `hackathontools` (Hackathon Tools), each with its own macOS user, virtual monitor, viewer port, clipboard, and workspace.
- **Session Switcher app:** `GhostDesk Sessions.app` (native WKWebView window, with a browser fallback) for read-only previews and safe switching between sessions.
- **Real isolated desktop:** separate cursor, keyboard focus, clipboard, keychain, Dock, and `Cmd+Tab` switcher.
- **Hot-swappable virtual monitor:** `ghostdesk resolution 1440p --hidpi`, `4k`, `ultrawide`, `2560x1440`, or any `WxH`.
- **Headless visual capture:** `ghostdesk peek` for PNG screenshots and `ghostdesk record 10` for `.mov` video, without touching your screen.
- **Multi-job supervisor:** run dev servers, headed browsers, AI agents, and UI macros at the same time (`--job <name>`), each with its own log, PID, and state.
- **Any macOS app:** `ghostdesk open-app "Google Chrome"` or `ghostdesk exec "<command>"` runs inside the isolated session.
- **Explicit bridges:** `push`, `pull`, `clip-set`, `clip-get`, and `env` move only what you choose across the user boundary.
- **Zero heavy dependencies:** pure Zsh, Python 3 standard library (examples and Sessions UI), and small Objective-C files compiled at install time. No Electron app, no daemon installer, no telemetry.

---

## Requirements

- macOS with **Remote Login** and **Screen Sharing** (both built into macOS; enabled once in System Settings).
- An admin password during `./install.sh` (to create the two isolated macOS users — default `ghostdesk` and `ghostdesk2` — and write shared files).
- **Xcode Command Line Tools** (optional, recommended): `xcode-select --install`. Needed to compile `src/vdisplay.m`; without it GhostDesk falls back to the session's built-in virtual display.
- Python 3 for the Session Switcher UI (standard library only) and the examples (macOS ships `/usr/bin/python3`; the Hackathon Autopilot example uses a venv).

---

## Quick Start

```bash
git clone https://github.com/ashtonfang1/ghostdesk.git ~/ghostdesk
cd ~/ghostdesk
./install.sh
source ~/.zshrc
```

`./install.sh` creates both isolated users (`ghostdesk` and `ghostdesk2`), configures Session 1 `general` and Session 2 `hackathontools` (cloning `ashtonfang1/hackathontools` into the Session 2 workspace), compiles `vdisplay`, builds `~/Applications/GhostDesk Sessions.app`, installs the LaunchAgents and CLI, locks your primary home folder to `700`, and runs `ghostdesk doctor`. Prefer your own account names? Use `./install.sh --user <name1> --user2 <name2>`; already have a local `hackathontools` folder? Pass `--hackathontools <path>` to copy it into Session 2 instead of cloning GitHub; use `--single-session` to skip Session 2.

### 1. Boot Both Sessions Once & Hide Them

```bash
ghostdesk boot-all        # or: ghostdesk --session general boot && ghostdesk --session hackathontools boot
```

1. When Screen Sharing prompts you on first run, sign in as the isolated user for that session (`ghostdesk` for Session 1, `ghostdesk2` for Session 2).
2. Select **Log in as yourself** (this creates the independent background monitor session instead of sharing your physical display).
3. Check **Remember this password in my keychain**.
4. Make the viewer completely invisible on your working desktop (zero windows, zero Dock-minimize throttling):

   ```bash
   ghostdesk hide
   ```

### 2. Drive Your Separate Monitor From Your Terminal

```bash
# List sessions and set which one new commands use by default:
ghostdesk sessions
ghostdesk use hackathontools        # or: ghostdesk --session hackathontools <command>

# Check display ID, resolution, active jobs, and isolation health:
ghostdesk --session general status

# Hot-swap virtual monitor resolution (1080p, 1440p, 4k, ultrawide, or custom WxH):
ghostdesk resolution 1080p
ghostdesk resolution 2560x1440 --hidpi

# Capture a live PNG screenshot or a 10-second demo video headlessly:
ghostdesk peek --open
ghostdesk record 10 ~/Desktop/demo.mov --open

# Run multiple concurrent background jobs on the separate monitor:
ghostdesk --session general start --job server "python3 -m http.server 4173 --directory /Users/Shared/ghostdesk/sessions/general/workspace"
ghostdesk --session general start --job browser "/usr/bin/python3 /Users/Shared/ghostdesk/examples/headed_browser_demo.py"
ghostdesk --session general jobs
ghostdesk --session general logs --job browser --recent

# Session 2 (hackathontools) has the repo cloned and a devlogs job ready:
ghostdesk --session hackathontools start --job devlogs

# Push files or API keys cleanly into the active session's workspace:
ghostdesk push ./my_app project_a
ghostdesk env set GITHUB_TOKEN=ghp_xxx
```

### 3. Open the Session Switcher App

```bash
open -a "GhostDesk Sessions"      # or: ghostdesk ui
```

The app previews both sessions with big read-only picture cards and lets you switch cards freely. Nothing in a running session changes until you press **Open screen**, **Hide screens**, or **Make default**. Closing the app leaves both sessions running. See [`docs/SESSIONS.md`](docs/SESSIONS.md).

---

## Two Sessions Out of the Box

| # | Session | Label | macOS user (default) | Viewer port | Workspace |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `general` | Whatever | `ghostdesk` | `5901` | `/Users/Shared/ghostdesk/sessions/general/workspace` |
| 2 | `hackathontools` | Hackathon Tools | `ghostdesk2` | `5902` | `/Users/Shared/ghostdesk/sessions/hackathontools/workspace` |

- Every session has its own macOS user, virtual monitor, clipboard, Dock, job list, viewer tunnel, and workspace. Each session folder is private to you and that session's user (mode `700` plus an ACL), so Session 2 cannot enter or read Session 1's files or clipboard. If macOS refuses the ACL, the installer prints a note and falls back to shared folder permissions.
- Session 2's workspace includes `hackathontools` cloned from `https://github.com/ashtonfang1/hackathontools.git` (with `.env.example` copied to `.env` when present) and a preconfigured `devlogs` job. Have a local copy? Run `./install.sh --hackathontools /path/to/hackathontools` to copy it into Session 2 instead (your original stays untouched).
- Run any command against a specific session with `ghostdesk --session <name> <command>`. Without it, GhostDesk uses `GHOSTDESK_SESSION`, then `default_session` (initially `general`). Change the default with `ghostdesk use <name>`.

---

## Mandatory One-Time macOS Security Toggles

Apple prevents scripts from silently enabling sharing daemons or granting privacy permissions:

1. **Primary Working Profile (`System Settings -> General -> Sharing`):**
   - Turn **Remote Login** ON and **Screen Sharing** ON (ensure **Remote Management** is OFF).
2. **Isolated Profiles (`ghostdesk` for Session 1 and `ghostdesk2` for Session 2):**
   Sign into each session once (`ghostdesk view` or `ghostdesk --session hackathontools view`) and open `System Settings -> Privacy & Security` inside that session:
   - **Screen & System Audio Recording:** Add `/bin/zsh` (enables headless `ghostdesk peek` and `ghostdesk record`) plus any pixel-reading runtime (`python3`, `node`).
   - **Accessibility:** Add `/bin/zsh` plus any runtime that synthesizes clicks, keystrokes, or window control (`python3`, `node`, Playwright/Chromium helpers).
   Do this in **both** sessions; otherwise previews or automation fail in the unconfigured session.

---

## Complete CLI Reference

| Command | Description |
| :--- | :--- |
| `ghostdesk [--session <name>] <command>` | Runs any command against a session (`general` or `hackathontools`). Without `--session`, uses `GHOSTDESK_SESSION`, then `default_session`. |
| `ghostdesk sessions` | Lists every isolated session with its macOS user, viewer port, and online state. |
| `ghostdesk use <name>` | Sets the default session for terminal commands. Does not touch running sessions. |
| `ghostdesk ui [--port 4780] [--no-open]` | Serves the local Session Switcher dashboard (same UI as `GhostDesk Sessions.app`). |
| `ghostdesk boot-all [--hide]` | Boots every session in sequence, optionally hiding each viewer. |
| `ghostdesk shutdown-all` | Stops every session's jobs, tunnels, and sleep guards, then quits Screen Sharing. |
| `ghostdesk boot [--hide]` | Starts this session's loopback SSH tunnel, `caffeinate`, and connects its isolated monitor (optionally auto-hiding the viewer). |
| `ghostdesk hide` / `ghostdesk view` | Makes the monitor viewer completely invisible (`Cmd+H` zero-clutter mode) or brings the selected session's viewer on screen for live viewing/interaction. |
| `ghostdesk peek [--open] [out.png]` | Captures an instant headless PNG screenshot from inside the separate monitor without touching your focus. |
| `ghostdesk record [sec] [--open] [out.mov]` | Records a headless `.mov` video of the separate monitor for `<sec>` seconds (default `10`). |
| `ghostdesk resolution [WxH\|preset] [--hidpi]` | Displays or dynamically changes the isolated virtual monitor size (`1080p`, `1440p`, `4k`, `ultrawide`, or `WxH`). |
| `ghostdesk open-app "<App>" [args...]` | Launches any macOS GUI app (e.g. `"Google Chrome"`, `"Safari"`, `"Terminal"`) onto the separate monitor. |
| `ghostdesk exec "<command>"` | Executes a synchronous command inside the separate monitor's Aqua GUI context and returns stdout/exit code. Waits up to 10 minutes; the runner keeps serving other commands while it runs. |
| `ghostdesk set-cmd [--job <name>] "<cmd>"` | Configures the command for the default workload or a named job. |
| `ghostdesk start [--job <name>] ["<cmd>"]` | Starts a continuous job on the separate monitor (optionally setting its command inline). |
| `ghostdesk stop [--job <name>\|--all]` | Gracefully stops a specific job (`default` if omitted) or `--all` jobs without closing open GUI apps. |
| `ghostdesk restart [--job <name>]` | Restarts a running job cleanly. |
| `ghostdesk jobs` | Lists all configured and running jobs on the separate monitor with PIDs and commands. |
| `ghostdesk logs [--job <name>] [--recent\|--clear]` | Streams live `stdout`/`stderr` for a job (`Ctrl+C` exits log view without stopping the job). |
| `ghostdesk push <local_path> [dest_name]` | Copies a file or directory into `/Users/Shared/ghostdesk/sessions/<name>/workspace/` with cross-user permissions fixed automatically. |
| `ghostdesk pull <workspace_rel> [local_dest]` | Copies artifacts, built repos, screenshots, or recordings out of `/Users/Shared/ghostdesk/sessions/<name>/workspace/`. |
| `ghostdesk clip-set "<text>"` / `clip-get` | Reads or writes the separate monitor's isolated clipboard explicitly (never auto-shared with your main clipboard). |
| `ghostdesk env {list\|set\|unset\|import\|clear}` | Manages environment variables (`/Users/Shared/ghostdesk/sessions/<name>/worker.env`) injected into that session's isolated jobs. |
| `ghostdesk status [--json]` / `ghostdesk doctor` | Displays live session, monitor, viewer, tunnel & job status (add `--json` for scripts) or runs full system/permission diagnostics. |
| `ghostdesk shutdown` | Stops this session's jobs, tears down its loopback tunnel, and stops its `caffeinate`. Other sessions keep running. |
| `ghostdesk version` / `ghostdesk help` | Prints the version or the built-in help text. |

---

## Security & Privacy Model

- **Separate user accounts.** Every job, browser, macro, or AI agent runs as the isolated macOS user for its session (`ghostdesk` or `ghostdesk2`), not as you.
- **Two isolated sessions.** Each session has its own macOS user, home folder, clipboard, keychain, virtual display, tunnel, and workspace. Session folders are mode `700` with an ACL for only that session's user and you (the installer warns if it has to fall back to shared permissions), so Session 2 cannot read Session 1's files or clipboard.
- **Locked home folder.** `./install.sh` sets your primary home folder to `chmod 700` so the isolated accounts cannot read your personal files. `./uninstall.sh` restores the previous mode.
- **Explicit shared folders.** Files cross only through each session's workspace (`/Users/Shared/ghostdesk/sessions/<name>/workspace/`) using `ghostdesk push` and `ghostdesk pull`.
- **Clipboard stays isolated.** Sessions never share a pasteboard automatically. Use `ghostdesk --session <name> clip-set` / `clip-get` when you want to move text.
- **Secrets only where you put them.** `ghostdesk env set KEY=VALUE` stores values in that session's `worker.env`, readable by the host and that session's user so isolated jobs can use them. Store only the tokens those jobs need, and remove them with `ghostdesk env unset KEY` when done. `hackathontools/.env` in Session 2 is created empty from `.env.example`; you add keys yourself.
- **Read-only session UI.** The Session Switcher server listens on `127.0.0.1` only and requires a per-run token (stored in a `0600` file in your home folder) for the dashboard, status, previews, and button actions. It serves a self-only Content Security Policy and only runs fixed `ghostdesk` subcommands. Browsing and switching cards never change a running session.
- **No telemetry.** GhostDesk makes no outbound connections of its own. Network traffic comes only from the apps and jobs you run.
- **Local-only tunnels.** The viewer bridges listen on `127.0.0.1:5901` and `127.0.0.1:5902` and use a dedicated SSH key (`~/.ssh/ghostdesk_tunnel`). Nothing is exposed to your LAN by GhostDesk.

For vulnerability reporting, see [`SECURITY.md`](SECURITY.md).

---

## Built-In Use Cases

1. **Hackathon Tools session (`hackathontools`):**
   Session 2 comes with `ashtonfang1/hackathontools` cloned into its workspace and a preconfigured `devlogs` job (`ghostdesk --session hackathontools start --job devlogs`). Run hackathon scrapers, devlog server, video pipeline, and submissions in their own isolated desktop while Session 1 (`general`) stays open for everything else.
2. **Autonomous End-to-End Web & Hackathon Pipelines (`examples/hackathon_autopilot/`):**
   Discover/apply to portals in a persistent headed browser, scaffold & build a project on a collision-free localhost port, record a live `1920x1080` `.mov` demo video + screenshots on the separate monitor, push to GitHub, and submit forms/uploads — all while you use your Mac normally.
3. **Computer-Use AI Agents & Headed Browser Automation:**
   Give Playwright, Puppeteer, Selenium, Browser-Use, or desktop-controlling AI agents a real headed Chrome/Safari session and dedicated cursor sandboxed away from your personal home folder.
4. **Continuous GUI Macros & Always-On Desktop Apps:**
   Run applications or macros that require continuous foreground window focus, real mouse/keyboard events, and uncompressed 60 FPS rendering with App Nap disabled.
5. **Parallel E2E Desktop & Web UI Testing:**
   Run Electron, Tauri, Xcode UI, or Cypress/Playwright headed test suites alongside local dev servers (`--job server` + `--job tests`) without flashing windows across your coding workspace.

---

## Documentation & Examples

- [`docs/SESSIONS.md`](docs/SESSIONS.md) — the two default sessions, `hackathontools` setup, the Session Switcher app, safe switching rules, and session troubleshooting.
- [`docs/CLI_INSTRUCTIONS.md`](docs/CLI_INSTRUCTIONS.md) — step-by-step installation, session commands, multi-job recipes, video recording, browser persistence, troubleshooting, and uninstall.
- [`docs/CONTEXT.md`](docs/CONTEXT.md) — architectural deep dive: macOS `WindowServer` session boundaries, `CGVirtualDisplay`, permission isolation, App Nap suppression, and IPC design.
- [`AGENTS.md`](AGENTS.md) — operational guide for AI CLI coding agents (Claude Code, Gemini CLI, Codex CLI, Cursor, Aider).
- [`examples/hackathon_autopilot/`](examples/hackathon_autopilot/README.md) — end-to-end autonomous hackathon apply, project scaffold/build, virtual-monitor demo video capture, and submission pipeline.
- [`examples/headed_browser_demo.py`](examples/headed_browser_demo.py), [`examples/heartbeat_worker.py`](examples/heartbeat_worker.py), [`examples/isolated_gui_agent.py`](examples/isolated_gui_agent.py) — small starting points for browser, worker, and GUI automation jobs.

---

## Troubleshooting

| Symptom | Fix |
| :--- | :--- |
| `ghostdesk boot` cannot connect | Turn **Remote Login** and **Screen Sharing** ON. Run `ghostdesk doctor` and check that `~/.ssh/ghostdesk_tunnel` exists. |
| `Separate monitor session is offline` | Run `ghostdesk --session <name> boot`, sign in as that session's isolated user, and choose **Log in as yourself**. Check `/Users/Shared/ghostdesk/sessions/<name>/runner.log`. |
| `Unknown session '<name>'` | Run `ghostdesk sessions`. Re-run `./install.sh` to create Session 1 (`general`) and Session 2 (`hackathontools`). |
| Session Switcher card is Offline or has no preview | Boot that session (`ghostdesk --session <name> boot`), then check `ghostdesk --session <name> status`. |
| GhostDesk Sessions app is blank or not reachable | Run `ghostdesk ui --no-open` in Terminal to see Python errors. Install Python 3 / Xcode Command Line Tools and re-run `./install.sh` to rebuild the app. |
| `hackathontools` is missing from Session 2 | Check network access and re-run `./install.sh`, or clone `https://github.com/ashtonfang1/hackathontools.git` into `/Users/Shared/ghostdesk/sessions/hackathontools/workspace/hackathontools`. |
| `peek` or `record` fails | Inside the isolated session (`ghostdesk view`), grant **Screen & System Audio Recording** to `/bin/zsh`. |
| `hide` / `view` does nothing | On your primary account, allow your terminal to control **System Events** in `System Settings -> Privacy & Security -> Automation` (and Accessibility if asked). |
| A dev server port is already in use | Your primary and isolated sessions share `127.0.0.1`. Use ports `4100–4999` or a dynamic port inside GhostDesk. |
| `vdisplay` is not compiled | Install Xcode Command Line Tools (`xcode-select --install`) and re-run `./install.sh`. GhostDesk also works with the built-in fallback display. |
| Job exits immediately | Run `ghostdesk logs --job <name> --recent` to see its output. |

More detail is in [`docs/CLI_INSTRUCTIONS.md`](docs/CLI_INSTRUCTIONS.md).

---

## Uninstall

```bash
cd ~/ghostdesk
./uninstall.sh
```

This stops every session, removes all runner LaunchAgents, the `GhostDesk Sessions.app`, the loopback tunnel key, the `ghostdesk` CLI, and `/Users/Shared/ghostdesk`, and restores your home folder permissions. The isolated macOS users (`ghostdesk`, `ghostdesk2`) are kept so no data inside their home folders is lost; delete them in `System Settings -> Users & Groups` if you no longer need them.

---

## Contributing

Issues and pull requests are welcome. Read [`CONTRIBUTING.md`](CONTRIBUTING.md) first. If GhostDesk saves you from a stolen cursor or a window that jumps to another display, a star helps other Mac developers find it.

## License

MIT — see [`LICENSE`](LICENSE).
