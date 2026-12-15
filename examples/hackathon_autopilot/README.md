# Hackathon Autopilot on GhostDesk

An end-to-end autonomous pipeline designed specifically to run on **GhostDesk's separate background monitor** while you continue using your Mac normally:

1. **`login`** — Opens a headed Chromium browser with a **persistent profile** on the isolated GhostDesk monitor so you can sign into Devpost, GitHub, Luma, DoraHacks, or Vercel once and stay authenticated across future runs (completely separate from your personal browser).
2. **`apply`** — Navigates to a hackathon registration/application URL on the separate monitor, inspects all visible inputs/textareas/selects/checkboxes, fills your profile & tailored answers, captures a verification screenshot (`apply_filled.png`), and submits.
3. **`build`** — Scaffolds a working web application in `/Users/Shared/ghostdesk/sessions/general/workspace/hackathon_runs/<slug>`, invokes an installed coding CLI (`claude`, `gemini`, `codex`) or OpenAI/Anthropic/Gemini HTTP API (with a clean zero-key local fallback builder) to generate the app + `README.md` + submission writeup (`SUBMISSION.md`), initializes `git`, and optionally publishes a GitHub repo via `gh`.
4. **`demo`** — Starts the built app on an automatically selected **collision-free localhost port** (`4200+`), opens it `1920x1080` full-window in the headed browser on GhostDesk's virtual monitor, drives automated UI interactions, and captures both high-res PNG screenshots and an actual `.mov` demo video using macOS `screencapture -x -V` inside the isolated display.
5. **`submit`** — Opens the submission portal (Devpost or generic hackathon submission form) on the separate monitor, populates title, tagline, full project story, GitHub repo link, live/video links, uploads captured screenshots, saves a final receipt + audit screenshot, and submits.
6. **`run-all`** — Executes `apply -> build -> demo -> submit` sequentially on the hidden second monitor.

---

## Setup (Run From Your Primary Working Terminal)

```bash
# 1. Create the shared Python environment & install Playwright Chromium inside /Users/Shared
ghostdesk exec "python3 -m venv /Users/Shared/ghostdesk/sessions/general/workspace/.venv && \
  /Users/Shared/ghostdesk/sessions/general/workspace/.venv/bin/pip install -r /Users/Shared/ghostdesk/examples/hackathon_autopilot/requirements.txt && \
  /Users/Shared/ghostdesk/sessions/general/workspace/.venv/bin/playwright install chromium"

# 2. Configure your applicant profile
cp /Users/Shared/ghostdesk/examples/hackathon_autopilot/profile.example.json /Users/Shared/ghostdesk/sessions/general/workspace/profile.json
# Edit /Users/Shared/ghostdesk/sessions/general/workspace/profile.json with your details

# 3. (Optional) Configure LLM / GitHub tokens for code synthesis & repo publishing
ghostdesk env set GITHUB_TOKEN=ghp_xxx
ghostdesk env set OPENAI_API_KEY=sk-xxx        # or ANTHROPIC_API_KEY / GEMINI_API_KEY
```

---

## One-Time Portal Login (Persistent Isolated Browser)

```bash
ghostdesk start --job auth "/Users/Shared/ghostdesk/sessions/general/workspace/.venv/bin/python /Users/Shared/ghostdesk/examples/hackathon_autopilot/autopilot.py login --url https://devpost.com/users/login"
ghostdesk view
# Sign into Devpost / GitHub / Luma inside the isolated monitor window, then hide it again:
ghostdesk hide
ghostdesk stop --job auth
```

---

## Running Individual Stages or the Full Pipeline Headlessly

```bash
# Full pipeline on the hidden second monitor:
ghostdesk start --job hackathon "/Users/Shared/ghostdesk/sessions/general/workspace/.venv/bin/python /Users/Shared/ghostdesk/examples/hackathon_autopilot/autopilot.py run-all \
  --profile /Users/Shared/ghostdesk/sessions/general/workspace/profile.json \
  --apply-url 'https://your-hackathon.devpost.com/register' \
  --submit-url 'https://your-hackathon.devpost.com/submissions/new' \
  --idea 'Live collaborative architecture whiteboard with instant diagram-to-terraform export'"

# Stream live progress from your primary terminal without touching the other monitor:
ghostdesk logs --job hackathon

# Peek at the isolated monitor at any moment:
ghostdesk peek --open

# Pull generated repo, demo video, screenshots & submission receipt into your working folder:
ghostdesk pull hackathon_runs ./hackathon_outputs
```

Add `--dry-run` to any `apply`, `submit`, or `run-all` command to fill forms and capture verification screenshots without clicking the final submit button.
