# GhostDesk Sessions, the Session Switcher App & `hackathontools`

GhostDesk runs **two completely isolated macOS sessions** by default. Each session has its own macOS user, virtual monitor, clipboard, Dock, `Cmd+Tab` switcher, job supervisor, viewer tunnel, and workspace.

| # | Session ID | Label | macOS user (default) | Viewer port | Workspace |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `general` | Whatever | `ghostdesk` | `5901` | `/Users/Shared/ghostdesk/sessions/general/workspace` |
| 2 | `hackathontools` | Hackathon Tools | `ghostdesk2` | `5902` | `/Users/Shared/ghostdesk/sessions/hackathontools/workspace` |

Install both with `./install.sh`, or choose your own account names with `./install.sh --user <name1> --user2 <name2>`. Use `./install.sh --single-session` if you only want Session 1.

## Session 2 and the `hackathontools` repository

`./install.sh` clones `https://github.com/ashtonfang1/hackathontools.git` into:

```text
/Users/Shared/ghostdesk/sessions/hackathontools/workspace/hackathontools
```

- Prefer your local copy? Run `./install.sh --hackathontools /path/to/hackathontools` (the folder must contain `package.json`). The installer copies it into the Session 2 workspace and leaves your original untouched.
- If the Session 2 target folder already contains `package.json`, the installer keeps it as-is.
- If the repository only contains an uploaded `.zip`, the installer unpacks the newest zip in place.
- If `.env.example` exists and `.env` does not, it copies `.env.example` to `.env`. Fill in your own keys inside that file; nothing is committed or uploaded.
- It preconfigures a `devlogs` job for Session 2:

```bash
ghostdesk --session hackathontools start --job devlogs
ghostdesk --session hackathontools logs --job devlogs --recent
ghostdesk --session hackathontools stop --job devlogs
```

Both sessions also get a `default` job that runs the built-in heartbeat worker. If you already have a copy of the repository on your Mac, you can move or copy it into the Session 2 workspace yourself; `ghostdesk --session hackathontools push <local_path> hackathontools` also works.

## Choosing a session from the terminal

```bash
ghostdesk sessions                          # list sessions, users, ports, and live state
ghostdesk --session hackathontools status   # any command accepts --session / -s
ghostdesk -s hackathontools jobs
GHOSTDESK_SESSION=hackathontools ghostdesk peek   # or use the environment variable
ghostdesk use hackathontools                # change the default session for new commands
ghostdesk use general                       # switch the default back
```

Without `--session`, commands use `GHOSTDESK_SESSION`, then `/Users/Shared/ghostdesk/default_session` (initially `general`). `ghostdesk use <name>` only changes which session terminal commands target; it never focuses, types into, stops, or restarts a running session.

### Booting and stopping everything

```bash
ghostdesk boot-all          # boot both sessions (pass --hide to hide each viewer after sign-in)
ghostdesk shutdown-all      # stop every session's jobs, tunnels, and sleep guards, then quit Screen Sharing
ghostdesk --session general shutdown        # stop only Session 1; Session 2 keeps running
```

`ghostdesk shutdown` now targets a single session: it stops that session's jobs, its tunnel (`5901` or `5902`), and its sleep guard. `shutdown-all` stops every session and closes Screen Sharing.

### Where files live

| Item | Path |
| :--- | :--- |
| Shared runtime, UI, examples | `/Users/Shared/ghostdesk/` |
| Session data (queue, jobs, workspace, display settings, env, logs) | `/Users/Shared/ghostdesk/sessions/<name>/` |
| Default session | `/Users/Shared/ghostdesk/default_session` |
| CLI | `~/.local/bin/ghostdesk` (symlink to `/Users/Shared/ghostdesk/bin/ghostdesk`) |
| Session UI assets (page, scripts, artwork) | `/Users/Shared/ghostdesk/ui/` |
| Session Switcher app | `~/Applications/GhostDesk Sessions.app` |
| UI access token (per run, mode 600) | `~/.ghostdesk_ui_token_<port>` |

Each session folder is owned by you, mode `700`, plus an ACL that lets only that session's isolated user in. The other session's user cannot enter, list, read, or write it. If macOS refuses the ACL, `install.sh` prints a note and falls back to shared folder permissions so the session still works.

A pre-3.2 single-session install is migrated automatically by `./install.sh`: its jobs, workspace, queue, and display files move into `sessions/general/`, and the old `com.ghostdesk.runner.plist` LaunchAgent is replaced by `com.ghostdesk.runner.general.plist`. Legacy single-session layouts still work at runtime until you re-run `./install.sh`.

## The GhostDesk Sessions app

`./install.sh` builds `~/Applications/GhostDesk Sessions.app`:

- **Native app** (default when Xcode Command Line Tools are present): a small Objective-C `WKWebView` window (`src/sessionui.m`) that starts the bundled Python 3 UI server on `127.0.0.1:4780`, loads the dashboard, and stops the server it started when you quit.
- **Browser fallback** (when `clang` or the macOS SDK is missing): a small launcher that starts `ghostdesk ui --no-open`, waits for the access token file, and opens `http://127.0.0.1:4780/?token=...` in your default browser.

The server writes a per-run access token to `~/.ghostdesk_ui_token_<port>` (mode `600`). Opening `http://127.0.0.1:4780/` without that token shows a locked page and no session data; use the app or `ghostdesk ui` to get the private link. `ghostdesk ui` reads the token file when it reuses an already-running server.

You can also launch the same dashboard from Terminal:

```bash
ghostdesk ui                # starts the server and opens the dashboard
ghostdesk ui --no-open      # server only (foreground; Ctrl+C stops it)
ghostdesk ui --port 4790    # use another local port
open -a "GhostDesk Sessions"
```

If the UI server is already running on the port, `ghostdesk ui` reuses it. The app keeps using an already-running server and does not stop it when you close the app window.

### How switching stays safe

1. **Cards are local selection.** Clicking Session 1 or Session 2 (or pressing `1` / `2`, or the arrow keys) only changes which session the dashboard displays. No request that changes a session is sent.
2. **Previews are read-only.** The app shows screenshots captured with `ghostdesk --session <name> peek` (a headless `screencapture` inside that session) plus output from `ghostdesk --session <name> status --json`. It never injects clicks or keystrokes, never opens apps, and never stops or starts jobs.
3. **Previews refresh only while the UI is open and visible.** The dashboard polls `/api/sessions` every 2 seconds while a window is open and visible; polling pauses while the tab or window is hidden and resumes when it is visible again. The selected session is refreshed about every 2 seconds and the other session about every 6 seconds. Close the app or tab and the screenshot loop stops.
4. **Only explicit buttons change anything:**
   - **Open screen** runs `ghostdesk --session <name> view`: opens the real Screen Sharing viewer for that session. A session that is offline shows the button disabled.
   - **Hide screens** runs `ghostdesk hide`: hides Screen Sharing windows on your desktop. Both sessions keep running.
   - **Make default** runs `ghostdesk use <name>`: sets which session terminal commands use when `--session` is omitted.
5. **Local and token-protected.** The server binds `127.0.0.1` only (port `4780` by default). The dashboard, `/api/sessions`, preview images, and `POST` actions all require the per-run token (stored in a `0600` file in your home folder). Pages are served with a strict self-only Content Security Policy, and the server only ever runs fixed `ghostdesk` subcommands (`status --json`, `peek`, `view`, `hide`, `use`). Session IDs are validated against the session registry.
6. **Closing does nothing harmful.** Closing the window or quitting the app leaves every session running. If the native app started the UI server itself, it terminates that server on quit; running sessions are unaffected. The browser fallback leaves the idle server process running, but it stops taking screenshots as soon as the tab stops polling (within a few seconds); kill that python3 process or log out if you want it gone sooner.

### Dashboard at a glance

- **Picture cards:** one large live-preview card per session with a number badge, cute avatar, session name, **On/Off** pill, running-job count, and a **Default** star. The selected card grows and shows a **Viewing** badge. When a preview is not ready yet, or a session is offline, the card shows friendly artwork from `ui/assets/` instead of a blank box. If a screenshot fails, the card shows a small **Preview unavailable** chip while it retries, and the cards dim if the app loses its link to the UI server.
- **Action dock:** the selected session's avatar and name, its **On/Off** pill, and the three explicit buttons: **Open screen**, **Hide screens**, and **Make default** (shown with a gold star and the label **Default** when that session is already the default).
- **Read-only hint:** one short line under the dock says that clicking a session only looks at it. When the selected session is offline, this line shows the command to start it: `ghostdesk --session <name> boot`.
- **More info:** an expandable panel with preview age and size, online status, macOS user, virtual display, loopback tunnel, viewer state, sleep guard, job counts, workspace folder, and each job's state, command, and PID.

## Troubleshooting

| Symptom | Fix |
| :--- | :--- |
| `Unknown session '<name>'` | Run `ghostdesk sessions`. Re-run `./install.sh` to create the missing session. |
| Session 2 has no `hackathontools` folder | Check network access to GitHub and re-run `./install.sh`, or clone the repo into `/Users/Shared/ghostdesk/sessions/hackathontools/workspace/hackathontools` yourself. |
| A card says Offline / preview missing | Boot that session: `ghostdesk --session <name> boot`, then sign in as its user and choose **Log in as yourself**. |
| `devlogs` job exits right away | Run `ghostdesk --session hackathontools logs --job devlogs --recent`. Install Node.js inside Session 2 (`ghostdesk --session hackathontools exec "which npm"`) and add keys to the `hackathontools/.env` file. |
| The app window says it is not reachable | Run `ghostdesk ui --no-open` in Terminal to see Python errors. Ensure Python 3 works (`xcode-select --install` provides `/usr/bin/python3`) and re-run `./install.sh`. |
| Opening `http://127.0.0.1:4780/` directly shows "GhostDesk Sessions is locked" | Expected: the dashboard needs the per-run token. Open `GhostDesk Sessions.app` or run `ghostdesk ui`. |
| Dashboard says "UI link expired" | The server restarted and issued a new token. Reopen `GhostDesk Sessions.app` or run `ghostdesk ui`. |
| A session folder cannot be read by its own session | Check the installer output: if the ACL was refused it prints a note and falls back to shared permissions. Re-run `./install.sh` on a local APFS volume for private folders. |
| Port 4780 is already in use | Run `ghostdesk ui --port 4790` for the browser dashboard, or stop the other program using `lsof -iTCP:4780`. |
| `Open screen` does nothing | Allow your terminal/app to control **System Events** in `System Settings -> Privacy & Security -> Automation`, and check that Remote Login and Screen Sharing are ON. |
| `./uninstall.sh` | Removes both runner LaunchAgents, the app, CLI, tunnel key, and `/Users/Shared/ghostdesk`. Both isolated macOS users are kept so their home folders are not deleted. |
