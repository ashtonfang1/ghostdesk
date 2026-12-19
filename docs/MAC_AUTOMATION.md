# macOS Automation Display Setup

This guide is for an existing CLI macro that expects a normal 1x display with its top-left corner at `(0, 0)`. It does not change your macro. It changes the display and session around it.

GhostDesk already solves the display and focus problems by giving each monitor its own macOS user, Aqua session, virtual display and Screen Sharing tunnel. Your macro runs unchanged inside that session. Your physical screen, cursor and focus belong to your own login session (Monitor 0).

> GhostDesk's macOS helpers (`vdisplay`, `permissions`, `gclick`, `clickprobe`) must be compiled and run on the Mac. Linux CI can test the Python and shell logic, but not CoreGraphics, Aqua sessions or TCC grants.

## Fast path: one guided command

After `bash install.sh` on the Mac:

```bash
ghostdesk automation start --resolution 1920x1080
# lower rendering load:
ghostdesk automation start --resolution 1366x768

# TinyRecorder macro: installs TinyRecorder in the monitor when needed and runs it unchanged
ghostdesk automation start --resolution 1920x1080 --macro /path/to/MyMacro.tinyrec

# Prepare TinyRecorder first, then run macros later
ghostdesk automation start --resolution 1920x1080 --tinyrecorder
ghostdesk -m 1 automation run /path/to/MyMacro.tinyrec

# Copy your local autoclicker app (for example AutoClicker.app) into the monitor and open its Accessibility pane
ghostdesk -m 1 autoclicker
# Or include it in the guided setup
ghostdesk automation start --resolution 1920x1080 --autoclicker
```

Then copy your macro into the monitor and run it unchanged, or do both in one step:

```bash
ghostdesk -m 1 automation run /path/to/your-macro
ghostdesk automation start --resolution 1920x1080 --macro /path/to/your-macro

# Long-running macro as a background job ('macro'):
ghostdesk automation start --resolution 1920x1080 --macro /path/to/your-macro --background
ghostdesk logs --job macro
```

What `automation start` does:

1. Prints a read-only summary of the host display. Your host session is not changed.
2. Reuses an existing monitor (the default monitor, or `-m <ID>`) or creates Monitor 1, named `Macro box`, through the RAM gate with a saved random login password.
3. If the monitor has no saved login password, sets a random one with `monitor password <ID> --reset --random`.
4. Boots the monitor, opens the viewer, prints the exact user name and password, and waits for sign-in (up to `--wait` seconds, default 300). Sign in once as `ghostdesk<ID>`; choose **Log In**, not **Share Display**.
5. Applies and verifies the display: 1x, 60 Hz, non-HDR, 1920x1080 or 1366x768, main display at `(0, 0)`.
6. When `--tinyrecorder` is set or `--macro` is a TinyRecorder file, reuses TinyRecorder inside the monitor or installs TinyRecorder 1.9.0 there when missing (host copy, or the official GitHub release after a SHA-256 check). Automatic download requires macOS 14 or later in the monitor; on older macOS it stops with an explanation. When `--autoclicker` or `--autoclicker-app PATH` is set, copies an autoclicker app from this Mac's `/Applications` or `~/Applications` folder (or the given bundle) into the monitor, or reuses the copy already in the monitor, then guides its Accessibility grant. GhostDesk does not download an autoclicker.
7. If helper permissions are missing, opens the monitor's own Privacy & Security panes in the viewer and waits for you to enable the helpers. Press Enter to re-check, or type `s` to skip for now.
8. When TinyRecorder is involved, always shows TinyRecorder's own permission guide with the monitor's app path and opens its panes, even when helper permissions already pass. It runs an empty-macro `TinyRecorder --play` check to verify Input Monitoring. Accessibility is not checked automatically; confirm the TinyRecorder switch in the monitor. Press Enter to re-check, or type `s` to skip. When Auto Clicker is involved, it always shows Auto Clicker's Accessibility guide with the monitor's app path and opens the Accessibility pane; Accessibility is not checked automatically. Press Enter to confirm or type `s` to skip. With `--no-input`, the result is in `autoclicker.check` (not ok until confirmed) and the run stops before the click test while the grant is unconfirmed or helper permissions are pending.
9. Runs the click self-test inside the monitor. If it fails, it reopens the panes and lets you retry.
10. On success, hides the viewer so the monitor runs headless. With `--macro`, copies the macro into the monitor workspace and runs it unchanged. After setup, `ghostdesk -m 1 autoclicker` launches your autoclicker app inside the monitor and opens its Accessibility pane.

Re-run the same command at any time; it resumes at the first step that is not done. `--no-input` never waits for Enter, prints what is still missing, and exits `1`. `--json` sends progress to stderr and the report to stdout. `automation start` never resizes, repositions or hides your physical display or host session.

## Commands at a glance (manual steps)

```bash
# Inspect the current host session (read-only)
ghostdesk automation check

# Configure the default (or -m <ID>) monitor and verify it
ghostdesk -m 1 automation setup --resolution 1920x1080
ghostdesk -m 1 automation setup --resolution 1366x768   # lower rendering load

# Audit and click test inside the monitor's own Aqua session
ghostdesk -m 1 automation check
ghostdesk -m 1 automation test
ghostdesk -m 1 automation test --target 0,0 --target 960,540

# Copy a macro into the monitor and run it unchanged
ghostdesk -m 1 automation run /path/to/your-macro -- --flag value
```

All commands accept `--json`. Run `ghostdesk -m 0 automation check` to inspect the host session explicitly. Nothing in `check` changes the system. When `-m` is omitted, `setup`, `test` and `run` use the default monitor.

## Step 1: Inspect the display topology

The guided command `ghostdesk automation start --resolution 1920x1080` prints a short host audit and then configures a monitor. The sections below describe each command separately for manual use or debugging.

`ghostdesk automation check` runs `vdisplay --info` (a CoreGraphics query) and falls back to `system_profiler SPDisplaysDataType` only when needed. For each active display it reports:

- display ID and whether it is `main`
- logical size and top-left screen origin, e.g. `logical=1920x1080@(0,0)`
- backing pixel size and scale (`1x` or `HiDPI`)
- refresh rate in Hz, when CoreGraphics reports it
- the display source (`vdisplay` / `system_profiler`) and any error

It also prints the macOS version, chip, current terminal (when available) and the permission results for the helper process.

Useful raw commands on the Mac:

```bash
/Users/Shared/ghostdesk/bin/vdisplay --info
system_profiler SPDisplaysDataType
/Users/Shared/ghostdesk/bin/ghostdesk-permissions
```

What the target looks like:

```text
[0] displayID=7 main=yes logical=1920x1080@(0,0) pixels=1920x1080 refresh=60.0Hz scale=1x hidpi=no
```

Why the host session may not look like that:

- A DeskPad or similar secondary virtual display on the host is usually **not** the main display. Its origin is offset (for example `1512,0` or `-1920,0`), and its pixel size may be 2x its logical size (HiDPI).
- macOS exposes no public CoreGraphics call to make a secondary display the main display, or to move its origin, from a CLI. That is a System Settings arrangement choice on the host.
- A virtual display inside GhostDesk's **isolated Aqua session** is the only display in that session, so it becomes main at `(0, 0)` by construction. This is the environment GhostDesk configures.

`ghostdesk -m 1 automation check` runs the same query inside Monitor 1's own session and compares the live main display against that monitor's `display.env`. Failing checks show exactly what differs.

## Step 2: Configure the monitor display (manual)

`ghostdesk automation start` already does this step. To run it alone on an online monitor:

```bash
ghostdesk -m 1 automation setup --resolution 1920x1080
# or, for lower rendering load:
ghostdesk -m 1 automation setup --resolution 1366x768
```

The command:

1. Requires Monitor 1 to be online (`ghostdesk -m 1 boot`, sign in once).
2. Runs `ghostdesk -m 1 speed --resolution <size> --refresh 60`. This writes `display.env` with `VD_HIDPI=0`, reloads the virtual display, applies the low-animation visual defaults and sets a static wallpaper.
3. Waits for `display_state` to read `ACTIVE <W>x<H>@60Hz 1x`.
4. Runs the full `check` inside the monitor and requires the main display to be 1x, at the requested resolution, at 60 Hz, and at origin `(0, 0)`.

HDR is off by construction: `CGVirtualDisplay` does not advertise HDR or allow an HDR mode. The display has only the non-HiDPI mode requested.

Notes:

- `install.sh` now keeps existing display settings. It will not move a 1920x1080 monitor back to 1280x720 on the next update.
- The command never resizes, repositions or hides your physical display or a host DeskPad display. It only changes the monitor's isolated session.
- If the display state starts with `FALLBACK`, the native `vdisplay` helper did not compile or its mode was rejected. Re-run `./install.sh` after `xcode-select --install` and check `ghostdesk -m 1 logs`.
- Lowering to 1366x768 cuts the number of encoded pixels per frame. If you need 60 Hz for timing while the viewer is hidden, keep 60 Hz; use the smaller size when the CPU or Screen Sharing encoder is the bottleneck.

## Step 3: Permissions for the runner and helpers

macOS TCC grants apply to the **responsible app or binary**, not automatically to every shell. The permission helper reports grants for itself; your macro's terminal or app needs its own grants.

Check:

```bash
ghostdesk automation check
```

Each of these must be granted for the process that posts events or captures the screen:

| Permission | What it allows | Where |
| :--- | :--- | :--- |
| Accessibility | Control apps and pass the Post Event check | Privacy & Security -> Accessibility |
| Post events | Post synthetic mouse and keyboard events (`CGEventPost`) | Same Accessibility grant, checked separately by `CGPreflightPostEventAccess()` |
| Input Monitoring | Listen for real mouse and keyboard events | Privacy & Security -> Input Monitoring |
| Screen Recording | Screenshots and screen capture | Privacy & Security -> Screen & System Audio Recording |

On the host, enable these for your terminal or CLI runner (for example Terminal, iTerm2 or VS Code). To ask macOS to show prompts from the helper:

```bash
/Users/Shared/ghostdesk/bin/ghostdesk-permissions --request
```

Inside a monitor, grants belong to that monitor user, not your host user. The guided command opens these panes in the viewer and re-checks each time you press Enter in the terminal. To do it manually, open the monitor's own panes:

```bash
ghostdesk -m 1 permissions
```

Grant the helpers your macro relies on in the monitor session:

- `/Users/Shared/ghostdesk/bin/gclick` under Accessibility (to post clicks)
- `/Users/Shared/ghostdesk/bin/ghostdesk-clickprobe` under Accessibility if you use its `--self-test` mode
- `/Users/Shared/ghostdesk/bin/ghostdesk-permissions` under all three lists for the helper's own check
- Your macro's app/runner under the lists it needs
- TinyRecorder (`/Users/ghostdesk1/Applications/TinyRecorder.app`) under Accessibility and Input Monitoring when you run TinyRecorder macros (see the TinyRecorder section below)

Click **+**, then press **Cmd+Shift+G** and paste the exact path. If a helper is already listed, toggle it off and on after a rebuild. Then rerun `ghostdesk -m 1 automation check`. TCC databases can cache old signatures, so a logout/login or `tccutil reset Accessibility` (which resets that permission for all apps) may be needed after compiling a new binary.

## Step 4: App-agnostic click and pixel alignment test

`ghostdesk automation start` already does this step and retries with you if it fails. To run it alone:

```bash
ghostdesk -m 1 automation test
```

This runs `ghostdesk-clickprobe` inside Monitor 1's own Aqua session. It opens a full-screen target window in that session, draws crosshairs at `(0, 0)` and the display center (for example `(960, 540)` at 1920x1080), and calls the real `gclick` helper for each target. It passes only when:

- the window's main display is at origin `(0, 0)`, and
- each synthetic click arrives within 2 px of its target.

Choose your own known coordinate:

```bash
ghostdesk -m 1 automation test --target 0,0 --target 960,540
ghostdesk -m 1 automation test --target 100,100 --json
```

The probe stops itself after 10 seconds by default. It does not need a target app, does not touch Monitor 0, and draws only in the monitor's session.

## TinyRecorder macros

GhostDesk treats TinyRecorder macro files as first-class macros. No macro edits are needed.

```bash
# Prepare a monitor for TinyRecorder (installs it in the monitor, includes its permission guide)
ghostdesk automation start --resolution 1920x1080 --tinyrecorder

# Run a TinyRecorder macro unchanged in the monitor
ghostdesk -m 1 automation run /path/to/MyMacro.tinyrec
ghostdesk -m 1 automation run /path/to/MyMacro.trm
ghostdesk automation start --resolution 1920x1080 --macro /path/to/MyMacro.tinyrec

# Install or launch TinyRecorder's GUI inside the monitor and open its permission panes
ghostdesk -m 1 tinyrecorder
```

How GhostDesk runs a TinyRecorder macro:

- It detects `.tinyrec` files (native JSON), `.trm` and `.rec` files, and `.txt` files whose first non-empty line starts with `TINYRECORDER`.
- It runs `TinyRecorder --play <macro>` inside the monitor's Aqua session through TinyRecorder's own command-line player, which does not open the GUI and does not touch the TinyRecorder library.
- For `.trm`, `.txt` and `.rec`, it converts the macro to `.tinyrec` inside the monitor with `TinyRecorder --convert` first, then plays the converted copy. The original file is not changed.
- Extra arguments after the macro path are rejected because `--play` accepts only the macro file.
- If TinyRecorder is missing in the monitor, GhostDesk first checks where it is. It reuses `/Applications/TinyRecorder.app` when the monitor can see it. Otherwise it copies a local `TinyRecorder.app` from `--tinyrecorder-app PATH` or your `~/Applications`. If none exists, it downloads the official 1.9.0 release zip from `Aaru1801/TinyTask-macOS`, verifies the published SHA-256 checksum, and unpacks it into the monitor's `~/Applications` with `ditto`. Automatic download requires macOS 14 or later in the monitor; GhostDesk checks `sw_vers -productVersion` first and stops with an explanation on older macOS. To use another build, pass `--tinyrecorder-app /path/to/TinyRecorder.app` or install it manually in the monitor.

Permissions for TinyRecorder inside the monitor:

- Open the monitor's panes with `ghostdesk -m 1 permissions` (or `ghostdesk -m 1 tinyrecorder`).
- `automation start --tinyrecorder` and `automation start --macro <TinyRecorder file>` always show this guide with the monitor's TinyRecorder path, even when helper permissions already pass. They run an empty-macro `TinyRecorder --play` check to verify Input Monitoring. Accessibility is not checked automatically; confirm the switch in the monitor. With `--no-input`, the check result is in `tinyrecorder.check`, and the run stops if Input Monitoring is missing.
- Add the TinyRecorder app shown by the command (usually `/Users/ghostdesk1/Applications/TinyRecorder.app`, or `/Applications/TinyRecorder.app` if installed for all users) to **Accessibility** and **Input Monitoring**, and turn both switches on.
- `--play` needs **Input Monitoring** to stop on real input. Without it, TinyRecorder prints `cannot monitor user input` and exits with code 1. GhostDesk prints hints when this happens.
- `--play` needs **Accessibility** to post mouse and keyboard events. Without it, playback may finish with no visible effect.
- macOS applies these grants to the responsible app or binary. If a grant does not stick for command-line playback, add `/bin/zsh` to the same list in the monitor too, then rerun.

Notes:

- Macros replay recorded screen coordinates. Record or use a macro at the same display size you configure with `automation setup` (1920x1080 or 1366x768).
- TinyRecorder allows only one running GUI session at a time across macOS users. Quit TinyRecorder on your host before `ghostdesk -m 1 tinyrecorder` opens the GUI inside the monitor. Command-line playback with `automation run` is exempt from that guard and does not conflict with the host app.
- A macro with continuous loops (`loops: 0`) runs one pass in TinyRecorder's command-line player, because upstream clamps continuous playback to one loop in CLI mode. Change the macro's loop count in TinyRecorder before exporting if you need repeated passes.
- A `.command` script exported by TinyRecorder is a shell script. `automation run` copies and runs it unchanged as a script; it expects TinyRecorder at the absolute path recorded at export time, usually `/Applications/TinyRecorder.app`.
- `automation start` verifies helper permissions with its own checks and click self-test. For TinyRecorder it also checks Input Monitoring with an empty-macro `--play`, but it does not read TinyRecorder's Accessibility grant. Confirm that switch in the monitor, and check the hints if a TinyRecorder run fails.

## AutoClicker app inside the monitor

GhostDesk can copy a real third-party autoclicker app from your Mac's local Applications folders into the monitor's own Aqua session, then launch it there. The app itself does the clicking; it never moves or clicks your host cursor. GhostDesk does not download an autoclicker.

```bash
# Use your local autoclicker app in the monitor, open the viewer and Accessibility pane
ghostdesk -m 1 autoclicker

# Prepare your local autoclicker during guided setup (copies it and includes its permission guide)
ghostdesk automation start --resolution 1920x1080 --autoclicker

# Match a local app by name (for example when several autoclickers are installed)
ghostdesk -m 1 autoclicker "Auto Clicker for Mac"

# Copy a specific local .app bundle into the monitor and launch it
ghostdesk -m 1 autoclicker --autoclicker-app /path/to/AutoClicker.app
```

What `ghostdesk -m 1 autoclicker` does:

- Reuses the autoclicker app already in the monitor (`~/Applications/<App>.app` or `/Applications/<App>.app`). `AutoClicker.app` is checked first.
- Otherwise finds an autoclicker app in this Mac's local Applications folders: `/Applications` first, then `~/Applications`. It prefers `AutoClicker.app`, then the first bundle whose name looks like an autoclicker (for example `Auto Clicker for Mac.app`, `Auto Clicker.app` or `Fast AutoClicker.app`).
- If the app is in `/Applications`, the monitor shares it and runs it in place. An app from your `~/Applications` is copied into the monitor workspace, installed at `/Users/ghostdesk<ID>/Applications/<App>.app` with `ditto`, has its quarantine attribute removed, and has its executable made runnable. An explicit `--autoclicker-app PATH` copies that bundle and replaces a same-named app in the monitor, even when one already exists.
- If no local app is found, stops with an explanation and the exact commands to try. It does not download anything.
- Opens the monitor viewer, launches the app inside the monitor with `open -a`, and opens the monitor's Accessibility pane. It reports launch errors and how to retry.

Permissions for the autoclicker app inside the monitor:

- The app needs **Accessibility** in the monitor's own System Settings. The Auto Clicker app (`AutoClicker.app`) needs Accessibility only; Input Monitoring and Screen Recording are not required for it. Grant any other permission a different app asks for inside the monitor.
- In the monitor's System Settings, add the app path shown by the command (for example `/Users/ghostdesk1/Applications/AutoClicker.app`, or `/Applications/AutoClicker.app` if the app is installed for all users) under **Privacy & Security -> Accessibility** and turn its switch on. The app may also show its own Accessibility prompt on first launch.
- Accessibility is not checked automatically. `ghostdesk automation start --autoclicker` always shows this guide even when helper permissions already pass. Interactively, press Enter to confirm or type `s` to skip; with `--no-input`, the result is in `autoclicker.check` (not ok until confirmed) and the run stops before the click test while the grant is unconfirmed or helper permissions are pending.
- After turning the switch on, quit and reopen the app inside the monitor. If the switch does not stick, remove and re-add the app, then run `ghostdesk -m 1 autoclicker` again.
- On macOS 15, if macOS still warns about an unverified app, use **Open Anyway** in the monitor's Privacy & Security settings.

Using the app:

- Keep the viewer visible (`ghostdesk -m 1 view`), or use it from the monitor's own session. Place the monitor cursor where the app should click, then set the interval, number of presses, repeat count and mouse button in the app's window.
- Start and stop with the app's own buttons or shortcuts. The Auto Clicker app (`AutoClicker.app`) uses **Option+Command+S** to start and **Option+Command+X** to stop. Shortcuts only work while the monitor session has focus and the app has Accessibility.
- The app clicks at the monitor's current cursor. GhostDesk's `click` command can also click inside the monitor, but the autoclicker app itself is controlled through its own window or shortcuts.
- To match a local app by name, run `ghostdesk -m 1 autoclicker "<App Name>"`. To copy a specific bundle, use `--autoclicker-app PATH`. An app installed only inside the monitor can be launched by name.

## Running your macro unchanged

TinyRecorder macro files are detected automatically as described above. Other files, folders and commands run unchanged:

```bash
ghostdesk -m 1 automation run /path/to/your-macro
ghostdesk -m 1 automation run /path/to/your-macro -- --flag value
ghostdesk -m 1 automation run --background /path/to/your-macro
```

`automation run` copies a local file into the monitor workspace at `macro/<file name>` and makes it executable, or copies a folder to `macro/<folder name>` and picks its entry point: the file named like the folder, or the only executable at the top level. If the argument is not a local path, it runs as a command inside the monitor instead. Foreground macros run through `ghostdesk -m <ID> exec` and keep their exit code. `--background` starts the job `macro`; follow it with `ghostdesk logs --job macro` or `ghostdesk logs --job macro --recent` (both use the default monitor; add `-m <ID>` for another monitor).

Typical failures:

- `TinyRecorder: cannot monitor user input` appears: grant Input Monitoring to TinyRecorder inside the monitor (and `/bin/zsh` if needed), then rerun. See the TinyRecorder section above.
- `TinyRecorder is not installed in Monitor ...` appears: run `ghostdesk -m 1 tinyrecorder` to install it there, then rerun.
- `Post Event permission is not granted inside this GhostDesk monitor` appears in the message: open `ghostdesk -m 1 permissions`, add `gclick` under Accessibility in the monitor's session, and retry.
- The click lands away from its target: run `ghostdesk -m 1 automation check`. Verify `main=yes`, origin `(0, 0)`, scale `1x`, and the expected pixels.
- The screen cursor is visible in the monitor while testing: that is expected; the probe warps the cursor in the monitor's own session. It does not move your host cursor.

## Step 5: Realistic isolation options on Apple Silicon

| Option | Does your physical Mac stay usable? | Input isolation | Best for |
| :--- | :--- | :--- | :--- |
| Host virtual display (DeskPad, BetterDisplay) in your login session | No, clicks can steal focus; real cursor movement interferes | None. One global cursor and focus queue per Aqua session | Unattended runs when you are away |
| GhostDesk monitor (separate local user + Aqua session) | Yes. The monitor has its own cursor, focus, clipboard and windows | Session-level isolation. The host and monitor have different WindowServer sessions, users and VNC-localhost viewers | Running an existing CLI macro unchanged on a Mac you keep using |
| VM: UTM (QEMU or Virtualization.framework) or Tart | Yes; the VM has its own virtual display and input | Guest-level isolation; strongest option on one Mac without extra hardware | Untrusted apps, clean snapshots, different macOS versions, strict separation |
| Separate physical Mac (for example a headless Mac mini) | Yes | Hardware-level separation | 24/7 production automation where a VM is too much overhead |
| Host Fast User Switching alone | Mostly, but the second console is locked | Session-level like GhostDesk, but without a managed virtual display or CLI | Occasional manual work, not unattended macros |

### Why the host-display route cannot fully work

macOS shares one hardware cursor and one focus queue across all displays in a login session. A virtual display only adds more pixels to that session. When your real pointer moves onto the physical display, the frontmost app changes, and synthetic mouse events can be routed elsewhere or dropped. Some synthetic clicks can still reach the target while keyboard events use a different route, which matches the "keys work, clicks do not" symptom.

That is an operating-system input-model limit, not a refresh-rate bug. Raising a host virtual display to 60 Hz and forcing 1x scaling fixes coordinate and frame-rate problems, but it cannot isolate input. To keep using the Mac normally, put the macro in a separate session (GhostDesk monitor) or a VM. This requires no macro code changes: run the same binary or command inside that session.

### Recommendation

1. Use a **GhostDesk monitor** configured with `ghostdesk automation start` (or `-m 1 automation setup` for the display-only step). It runs your macro unchanged as its own macOS user with its own virtual display at `(0, 0)`, 1x, 60 Hz, while you continue on your physical display. `automation start` hides the viewer automatically after verification; F9 or `ghostdesk -m 1 hide` also hides or shows it.
2. If you need to run untrusted code or need snapshot/rollback and guest-kernel isolation, use **UTM or Tart** with a macOS guest. That trades more RAM and disk for stronger isolation. Your macro still runs unchanged inside the guest.
3. Use a **separate Mac** if neither a separate Aqua session nor a VM meets your reliability needs.

No display-level or macro-level fix can give true background isolation inside one Aqua session. GhostDesk's separate Aqua session is the environment-level fix; a VM is the stronger boundary.

## Manual check on the Mac

From the repository checkout on the Mac:

```bash
bash scripts/check.sh
```

On macOS this also compiles every native helper, including `vdisplay`, `permissions`, `clickprobe`, `gclick`, `hotkey` and `wallpaper`. If a compile fails, the error is from the real SDK and is the first thing to fix before running `automation check`.
