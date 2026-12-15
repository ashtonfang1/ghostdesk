# AI CLI Agent Context & Instructions (`GhostDesk`)

Use this specification whenever an AI CLI coding agent (Claude Code, Gemini CLI, Codex CLI, Cursor, Aider) operates GhostDesk from the user's primary macOS account.

## Core Capability
GhostDesk provides **completely separate virtual monitors and Aqua GUI desktop sessions on macOS**. Two isolated sessions are configured by default:

| # | Session | Label | macOS user | Viewer port | Workspace |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `general` | Whatever | `ghostdesk` | `5901` | `/Users/Shared/ghostdesk/sessions/general/workspace` |
| 2 | `hackathontools` | Hackathon Tools | `ghostdesk2` | `5902` | `/Users/Shared/ghostdesk/sessions/hackathontools/workspace` |

Mouse movements, clicks, keystrokes, full-screen browsers, screen recordings, and clipboards inside GhostDesk **never interfere** with the user's physical display or with the other session.

## Choosing a Session
- Target a session on any command with `ghostdesk --session <name> <command>` (or `-s <name>`), or set `GHOSTDESK_SESSION=<name>`.
- Without either, commands use the session named in `/Users/Shared/ghostdesk/default_session` (change it with `ghostdesk use <name>`).
- List sessions with `ghostdesk sessions`. Use `ghostdesk boot-all` / `ghostdesk shutdown-all` for all sessions.
- Session 2 (`hackathontools`) has `ashtonfang1/hackathontools` cloned at `/Users/Shared/ghostdesk/sessions/hackathontools/workspace/hackathontools` (or copied from a local folder via `./install.sh --hackathontools <path>`) and a preconfigured `devlogs` job (`npm run devlogs` on localhost:3456). Keep hackathon tooling in Session 2 and general work in Session 1 unless the user says otherwise.
- Session folders live at `/Users/Shared/ghostdesk/sessions/<name>/` and are private to the primary user plus that session's isolated user (mode `700` + ACL). Never copy secrets from one session's folder into another; use `ghostdesk --session <name> env set` or `push` for each session separately.
- Never run the Session Switcher UI on behalf of the user as a way to "switch": clicking cards is read-only by design. Its server on `127.0.0.1:4780` requires the per-run token from `~/.ghostdesk_ui_token_4780` (mode `600`) for the dashboard, status, previews, and actions; do not copy that token into scripts or logs. Use `ghostdesk --session <name> ...` in the terminal for actual work, and leave `view`/`hide`/`use` decisions to the user.

## Agent Operating Primitives
- **Check session health:** `ghostdesk sessions`, `ghostdesk --session <name> status [--json]`, and `ghostdesk --session <name> doctor`
- **Stage code/assets across the user boundary:** `ghostdesk --session <name> push <local_path> <workspace_subpath>` (writes to `/Users/Shared/ghostdesk/sessions/<name>/workspace/<workspace_subpath>` with world-accessible permissions; never execute paths inside the primary user's private `$HOME`).
- **Configure API keys/tokens:** `ghostdesk env set KEY=VALUE` or `ghostdesk env import <.env>`
- **Run synchronous commands inside the isolated GUI session:** `ghostdesk exec "<cmd>"`
- **Run concurrent background services (dev servers, browsers, macros, pipelines):**
  - `ghostdesk start --job server "<server_cmd>"`
  - `ghostdesk start --job agent "<agent_cmd>"`
  - `ghostdesk jobs`
  - `ghostdesk logs --job agent --recent`
  - `ghostdesk stop --job server` / `ghostdesk stop --all`
- **Visual verification & demo capture (zero focus disruption):**
  - Screenshot: `ghostdesk peek /tmp/ghostdesk_view.png` (then inspect `/tmp/ghostdesk_view.png`)
  - Video demo: `ghostdesk record 12 /tmp/ghostdesk_demo.mov`
- **Port hygiene:** Because macOS shares loopback `127.0.0.1` ports across user accounts, always bind dev servers inside GhostDesk to free ports (`4100-4999` or dynamic port `0`) so you do not collide with the user's active `localhost:3000` or `5173`.
- **Viewer visibility:** Keep the viewer hidden via `ghostdesk hide` during autonomous operation (never minimize Screen Sharing to the Dock). Only call `ghostdesk view` when asking the user to complete a one-time OAuth/CAPTCHA login inside the persistent browser profile.
