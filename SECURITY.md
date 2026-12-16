# Security Policy

## Reporting a vulnerability

Use GitHub's private vulnerability reporting on this repository (**Security -> Report a vulnerability**). Do not open a public issue for security problems.

Please include the affected version, macOS version, reproduction steps and impact. Remove personal paths, tokens and screenshots before posting.

## Security model (GhostDesk v4)

- **Monitor 0 is read-only.** GhostDesk never stops, logs out, resizes, hides or removes the host's primary session. Mutating commands for `-m 0` exit `1`.
- **Per-monitor accounts.** Each virtual monitor runs as a separate local macOS user `ghostdesk<ID>`. The primary user's home folder is locked to mode `700` by `install.sh`. Each `/Users/Shared/ghostdesk/monitors/m<ID>/` folder is host-owned (`1700`, sticky) with least-privilege ACLs: the monitor user gets read-only access to `monitor.env` and `display.env`, and write access only to `workspace/`, `jobs/`, `queue/` and runtime state files (`worker.env`, `display_state`, `state`, `runner.log`). `monitor.env`, `display.env` and `login_password` are never writable by the monitor user, and `login_password` (mode `600`) is host-only. GhostDesk reads env files with a non-evaluating parser, so metadata cannot be used to run commands as the primary user.
- **Localhost-only viewer.** Screen Sharing tunnels bind `127.0.0.1`; the SSH key used for the tunnel is restricted to loopback and the monitor account.
- **Monitor login passwords.** By default a monitor account uses the user's Mac login password. GhostDesk asks for it with hidden terminal input (or the local web form's Add monitor / More info → Login password controls) and passes it to `sudo` on stdin, to `sysadminctl` as `-adminUser <Mac user> -adminPassword` (so `sysadminctl` sets the account password and Secure Token correctly), and to `sysadminctl -password`/`-newPassword`. It does not write it to disk, print it, log it or return it in web responses. GhostDesk verifies that the account accepts the new password with `dscl . -authonly`. If `sysadminctl` refuses, it falls back to `dscl . -passwd` (using the saved old monitor password when available). If that still fails, the web app offers an explicit **Rebuild monitor account…** action with a confirmation warning: it stops the monitor, deletes and recreates the dedicated `ghostdesk<ID>` account and its home folder, re-applies access groups/ACLs and the startup file, and keeps the GhostDesk workspace. Normal password changes never delete the account. `dscl` also accepts the password only as a command-line argument, so it is briefly visible in that short-lived process's argument list to processes that can inspect it; choose a separate random password (`--random-password` or the web app's *Generate a new separate password*) if that is not acceptable. `monitors/m<ID>/login_password` (mode `600`) then holds only the marker `__MAC_LOGIN_PASSWORD__`. If you choose a separate random password, that password is stored only in `monitors/m<ID>/login_password` (mode `600`). The Mac login password is never stored. Changing the Mac login password later means changing the monitor password again in the web app (More info → Login password).
- **Web app.** The dashboard server binds `127.0.0.1` and requires a per-run random token stored in `~/.ghostdesk_ui_token_<port>` (mode `600`). Requests without the token get 403. Monitor 0 actions are rejected with 403. Monitor names are sanitized in both the CLI and the server (control characters and `< > & " ' \` $ / \` removed, max 48 characters); the UI only writes text through `textContent`/`setAttribute`. Creating a monitor from the web app with a separate password runs the CLI through `osascript … with administrator privileges`, so macOS asks for admin approval. When the Add monitor form or the *More info → Login password* control is used to give the monitor the user's Mac login password, the password is sent only over the token-protected loopback API to the local server and passed to the CLI on stdin (`--mac-password-stdin`); the server never stores, prints or logs it, does not include it in success output, and returns fixed messages for wrong/empty/non-admin passwords. For other Mac-password failures, the CLI prints only diagnostic lines that do not contain the password, and the server redacts the password again before logging or returning details. Successful responses may include sanitized setup warnings and flag when an explicitly requested account rebuild happened. Resetting with a separate random password requires macOS admin approval via `osascript` and returns the new random password once so the browser can show it.
- **RAM gate.** The hardware gate in `scripts/ram_guard.py` is mandatory. Refusals happen before any account, file or LaunchAgent is changed. There is intentionally no `--force` flag and no environment override to bypass it.
- **Secrets.** API keys and env files belong in each monitor's `worker.env` (`ghostdesk -m <ID> env set …`). They are never copied between monitors, logged, or committed. `.gitignore` excludes local runtime state, `.env` files, tokens and user data.
- **Elevation.** `bin/ghostdesk` uses `sudo` in an interactive terminal and `osascript` admin prompts when non-interactive (web app, random-password path). When the user enters the Mac login password, the CLI checks it with `sudo -v` (clearing any cached ticket first) and passes it to `sudo -S` on stdin for the privileged steps. It never logs the password.

## Not committed

Never commit:

- anything under `/Users/Shared/ghostdesk/` or `~/.ghostdesk_ui_token_*`
- `monitors/` or legacy `sessions/` data, `monitor.env`, `worker.env`, `login_password`, workspaces
- API keys, `.env` files, SSH keys, screenshots or recordings you did not intend to publish

## Supported versions

Security fixes are provided for the latest release (v4.x). Legacy v3 session-based installs should upgrade with `git pull && ./install.sh`.
