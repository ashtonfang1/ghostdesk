# GhostDesk

**A separate, zero-interference virtual second monitor and GUI workspace for macOS — controlled from your primary Terminal.**

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Platform: macOS](https://img.shields.io/badge/platform-macOS-black?logo=apple&logoColor=white)](#requirements)
[![Shell: Zsh](https://img.shields.io/badge/shell-Zsh-4e9a06?logo=gnu-bash&logoColor=white)](#quick-start)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

GhostDesk provisions an independent macOS Aqua desktop session with its own virtual monitor (`1920x1080`, `2560x1440`, `4K`, or custom HiDPI), dedicated mouse cursor, independent keyboard focus, separate clipboard, isolated browser profiles, and a multi-job process supervisor.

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
+------------------------------------------+     /Users/Shared/ghostdesk      +-----------------------------------------------+
|       Primary Physical Monitor (You)     | <==============================> |     GhostDesk Separate Monitor (Aqua GUI)     |
|                                          |  atomic IPC / workspace / jobs   |                                               |
|  - Disjoint display geometry (no bleed)  |                                  |  - Dedicated CGVirtualDisplay (1080p - 4K)    |
|  - Untouched cursor, focus & clipboard   |  Loopback Tunnel (5901 -> 5900)  |  - Own cursor, focus, clipboard & keychain    |
|  - `ghostdesk start|peek|record|exec`    | ===============================> |  - Concurrent jobs: dev servers, browsers,    |
|  - Zero windows when `ghostdesk hide`    |  Hidden / On-Demand Viewer Link  |    AI agents, UI macros, E2E pipelines        |
+------------------------------------------+                                  +-----------------------------------------------+
```

How it works:

1. **Separate macOS user + Aqua session.** `./install.sh` creates a dedicated macOS account (default `ghostdesk`) and a LaunchAgent that runs only inside that user's graphical (`Aqua`) session.
2. **Loopback viewer tunnel.** A passwordless `ed25519` SSH key forwards `127.0.0.1:5901 -> 5900`. Screen Sharing in **"Log in as yourself"** mode starts an off-console desktop that stays alive while your physical display stays dedicated to your primary user.
3. **Virtual monitor inside that session.** `src/vdisplay.m` compiles locally and creates a `CGVirtualDisplay` (1080p, 1440p, 4K, ultrawide, or custom HiDPI) inside the isolated session.
4. **Queue-based CLI bridge.** Every `ghostdesk` command writes a request file to `/Users/Shared/ghostdesk/queue/`. The isolated `runner.sh` daemon executes it and writes state, logs, screenshots, and videos back to `/Users/Shared/ghostdesk/`.
5. **Invisible by default.** `ghostdesk hide` hides the viewer window without minimizing it, while App Nap is disabled so GPU rendering stays at 60 FPS.

For a deeper dive, read [`docs/CONTEXT.md`](docs/CONTEXT.md).

---

## Features

- **Real isolated desktop:** separate cursor, keyboard focus, clipboard, keychain, Dock, and `Cmd+Tab` switcher.
- **Hot-swappable virtual monitor:** `ghostdesk resolution 1440p --hidpi`, `4k`, `ultrawide`, `2560x1440`, or any `WxH`.
- **Headless visual capture:** `ghostdesk peek` for PNG screenshots and `ghostdesk record 10` for `.mov` video, without touching your screen.
- **Multi-job supervisor:** run dev servers, headed browsers, AI agents, and UI macros at the same time (`--job <name>`), each with its own log, PID, and state.
- **Any macOS app:** `ghostdesk open-app "Google Chrome"` or `ghostdesk exec "<command>"` runs inside the isolated session.
- **Explicit bridges:** `push`, `pull`, `clip-set`, `clip-get`, and `env` move only what you choose across the user boundary.
- **Zero heavy dependencies:** pure Zsh, Python 3 examples, and one small Objective-C file compiled at install time. No Electron app, no daemon installer, no telemetry.

---

## Requirements

- macOS with **Remote Login** and **Screen Sharing** (both built into macOS; enabled once in System Settings).
- An admin password during `./install.sh` (to create the isolated macOS user and write shared files).
- **Xcode Command Line Tools** (optional, recommended): `xcode-select --install`. Needed to compile `src/vdisplay.m`; without it GhostDesk falls back to the session's built-in virtual display.
- Python 3 for the examples (macOS ships `/usr/bin/python3`; the Hackathon Autopilot example uses a venv).

---

## Quick Start

```bash
git clone https://github.com/ashtonfang1/ghostdesk.git ~/ghostdesk
cd ~/ghostdesk
./install.sh
source ~/.zshrc
```

`./install.sh` creates the isolated user, compiles `vdisplay`, installs the LaunchAgent and CLI, locks your primary home folder to `700`, and runs `ghostdesk doctor`.

### 1. Boot the Separate Monitor Once & Hide It

```bash
ghostdesk boot
```

1. When Screen Sharing prompts you on first run, sign in with the `ghostdesk` user created during `./install.sh`.
2. Select **Log in as yourself** (this creates the independent background monitor session instead of sharing your physical display).
3. Check **Remember this password in my keychain**.
4. Make the viewer completely invisible on your working desktop (zero windows, zero Dock-minimize throttling):

   ```bash
   ghostdesk hide
   ```

### 2. Drive Your Separate Monitor From Your Terminal

```bash
# Check display ID, resolution, active jobs, and isolation health:
ghostdesk status

# Hot-swap virtual monitor resolution (1080p, 1440p, 4k, ultrawide, or custom WxH):
ghostdesk resolution 1080p
ghostdesk resolution 2560x1440 --hidpi

# Capture a live PNG screenshot or a 10-second demo video headlessly:
ghostdesk peek --open
ghostdesk record 10 ~/Desktop/demo.mov --open

# Run multiple concurrent background jobs on the separate monitor:
ghostdesk start --job server "python3 -m http.server 4173 --directory /Users/Shared/ghostdesk/workspace"
ghostdesk start --job browser "/usr/bin/python3 /Users/Shared/ghostdesk/examples/headed_browser_demo.py"
ghostdesk jobs
ghostdesk logs --job browser --recent

# Push files or API keys cleanly into the separate monitor's workspace:
ghostdesk push ./my_app project_a
ghostdesk env set GITHUB_TOKEN=ghp_xxx
```

---

## Mandatory One-Time macOS Security Toggles

Apple prevents scripts from silently enabling sharing daemons or granting privacy permissions:

1. **Primary Working Profile (`System Settings -> General -> Sharing`):**
   - Turn **Remote Login** ON and **Screen Sharing** ON (ensure **Remote Management** is OFF).
2. **Isolated `ghostdesk` Profile (`System Settings -> Privacy & Security` via `ghostdesk view`):**
   - **Screen & System Audio Recording:** Add `/bin/zsh` (enables headless `ghostdesk peek` and `ghostdesk record`) plus any pixel-reading runtime (`python3`, `node`).
   - **Accessibility:** Add `/bin/zsh` plus any runtime that synthesizes clicks, keystrokes, or window control (`python3`, `node`, Playwright/Chromium helpers).

---

## Complete CLI Reference

| Command | Description |
| :--- | :--- |
| `ghostdesk boot [--hide]` | Starts loopback SSH tunnel, `caffeinate`, and connects the isolated monitor session (optionally auto-hiding the viewer). |
| `ghostdesk hide` / `ghostdesk view` | Makes the monitor viewer completely invisible (`Cmd+H` zero-clutter mode) or brings it on screen for live viewing/interaction. |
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
| `ghostdesk push <local_path> [dest_name]` | Copies a file or directory into `/Users/Shared/ghostdesk/workspace/` with cross-user permissions fixed automatically. |
| `ghostdesk pull <workspace_rel> [local_dest]` | Copies artifacts, built repos, screenshots, or recordings out of `/Users/Shared/ghostdesk/workspace/`. |
| `ghostdesk clip-set "<text>"` / `clip-get` | Reads or writes the separate monitor's isolated clipboard explicitly (never auto-shared with your main clipboard). |
| `ghostdesk env {list\|set\|unset\|import\|clear}` | Manages environment variables (`/Users/Shared/ghostdesk/worker.env`) injected into isolated jobs. |
| `ghostdesk status` / `ghostdesk doctor` | Displays live monitor & job status or runs full system/permission diagnostics. |
| `ghostdesk shutdown` | Stops all jobs, closes the viewer link, tears down the loopback tunnel, and stops `caffeinate`. |
| `ghostdesk version` / `ghostdesk help` | Prints the version or the built-in help text. |

---

## Security & Privacy Model

- **Separate user account.** Every job, browser, macro, or AI agent runs as the isolated `ghostdesk` user, not as you.
- **Locked home folder.** `./install.sh` sets your primary home folder to `chmod 700` so the isolated account cannot read your personal files. `./uninstall.sh` restores the previous mode.
- **One explicit shared folder.** Only `/Users/Shared/ghostdesk/workspace/` is exchanged between accounts, through `ghostdesk push` and `ghostdesk pull`.
- **Clipboard stays isolated.** The two sessions never share a pasteboard automatically. Use `ghostdesk clip-set` / `clip-get` when you want to move text.
- **Secrets only where you put them.** `ghostdesk env set KEY=VALUE` stores values in `/Users/Shared/ghostdesk/worker.env`, readable by both accounts so isolated jobs can use them. Store only the tokens those jobs need, and remove them with `ghostdesk env unset KEY` when done.
- **No telemetry.** GhostDesk makes no outbound connections of its own. Network traffic comes only from the apps and jobs you run.
- **Local-only tunnel.** The viewer bridge listens on `127.0.0.1:5901` and uses a dedicated SSH key (`~/.ssh/ghostdesk_tunnel`). Nothing is exposed to your LAN by GhostDesk.

For vulnerability reporting, see [`SECURITY.md`](SECURITY.md).

---

## Built-In Use Cases

1. **Autonomous End-to-End Web & Hackathon Pipelines (`examples/hackathon_autopilot/`):**
   Discover/apply to portals in a persistent headed browser, scaffold & build a project on a collision-free localhost port, record a live `1920x1080` `.mov` demo video + screenshots on the separate monitor, push to GitHub, and submit forms/uploads — all while you use your Mac normally.
2. **Computer-Use AI Agents & Headed Browser Automation:**
   Give Playwright, Puppeteer, Selenium, Browser-Use, or desktop-controlling AI agents a real headed Chrome/Safari session and dedicated cursor sandboxed away from your personal home folder.
3. **Continuous GUI Macros & Always-On Desktop Apps:**
   Run applications or macros that require continuous foreground window focus, real mouse/keyboard events, and uncompressed 60 FPS rendering with App Nap disabled.
4. **Parallel E2E Desktop & Web UI Testing:**
   Run Electron, Tauri, Xcode UI, or Cypress/Playwright headed test suites alongside local dev servers (`--job server` + `--job tests`) without flashing windows across your coding workspace.

---

## Documentation & Examples

- [`docs/CLI_INSTRUCTIONS.md`](docs/CLI_INSTRUCTIONS.md) — step-by-step installation, multi-job recipes, video recording, browser persistence, troubleshooting, and uninstall.
- [`docs/CONTEXT.md`](docs/CONTEXT.md) — architectural deep dive: macOS `WindowServer` session boundaries, `CGVirtualDisplay`, permission isolation, App Nap suppression, and IPC design.
- [`AGENTS.md`](AGENTS.md) — operational guide for AI CLI coding agents (Claude Code, Gemini CLI, Codex CLI, Cursor, Aider).
- [`examples/hackathon_autopilot/`](examples/hackathon_autopilot/README.md) — end-to-end autonomous hackathon apply, project scaffold/build, virtual-monitor demo video capture, and submission pipeline.
- [`examples/headed_browser_demo.py`](examples/headed_browser_demo.py), [`examples/heartbeat_worker.py`](examples/heartbeat_worker.py), [`examples/isolated_gui_agent.py`](examples/isolated_gui_agent.py) — small starting points for browser, worker, and GUI automation jobs.

---

## Troubleshooting

| Symptom | Fix |
| :--- | :--- |
| `ghostdesk boot` cannot connect | Turn **Remote Login** and **Screen Sharing** ON. Run `ghostdesk doctor` and check that `~/.ssh/ghostdesk_tunnel` exists. |
| `Separate monitor session is offline` | Run `ghostdesk boot`, sign in as the isolated user, and choose **Log in as yourself**. Check `/Users/Shared/ghostdesk/runner.log`. |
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

This stops jobs, removes the LaunchAgent, the loopback tunnel key, the `ghostdesk` CLI, and `/Users/Shared/ghostdesk`, and restores your home folder permissions. The isolated macOS user is kept so no data inside its home folder is lost; delete it in `System Settings -> Users & Groups` if you no longer need it.

---

## Contributing

Issues and pull requests are welcome. Read [`CONTRIBUTING.md`](CONTRIBUTING.md) first. If GhostDesk saves you from a stolen cursor or a window that jumps to another display, a star helps other Mac developers find it.

## License

MIT — see [`LICENSE`](LICENSE).
