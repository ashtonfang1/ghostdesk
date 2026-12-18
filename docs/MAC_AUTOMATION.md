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
6. If permissions are missing, opens the monitor's own Privacy & Security panes in the viewer and waits for you to enable the helpers. Press Enter to re-check, or type `s` to skip for now.
7. Runs the click self-test inside the monitor. If it fails, it reopens the panes and lets you retry.
8. On success, hides the viewer so the monitor runs headless. With `--macro`, copies the macro into the monitor workspace and runs it unchanged.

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

## Running your macro unchanged

```bash
ghostdesk -m 1 automation run /path/to/your-macro
ghostdesk -m 1 automation run /path/to/your-macro -- --flag value
ghostdesk -m 1 automation run --background /path/to/your-macro
```

`automation run` copies a local file into the monitor workspace at `macro/<file name>` and makes it executable, or copies a folder to `macro/<folder name>` and picks its entry point: the file named like the folder, or the only executable at the top level. If the argument is not a local path, it runs as a command inside the monitor instead. Foreground macros run through `ghostdesk -m <ID> exec` and keep their exit code. `--background` starts the job `macro`; follow it with `ghostdesk logs --job macro` or `ghostdesk logs --job macro --recent` (both use the default monitor; add `-m <ID>` for another monitor).

Typical failures:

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
