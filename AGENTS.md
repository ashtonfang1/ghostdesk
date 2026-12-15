# AI CLI Agent Context & Instructions (`GhostDesk`)

Use this specification whenever an AI CLI coding agent (Claude Code, Gemini CLI, Codex CLI, Cursor, Aider) operates GhostDesk from the user's primary macOS account.

## Core Capability
GhostDesk provides a **completely separate virtual second monitor and Aqua GUI desktop session on macOS** (`BG_USER`, default `ghostdesk`). Mouse movements, clicks, keystrokes, full-screen browsers, screen recordings, and clipboards inside GhostDesk **never interfere** with the user's physical display.

## Agent Operating Primitives
- **Check session health:** `ghostdesk status` and `ghostdesk doctor`
- **Stage code/assets across the user boundary:** `ghostdesk push <local_path> <workspace_subpath>` (writes to `/Users/Shared/ghostdesk/workspace/<workspace_subpath>` with world-accessible permissions; never execute paths inside the primary user's private `$HOME`).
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
