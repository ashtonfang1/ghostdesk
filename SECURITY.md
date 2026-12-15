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

- Escaping from the isolated macOS user to the primary user's files or pasteboard.
- Injecting commands through the request queue, job names, or environment handling.
- Exposing the loopback tunnel beyond `127.0.0.1`.
- Privilege escalation through `install.sh`, `runner.sh`, or `uninstall.sh`.

Out of scope:

- Apps running as the isolated user that read data you deliberately wrote into `/Users/Shared/ghostdesk/`.
- Malware that already runs as your primary user.
- Vulnerabilities in macOS, Screen Sharing, or third-party apps.

## Design notes

- The isolated account is a standard macOS user, not an admin.
- `install.sh` locks the primary home folder to `chmod 700`.
- Only `/Users/Shared/ghostdesk/` is shared between accounts.
- The viewer tunnel listens on `127.0.0.1` and uses a dedicated SSH key.
- Secrets set with `ghostdesk env set` are stored in `/Users/Shared/ghostdesk/worker.env` and are readable by both accounts. Store only what isolated jobs need.
