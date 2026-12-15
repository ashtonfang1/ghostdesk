# Security Policy

## Reporting a vulnerability

Use GitHub's private vulnerability reporting on this repository (**Security -> Report a vulnerability**). Do not open a public issue for security problems.

Please include the affected version, macOS version, reproduction steps and impact. Remove personal paths, tokens and screenshots before posting.

## Security model (GhostDesk v4)

- **Monitor 0 is read-only.** GhostDesk never stops, logs out, resizes, hides or removes the host's primary session. Mutating commands for `-m 0` exit `1`.
- **Per-monitor accounts.** Each virtual monitor runs as a separate local macOS user `ghostdesk<ID>`. The primary user's home folder is locked to mode `700` by `install.sh`. Each `/Users/Shared/ghostdesk/monitors/m<ID>/` folder is host-owned (`1700`, sticky) with least-privilege ACLs: the monitor user gets read-only access to `monitor.env` and `display.env`, and write access only to `workspace/`, `jobs/`, `queue/` and runtime state files (`worker.env`, `display_state`, `state`, `runner.log`). `monitor.env`, `display.env` and `login_password` are never writable by the monitor user, and `login_password` (mode `600`) is host-only. GhostDesk reads env files with a non-evaluating parser, so metadata cannot be used to run commands as the primary user.
- **Localhost-only viewer.** Screen Sharing tunnels bind `127.0.0.1`; the SSH key used for the tunnel is restricted to loopback and the monitor account. The generated login password is stored only in `monitors/m<ID>/login_password` (mode `600`).
- **Web app.** The dashboard server binds `127.0.0.1` and requires a per-run random token stored in `~/.ghostdesk_ui_token_<port>` (mode `600`). Requests without the token get 403. Monitor 0 actions are rejected with 403. Monitor names are sanitized in both the CLI and the server (control characters and `< > & " ' \` $ / \` removed, max 48 characters); the UI only writes text through `textContent`/`setAttribute`. Creating a monitor from the web app runs the CLI through `osascript … with administrator privileges`, so macOS asks for admin approval; no password is stored by the server.
- **RAM gate.** The hardware gate in `scripts/ram_guard.py` is mandatory. Refusals happen before any account, file or LaunchAgent is changed. There is intentionally no `--force` flag and no environment override to bypass it.
- **Secrets.** API keys and env files belong in each monitor's `worker.env` (`ghostdesk -m <ID> env set …`). They are never copied between monitors, logged, or committed. `.gitignore` excludes local runtime state, `.env` files, tokens and user data.
- **Elevation.** `bin/ghostdesk` uses `sudo` in an interactive terminal and `osascript` admin prompts when non-interactive (web app). It never reads or logs the admin password.

## Not committed

Never commit:

- anything under `/Users/Shared/ghostdesk/` or `~/.ghostdesk_ui_token_*`
- `monitors/` or legacy `sessions/` data, `monitor.env`, `worker.env`, `login_password`, workspaces
- API keys, `.env` files, SSH keys, screenshots or recordings you did not intend to publish

## Supported versions

Security fixes are provided for the latest release (v4.x). Legacy v3 session-based installs should upgrade with `git pull && ./install.sh`.
