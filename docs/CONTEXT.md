# GhostDesk: Architectural Context & Full Second-Monitor Isolation

This document details why standard virtual monitor tools on macOS still interfere with your primary workspace, and how GhostDesk creates a **genuinely separate second monitor and desktop environment** capable of running multi-process browser, coding, demo-recording, and GUI automation pipelines autonomously.

---

## 1. Why Same-Session Virtual Monitors Interfere With Your Work

Tools that instantiate `CGVirtualDisplay` inside your active login session (DeskPad, BetterDisplay) or physical HDMI dummy plugs attach a second monitor to your **current `WindowServer` session**:

1. **Continuous Screen Edges (Cursor Bleed & Lost Windows):**
   macOS places every display in your login session onto one shared 2D coordinate grid. Your mouse cursor crosses over into the hidden monitor when moving near screen edges, and new windows or system dialogs frequently open on the unseen display.
2. **Single Cursor & Single Keyboard Focus:**
   A single macOS Aqua session has exactly one HID pointer and one key-focused window. Any automation that clicks, drags, types, or activates a window steals focus from your IDE, terminal, or browser.
3. **Browser Profile Collisions:**
   Launching Chrome or Safari for automation inside your primary account collides with your already-open browser process, merges windows into your active `Cmd + Tab` switcher, or locks the user profile SQLite database.
4. **Shared Clipboard & Zero Filesystem Sandboxing:**
   Copy/paste operations inside an agent overwrite your personal clipboard, and scripts have unrestricted access to your private `~/Documents` and credentials.

---

## 2. How GhostDesk Achieves Complete Second-Monitor Separation

GhostDesk combines macOS's concurrent multi-user Aqua architecture with an in-session `CGVirtualDisplay` monitor and an atomic multi-job CLI bridge:

### A. Disjoint `WindowServer` Sessions & Virtual Framebuffers (`127.0.0.1:5901 -> 5900`, `5902 -> 5900`)
macOS supports concurrent graphical Aqua sessions across separate local user accounts. GhostDesk creates two by default: Session 1 `general` (user `ghostdesk`, port `5901`) and Session 2 `hackathontools` (user `ghostdesk2`, port `5902`). By tunneling each loopback port over a passwordless `ed25519` SSH key and connecting in **"Log in as yourself"** mode, macOS keeps an off-console GPU-backed desktop active for each isolated account while your physical display remains 100% dedicated to your primary user. Each session has its own LaunchAgent (`com.ghostdesk.runner.general`, `com.ghostdesk.runner.hackathontools`) running `runner.sh <session>`, its own queue, jobs, workspace, display state, and environment file under `/Users/Shared/ghostdesk/sessions/<name>/`.

### B. Dedicated In-Session `CGVirtualDisplay` (`src/vdisplay.m`)
Inside `ghostdesk`'s Aqua session, `runner.sh` launches `vdisplay`, an Objective-C binary that provisions a configurable virtual monitor (`1920x1080`, `2560x1440`, `3840x2160`, `3440x1440`, optional HiDPI) via dynamic Objective-C runtime lookup (`NSClassFromString`).
- Running `vdisplay --info` in your primary session vs `ghostdesk exec "/Users/Shared/ghostdesk/bin/vdisplay --info"` confirms completely disjoint `CGDirectDisplayID` spaces: zero shared edges, zero cursor bleed.
- Hot-swapping resolutions via `ghostdesk resolution 1440p` resizes the isolated monitor without flickering your physical screen.

### C. Invisible Operation, Headless Snapshots & Video Capture
- **`ghostdesk hide` + `NSAppSleepDisabled`:** Hides the viewer application process (`visible = false`) rather than minimizing to the Dock, while disabling App Nap and the screensaver inside the isolated session so WebGL/Metal apps, local dev previews, and UI macros render at full 60 FPS with zero windows on your desktop.
- **`ghostdesk peek` & `ghostdesk record`:** Triggers `/usr/sbin/screencapture -x` (PNG) or `/usr/sbin/screencapture -x -V <sec>` (`.mov` video) *inside* the isolated Aqua session—ideal for capturing live hackathon product demo videos and visual agent checkpoints headlessly.

### D. Unix Permission Boundary
Every job, browser, and agent runs as the isolated macOS user for its session (`ghostdesk` or `ghostdesk2`), never as your primary login. `install.sh` locks your primary home folder to `chmod 700` (and `uninstall.sh` restores the mode recorded in `install_meta.env`), so the isolated accounts cannot read your personal files. Each session folder (`/Users/Shared/ghostdesk/sessions/<name>/`) is owned by you, mode `700`, with an inheritable ACL granting access only to that session's user (plus you). The two sessions therefore cannot read each other's jobs, logs, env, workspace, or clipboard. If macOS refuses the ACL, the installer prints a note and falls back to shared folder permissions so the session still works. Files cross into a session's workspace only through `ghostdesk push` and `ghostdesk pull`. The isolated accounts are standard users, not admins.

### E. Multi-Job Aqua Supervisor, Env Forwarding & Explicit Bridges
Real-world workflows (such as building, serving, testing, recording, and submitting a full-stack hackathon project) require multiple concurrent processes inside the separate monitor:
- **Queue-based IPC (`/Users/Shared/ghostdesk/sessions/<name>/queue/*.req`):** Every CLI call atomically writes a unique `.req` file consumed in order by that session's `runner.sh`, preventing race conditions when launching concurrent jobs (`--job server`, `--job agent`, `--job macro`).
- **Environment Injection (`worker.env`):** macOS `LaunchAgent` daemons do not inherit your primary shell's exported tokens. `ghostdesk env` manages the active session's `worker.env`, automatically sourced into every job and `exec` subshell.
- **Explicit File & Clipboard Bridges (`push`/`pull`, `clip-set`/`clip-get`):** Files and clipboards stay isolated by default, with explicit one-line CLI commands when you choose to transfer assets across the boundary.

---

### F. Read-Only Session Switcher UI
`ui/session_ui_server.py` (Python 3 standard library only) serves the dashboard on `127.0.0.1:4780`; `src/sessionui.m` wraps it in a native `WKWebView` app (`~/Applications/GhostDesk Sessions.app`), with a browser launcher fallback when no compiler is available. The server writes a per-run access token to `~/.ghostdesk_ui_token_<port>` (mode `600`); the dashboard page, `/api/sessions`, preview images, and `POST` actions all require that token, so other local accounts cannot read session status/previews or trigger actions. The app and `ghostdesk ui` open the private `?token=...` link. The dashboard lists sessions from `/Users/Shared/ghostdesk/sessions/*/session.env`, reads status through `ghostdesk --session <name> status --json`, and builds previews only with `ghostdesk --session <name> peek` (request-scoped files, so UI previews never collide with a manual `ghostdesk peek`). Previews refresh only while a visible dashboard window is polling `/api/sessions`: the selected session every ~2 seconds, the other session every ~6 seconds, and polling pauses while the tab/window is hidden. Clicking cards is local UI state only; the three buttons map to fixed CLI subcommands (`view`, `hide`, `use`) and the server never runs arbitrary shell commands or changes a session while browsing. The interface is picture-first: large live-preview cards with avatars and fallback illustrations from `ui/assets/` (also used for the app icon), a compact action dock, and technical details tucked under **More info**. `ui/session_ui_server.py` serves only whitelisted static files plus those images from `ui/assets/`; other file names return 404.

## 3. Shared Kernel Network Note (Localhost Ports)

Because both macOS sessions share the Darwin kernel network stack (`lo0` / `127.0.0.1`), TCP ports bound on `localhost` are reachable across sessions:
- **Advantage:** If a web app starts on port `4173` inside GhostDesk, it has full internet access and can also be inspected at `http://localhost:4173` if desired.
- **Best Practice:** Avoid hardcoding port `3000` or `5173` on GhostDesk if you simultaneously run dev servers on those ports in your primary profile. Use `4100+` or dynamic free-port selection (built automatically into `examples/hackathon_autopilot/autopilot.py`).
