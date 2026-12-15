# GhostDesk CLI Operations Manual

## 1. Install & Verify

```bash
git clone https://github.com/ashtonfang1/ghostdesk.git ~/ghostdesk
cd ~/ghostdesk
./install.sh
source ~/.zshrc
ghostdesk doctor
```

`install.sh` options:

```bash
./install.sh --user ghostdesk --user2 ghostdesk2 --resolution 1920x1080
./install.sh --hackathontools ~/path/to/hackathontools            # copy a local hackathontools folder into Session 2
./install.sh --non-interactive --user ghostdesk --user2 ghostdesk2   # fails instead of prompting if a user is missing
./install.sh --single-session --user ghostdesk                      # only Session 1
```

`./install.sh` sets up Session 1 `general` (Whatever, user `ghostdesk`, port `5901`) and Session 2 `hackathontools` (Hackathon Tools, user `ghostdesk2`, port `5902`), clones `ashtonfang1/hackathontools` (or copies your `--hackathontools <path>` folder) into Session 2's workspace, builds `~/Applications/GhostDesk Sessions.app`, and installs `ghostdesk ui`. Each session folder is private to you and that session's user (mode `700` + ACL; the installer warns if it must fall back to shared permissions).

---

## 2. Sessions, the Session Switcher App & `hackathontools`

```bash
ghostdesk sessions                          # list sessions, users, ports, live state
ghostdesk --session hackathontools status   # target one session explicitly
ghostdesk --session general jobs
GHOSTDESK_SESSION=hackathontools ghostdesk peek   # or use the environment variable
ghostdesk use hackathontools                # change the default session (routing only)
ghostdesk use general
```

- Session data (jobs, queue, workspace, display settings, `worker.env`, logs) lives in `/Users/Shared/ghostdesk/sessions/<name>/`. Shared programs, the UI, and examples live in `/Users/Shared/ghostdesk/`.
- `ghostdesk use <name>` only changes which session terminal commands target when `--session` is omitted. It does not focus, stop, or modify running jobs.
- `ghostdesk --session <name> shutdown` stops one session; `ghostdesk boot-all` and `ghostdesk shutdown-all` boot or stop every session.

**Session Switcher app:**

```bash
open -a "GhostDesk Sessions"    # native window (or browser launcher fallback)
ghostdesk ui                    # same dashboard from Terminal (http://127.0.0.1:4780/)
ghostdesk ui --no-open          # server only
```

- Picture cards show each session using read-only screenshots from `ghostdesk peek` and status from `ghostdesk status --json`. The selected card grows and shows a **Viewing** badge; the others stay one click away.
- Clicking a card, pressing `1`/`2`, or using the arrow keys only changes what the dashboard shows. No action request is sent, and nothing in either session is clicked, typed into, stopped, or started.
- Only the buttons in the action dock change anything: **Open screen** (`ghostdesk --session <name> view`), **Hide screens** (`ghostdesk hide`), and **Make default** (`ghostdesk use <name>`). Technical details and job commands live under **More info**.
- Previews refresh only while the dashboard is open and visible: the selected session about every 2 seconds, the other about every 6 seconds. Closing the app leaves sessions running; if the native app started the UI server, it stops that server on quit.
- The UI server requires a per-run token for the dashboard, status, previews, and actions. It writes the token to `~/.ghostdesk_ui_token_<port>` (mode `600`); `ghostdesk ui` and the app open the private `?token=...` link. Opening `http://127.0.0.1:4780/` directly shows a locked page.

**Session 2 (`hackathontools`):**

```bash
cd /Users/Shared/ghostdesk/sessions/hackathontools/workspace/hackathontools
ghostdesk --session hackathontools start --job devlogs
ghostdesk --session hackathontools logs --job devlogs --recent
ghostdesk --session hackathontools stop --job devlogs
```

The installer clones `https://github.com/ashtonfang1/hackathontools.git` there, unpacks the newest zip if the repo only contains one, and copies `.env.example` to `.env` when present. Add your own keys inside that `.env`. To install dependencies and check the repo from inside Session 2:

```bash
ghostdesk --session hackathontools exec "cd /Users/Shared/ghostdesk/sessions/hackathontools/workspace/hackathontools && npm install"
ghostdesk --session hackathontools exec "cd /Users/Shared/ghostdesk/sessions/hackathontools/workspace/hackathontools && npm run check"
```

See [`SESSIONS.md`](SESSIONS.md) for the full guide, data layout, and troubleshooting.

---

## 3. One-Time macOS Security Toggles

1. **Primary Profile (`System Settings -> General -> Sharing`):**
   - Enable **Remote Login** (port 22) and **Screen Sharing** (port 5900). Keep **Remote Management** OFF.
2. **First Boot of Both Sessions:**
   ```bash
   ghostdesk boot-all
   ```
   - For Session 1, log in with your `ghostdesk` credentials; for Session 2, log in with `ghostdesk2`.
   - On each prompt, check **Remember this password in my keychain** and choose **Log in as yourself**.
3. **Each Isolated Profile (`ghostdesk` and `ghostdesk2`; open `System Settings -> Privacy & Security` inside each viewer):**
   - **Screen & System Audio Recording:** Add `/bin/zsh` (required for `ghostdesk peek` and `ghostdesk record`) plus any pixel-capturing runtime (`python3`, `node`).
   - **Accessibility:** Add `/bin/zsh` plus any input-synthesizing runtime (`python3`, `node`, Chromium/Playwright).
   - Repeat in **both** sessions so previews and automation work for Session 1 and Session 2.
4. **Go Completely Invisible:**
   ```bash
   ghostdesk hide
   ```

On your primary account, allow your terminal to control **System Events** (`System Settings -> Privacy & Security -> Automation`) so `ghostdesk hide` and `ghostdesk view` can show or hide the Screen Sharing window.

---

## 4. Monitor Control, Screenshots & Demo Video Recording

```bash
# View monitor status & disjoint display info (default session, or pick one)
ghostdesk status
ghostdesk --session hackathontools status
ghostdesk exec "/Users/Shared/ghostdesk/bin/vdisplay --info"

# Switch monitor resolution dynamically
ghostdesk resolution 1080p
ghostdesk --session hackathontools resolution 1440p --hidpi
ghostdesk resolution 3440x1440

# Capture a headless PNG screenshot
ghostdesk peek --open
ghostdesk --session hackathontools peek ~/Desktop/session2.png

# Record a 15-second headless .mov video of the separate monitor
ghostdesk record 15 ~/Desktop/product_demo.mov --open

# Toggle interactive viewer window whenever desired
ghostdesk view
ghostdesk --session hackathontools view
ghostdesk hide
```

---

## 5. Multi-Job Workflows, Files, Clipboard & Secrets

```bash
# Inject API keys / tokens for background agents & GitHub CLI
ghostdesk env set GITHUB_TOKEN=ghp_yourtoken
ghostdesk env set ANTHROPIC_API_KEY=sk-ant-...
ghostdesk env list

# Push local project files into the active session's workspace
# (/Users/Shared/ghostdesk/sessions/<name>/workspace; Session 1 = general, Session 2 = hackathontools)
ghostdesk push ./my_project my_project

# Start multiple concurrent jobs on the separate monitor (add --session <name> to pick a session)
ghostdesk start --job web "python3 -m http.server 4180 --directory /Users/Shared/ghostdesk/sessions/general/workspace"
ghostdesk start --job browser "/usr/bin/python3 /Users/Shared/ghostdesk/examples/headed_browser_demo.py"

# Monitor and manage individual jobs
ghostdesk jobs
ghostdesk logs --job web --recent
ghostdesk logs --job browser
ghostdesk stop --job web
ghostdesk stop --all

# Explicitly read/write the separate monitor's isolated clipboard
ghostdesk clip-set "https://github.com/example/hackathon-submission"
ghostdesk clip-get

# Pull built artifacts, videos, or receipts back to your working directory
ghostdesk pull hackathon_runs ./results
```

---

## 6. End-to-End Hackathon Apply, Build, Demo & Submit Workflow

See [`examples/hackathon_autopilot/README.md`](../examples/hackathon_autopilot/README.md) for full details. The examples below use the default session (`general`); add `--session hackathontools` to any command to run them in Session 2 instead. Quick setup:

```bash
# 1. Create a shared Python + Playwright environment accessible inside the separate monitor
#    (this downloads Chromium and can take a few minutes; exec waits up to 10 minutes)
ghostdesk exec "python3 -m venv /Users/Shared/ghostdesk/sessions/general/workspace/.venv && \
  /Users/Shared/ghostdesk/sessions/general/workspace/.venv/bin/pip install -r /Users/Shared/ghostdesk/examples/hackathon_autopilot/requirements.txt && \
  /Users/Shared/ghostdesk/sessions/general/workspace/.venv/bin/playwright install chromium"

# 2. Copy and edit your applicant profile
cp /Users/Shared/ghostdesk/examples/hackathon_autopilot/profile.example.json /Users/Shared/ghostdesk/sessions/general/workspace/profile.json

# 3. Log into hackathon portals (Devpost, GitHub, Luma, etc.) once inside the persistent isolated browser profile
ghostdesk start --job login "/Users/Shared/ghostdesk/sessions/general/workspace/.venv/bin/python /Users/Shared/ghostdesk/examples/hackathon_autopilot/autopilot.py login --url https://devpost.com/users/login"
ghostdesk view   # Complete sign-in once inside the isolated monitor, then run: ghostdesk hide && ghostdesk stop --job login

# 4. Run autonomous apply -> create project -> record 1080p demo video -> submit pipeline on the hidden second monitor
ghostdesk start --job hackathon "/Users/Shared/ghostdesk/sessions/general/workspace/.venv/bin/python /Users/Shared/ghostdesk/examples/hackathon_autopilot/autopilot.py run-all \
  --profile /Users/Shared/ghostdesk/sessions/general/workspace/profile.json \
  --apply-url 'https://example-hackathon.devpost.com/register' \
  --submit-url 'https://example-hackathon.devpost.com/submissions/new' \
  --idea 'Realtime multimodal accessibility copilot for live lectures'"
ghostdesk logs --job hackathon
```

---

## 7. Troubleshooting

**`ghostdesk boot` says Remote Login or Screen Sharing is OFF**
Turn both on in `System Settings -> General -> Sharing`, then run `ghostdesk doctor`.

**Screen Sharing keeps asking for the password**
Check **Remember this password in my keychain** on the first login. The loopback tunnel then reconnects on its own.

**`ghostdesk boot` connects to your main desktop instead of a second monitor**
Sign in with the isolated user and choose **Log in as yourself**. Do not choose "Ask to share screen" or connect to your primary display.

**`Unknown session '<name>'`**
Run `ghostdesk sessions` to see the available sessions, or re-run `./install.sh` to create them. Without `--session`, commands use `default_session`, which `ghostdesk use <name>` changes.

**`ghostdesk status` says `Aqua Daemon: INACTIVE`**
Run `ghostdesk --session <name> boot` and finish the sign-in. If it still fails, check `/Users/Shared/ghostdesk/sessions/<name>/runner.log`. The LaunchAgent starts when that isolated user's graphical session starts.

**The Session Switcher app is blank or cannot reach the UI server**
Run `ghostdesk ui --no-open` in Terminal to see Python errors. Install Python 3 (Xcode Command Line Tools) and re-run `./install.sh` to rebuild `~/Applications/GhostDesk Sessions.app`. A card showing **Off** means that session is not booted: run `ghostdesk --session <name> boot` (the hint line under the action dock also shows this command).

**The browser shows "GhostDesk Sessions is locked" or "UI link expired"**
Direct visits to `http://127.0.0.1:4780/` need the per-run token. Open `GhostDesk Sessions.app` or run `ghostdesk ui` to get the private link; if the server restarted, reopen it.

**A session's viewer/preview is missing after switching cards**
Switching cards is read-only and never boots or wakes a session. Use **Open screen** (or `ghostdesk --session <name> view`) to open the real viewer for that session.

**`ghostdesk peek` or `ghostdesk record` fails**
Inside the isolated session (`ghostdesk view`), open `System Settings -> Privacy & Security -> Screen & System Audio Recording` and add `/bin/zsh`. Then run the command again.

**`ghostdesk hide` or `ghostdesk view` cannot control the viewer**
On your primary account, open `System Settings -> Privacy & Security -> Automation` and allow your terminal to control **System Events**. Without it, press `Cmd+H` on the Screen Sharing window instead.

**`ghostdesk doctor` warns that your home folder mode is not 700**
Run `chmod 700 ~` on your primary account so the isolated user cannot read your personal files.

**`vdisplay` is not compiled**
Install Xcode Command Line Tools with `xcode-select --install` and re-run `./install.sh`. GhostDesk also works with the built-in fallback display, without hot-swap resolutions.

**A job exits immediately**
Run `ghostdesk logs --job <name> --recent` to see its output. For long-running servers or agents, use `ghostdesk start --job <name> "<cmd>"` instead of `ghostdesk exec`.

**`ghostdesk exec` says the command is still running after 10 minutes**
The isolated process keeps running, but `exec` stops waiting. For long tasks or services, configure a job with `ghostdesk start --job <name> "<cmd>"` and read its output with `ghostdesk logs --job <name> --recent` (or wait for its state to become `STOPPED` with `ghostdesk jobs`).

**Port already in use**
Both sessions share `127.0.0.1`. Bind jobs inside GhostDesk to free ports (`4100–4999`) or use port `0` to let the OS pick one.

**`env set` fails with "Invalid variable name"**
Use letters, digits, and underscores only, and do not start with a digit (for example `GITHUB_TOKEN=...`).

---

## 8. Publishing to GitHub

```bash
./publish_github.sh            # Public GitHub repository
./publish_github.sh --private  # Private GitHub repository
```

The script refuses to publish if a `.env` file, `profile.json`, `worker.env`, or a private key is tracked by git.

---

## 9. Uninstall

```bash
cd ~/ghostdesk
./uninstall.sh
```

This stops all sessions, removes both runner LaunchAgents, `~/Applications/GhostDesk Sessions.app`, the loopback tunnel key, the `ghostdesk` CLI, and `/Users/Shared/ghostdesk`, and restores your home folder permissions to the mode recorded at install time. The isolated macOS users (`ghostdesk`, `ghostdesk2`) are kept so no data inside their home folders is lost. Delete them in `System Settings -> Users & Groups` if you no longer need them.
