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

### A. Disjoint `WindowServer` Session & Virtual Framebuffer (`127.0.0.1:5901 -> 5900`)
macOS supports concurrent graphical Aqua sessions across separate local user accounts. By tunneling loopback port `5901 -> 5900` over a passwordless `ed25519` SSH key and connecting in **"Log in as yourself"** mode, macOS keeps an off-console GPU-backed desktop active for `ghostdesk` while your physical display remains 100% dedicated to your primary user.

### B. Dedicated In-Session `CGVirtualDisplay` (`src/vdisplay.m`)
Inside `ghostdesk`'s Aqua session, `runner.sh` launches `vdisplay`, an Objective-C binary that provisions a configurable virtual monitor (`1920x1080`, `2560x1440`, `3840x2160`, `3440x1440`, optional HiDPI) via dynamic Objective-C runtime lookup (`NSClassFromString`).
- Running `vdisplay --info` in your primary session vs `ghostdesk exec "/Users/Shared/ghostdesk/bin/vdisplay --info"` confirms completely disjoint `CGDirectDisplayID` spaces: zero shared edges, zero cursor bleed.
- Hot-swapping resolutions via `ghostdesk resolution 1440p` resizes the isolated monitor without flickering your physical screen.

### C. Invisible Operation, Headless Snapshots & Video Capture
- **`ghostdesk hide` + `NSAppSleepDisabled`:** Hides the viewer application process (`visible = false`) rather than minimizing to the Dock, while disabling App Nap and the screensaver inside the isolated session so WebGL/Metal apps, local dev previews, and UI macros render at full 60 FPS with zero windows on your desktop.
- **`ghostdesk peek` & `ghostdesk record`:** Triggers `/usr/sbin/screencapture -x` (PNG) or `/usr/sbin/screencapture -x -V <sec>` (`.mov` video) *inside* the isolated Aqua session—ideal for capturing live hackathon product demo videos and visual agent checkpoints headlessly.

### D. Unix Permission Boundary
Every job, browser, and agent runs as the isolated `ghostdesk` user, never as your primary login. `install.sh` locks your primary home folder to `chmod 700` (and `uninstall.sh` restores the mode recorded in `install_meta.env`), so the isolated account cannot read your personal files. `/Users/Shared/ghostdesk/workspace/` is the only shared exchange directory, and both accounts reach it only through `ghostdesk push` and `ghostdesk pull`. The isolated account is a standard user, not an admin.

### E. Multi-Job Aqua Supervisor, Env Forwarding & Explicit Bridges
Real-world workflows (such as building, serving, testing, recording, and submitting a full-stack hackathon project) require multiple concurrent processes inside the separate monitor:
- **Queue-based IPC (`/Users/Shared/ghostdesk/queue/*.req`):** Every CLI call atomically writes a unique `.req` file consumed in order by `runner.sh`, preventing race conditions when launching concurrent jobs (`--job server`, `--job agent`, `--job macro`).
- **Environment Injection (`worker.env`):** macOS `LaunchAgent` daemons do not inherit your primary shell's exported tokens. `ghostdesk env` manages `/Users/Shared/ghostdesk/worker.env`, automatically sourced into every job and `exec` subshell.
- **Explicit File & Clipboard Bridges (`push`/`pull`, `clip-set`/`clip-get`):** Files and clipboards stay isolated by default, with explicit one-line CLI commands when you choose to transfer assets across the boundary.

---

## 3. Shared Kernel Network Note (Localhost Ports)

Because both macOS sessions share the Darwin kernel network stack (`lo0` / `127.0.0.1`), TCP ports bound on `localhost` are reachable across sessions:
- **Advantage:** If a web app starts on port `4173` inside GhostDesk, it has full internet access and can also be inspected at `http://localhost:4173` if desired.
- **Best Practice:** Avoid hardcoding port `3000` or `5173` on GhostDesk if you simultaneously run dev servers on those ports in your primary profile. Use `4100+` or dynamic free-port selection (built automatically into `examples/hackathon_autopilot/autopilot.py`).
