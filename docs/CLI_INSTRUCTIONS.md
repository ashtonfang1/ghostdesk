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
./install.sh --user ghostdesk --resolution 1920x1080
./install.sh --non-interactive --user ghostdesk   # fails instead of prompting if the user is missing
```

---

## 2. One-Time macOS Security Toggles

1. **Primary Profile (`System Settings -> General -> Sharing`):**
   - Enable **Remote Login** (port 22) and **Screen Sharing** (port 5900). Keep **Remote Management** OFF.
2. **First Boot of Separate Monitor:**
   ```bash
   ghostdesk boot
   ```
   - Log in with your `ghostdesk` credentials, check **Remember this password in my keychain**, and choose **Log in as yourself**.
3. **Isolated `ghostdesk` Profile (`System Settings -> Privacy & Security` inside viewer):**
   - **Screen & System Audio Recording:** Add `/bin/zsh` (required for `ghostdesk peek` and `ghostdesk record`) plus any pixel-capturing runtime (`python3`, `node`).
   - **Accessibility:** Add `/bin/zsh` plus any input-synthesizing runtime (`python3`, `node`, Chromium/Playwright).
4. **Go Completely Invisible:**
   ```bash
   ghostdesk hide
   ```

On your primary account, allow your terminal to control **System Events** (`System Settings -> Privacy & Security -> Automation`) so `ghostdesk hide` and `ghostdesk view` can show or hide the Screen Sharing window.

---

## 3. Monitor Control, Screenshots & Demo Video Recording

```bash
# View monitor status & disjoint display info
ghostdesk status
ghostdesk exec "/Users/Shared/ghostdesk/bin/vdisplay --info"

# Switch monitor resolution dynamically
ghostdesk resolution 1080p
ghostdesk resolution 1440p --hidpi
ghostdesk resolution 3440x1440

# Capture a headless PNG screenshot
ghostdesk peek --open
ghostdesk peek ~/Desktop/monitor2.png

# Record a 15-second headless .mov video of the separate monitor
ghostdesk record 15 ~/Desktop/product_demo.mov --open

# Toggle interactive viewer window whenever desired
ghostdesk view
ghostdesk hide
```

---

## 4. Multi-Job Workflows, Files, Clipboard & Secrets

```bash
# Inject API keys / tokens for background agents & GitHub CLI
ghostdesk env set GITHUB_TOKEN=ghp_yourtoken
ghostdesk env set ANTHROPIC_API_KEY=sk-ant-...
ghostdesk env list

# Push local project files into the isolated monitor's workspace (/Users/Shared/ghostdesk/workspace)
ghostdesk push ./my_project my_project

# Start multiple concurrent jobs on the separate monitor
ghostdesk start --job web "python3 -m http.server 4180 --directory /Users/Shared/ghostdesk/workspace"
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

## 5. End-to-End Hackathon Apply, Build, Demo & Submit Workflow

See [`examples/hackathon_autopilot/README.md`](../examples/hackathon_autopilot/README.md) for full details. Quick setup:

```bash
# 1. Create a shared Python + Playwright environment accessible inside the separate monitor
#    (this downloads Chromium and can take a few minutes; exec waits up to 10 minutes)
ghostdesk exec "python3 -m venv /Users/Shared/ghostdesk/workspace/.venv && \
  /Users/Shared/ghostdesk/workspace/.venv/bin/pip install -r /Users/Shared/ghostdesk/examples/hackathon_autopilot/requirements.txt && \
  /Users/Shared/ghostdesk/workspace/.venv/bin/playwright install chromium"

# 2. Copy and edit your applicant profile
cp /Users/Shared/ghostdesk/examples/hackathon_autopilot/profile.example.json /Users/Shared/ghostdesk/workspace/profile.json

# 3. Log into hackathon portals (Devpost, GitHub, Luma, etc.) once inside the persistent isolated browser profile
ghostdesk start --job login "/Users/Shared/ghostdesk/workspace/.venv/bin/python /Users/Shared/ghostdesk/examples/hackathon_autopilot/autopilot.py login --url https://devpost.com/users/login"
ghostdesk view   # Complete sign-in once inside the isolated monitor, then run: ghostdesk hide && ghostdesk stop --job login

# 4. Run autonomous apply -> create project -> record 1080p demo video -> submit pipeline on the hidden second monitor
ghostdesk start --job hackathon "/Users/Shared/ghostdesk/workspace/.venv/bin/python /Users/Shared/ghostdesk/examples/hackathon_autopilot/autopilot.py run-all \
  --profile /Users/Shared/ghostdesk/workspace/profile.json \
  --apply-url 'https://example-hackathon.devpost.com/register' \
  --submit-url 'https://example-hackathon.devpost.com/submissions/new' \
  --idea 'Realtime multimodal accessibility copilot for live lectures'"
ghostdesk logs --job hackathon
```

---

## 6. Troubleshooting

**`ghostdesk boot` says Remote Login or Screen Sharing is OFF**
Turn both on in `System Settings -> General -> Sharing`, then run `ghostdesk doctor`.

**Screen Sharing keeps asking for the password**
Check **Remember this password in my keychain** on the first login. The loopback tunnel then reconnects on its own.

**`ghostdesk boot` connects to your main desktop instead of a second monitor**
Sign in with the isolated user and choose **Log in as yourself**. Do not choose "Ask to share screen" or connect to your primary display.

**`ghostdesk status` says `Aqua Daemon: INACTIVE`**
Run `ghostdesk boot` and finish the sign-in. If it still fails, check `/Users/Shared/ghostdesk/runner.log`. The LaunchAgent starts when the isolated user's graphical session starts.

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

## 7. Publishing to GitHub

```bash
./publish_github.sh            # Public GitHub repository
./publish_github.sh --private  # Private GitHub repository
```

The script refuses to publish if a `.env` file, `profile.json`, `worker.env`, or a private key is tracked by git.

---

## 8. Uninstall

```bash
cd ~/ghostdesk
./uninstall.sh
```

This stops jobs, removes the LaunchAgent, the loopback tunnel key, the `ghostdesk` CLI, and `/Users/Shared/ghostdesk`, and restores your home folder permissions to the mode recorded at install time. The isolated macOS user is kept so no data inside its home folder is lost. Delete it in `System Settings -> Users & Groups` if you no longer need it.
