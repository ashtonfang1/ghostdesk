# Security Policy

GhostDesk is built to keep automated apps away from your personal desktop, files, and credentials. If you find a way around that boundary, please report it privately.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting on this repository (**Security -> Report a vulnerability**). Do not open a public issue for security problems.

Include:

- A description of the issue and its impact.
- Steps to reproduce it on macOS.
- The affected file or command.

You can expect an initial reply within a few days.

## Scope

In scope:

- Escaping from an isolated macOS user to the primary user's files or pasteboard.
- Reading or altering another session's folder from a different isolated session.
- Reading session data, previews, or the access token from another local account through the Session Switcher UI server on `127.0.0.1`.
- Injecting commands through the request queue, job names, or environment handling.
- Exposing the loopback viewer tunnels beyond `127.0.0.1`.
- Privilege escalation through `install.sh`, `runner.sh`, or `uninstall.sh`.

Out of scope:

- Reading shared program files in `/Users/Shared/ghostdesk/` (`bin/`, `ui/`, `examples/`, `runner.sh`, `heartbeat_worker.py`), which are intentionally readable by all local users.
- Malware that already runs as your primary user.
- Vulnerabilities in macOS, Screen Sharing, or third-party apps.

## Design notes

- Each session runs as its own standard macOS user (`ghostdesk`, `ghostdesk2`), not an admin.
- `install.sh` locks the primary home folder to `chmod 700` and creates each session folder with mode `700` plus an ACL that allows only that session's user and the primary user. If macOS refuses the ACL, the installer prints a note and falls back to shared permissions so sessions still work.
- The two viewer tunnels listen on `127.0.0.1` (`5901` and `5902`) and use a dedicated SSH key.
- Secrets set with `ghostdesk env set` are stored per session in `/Users/Shared/ghostdesk/sessions/<name>/worker.env`, readable by the primary user and that session's user only (when ACL isolation is active). Store only what isolated jobs need.
- The Session Switcher UI server listens on `127.0.0.1:4780`, requires a per-run token for the dashboard, status, previews and actions, and keeps that token in a mode `600` file in the primary user's home folder. Opening the bare URL shows a locked page.
