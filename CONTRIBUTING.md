# Contributing to GhostDesk

Thanks for helping improve GhostDesk.

## Report a bug

Open an issue and include:

- Your macOS version and chip (Apple Silicon or Intel).
- What you ran and what you expected to happen.
- The output of `ghostdesk doctor` and `ghostdesk status`.
- Which session is affected (`general` or `hackathontools`) and any relevant lines from `/Users/Shared/ghostdesk/sessions/<name>/runner.log`.

Remove personal paths, tokens, and screenshots before you post.

## Propose a change

1. Fork the repository and create a branch.
2. Keep changes focused. Match the existing style (Zsh scripts, plain Python 3 with no new dependencies unless required).
3. Run the checks that apply to your change:
   - `for f in bin/ghostdesk install.sh uninstall.sh publish_github.sh scripts/runner.sh; do zsh -n "$f" || exit 1; done`
   - `python3 -m py_compile examples/*.py examples/hackathon_autopilot/autopilot.py ui/session_ui_server.py`
   - Test on a real Mac when you change `install.sh`, `runner.sh`, `bin/ghostdesk`, `src/vdisplay.m`, or `src/sessionui.m`. Say what you tested in the pull request.
4. Open a pull request with a short description of the problem and the fix.

## Never commit secrets

Do not commit `.env` files, API keys, `profile.json`, SSH keys, screenshots, recordings, or anything from `/Users/Shared/ghostdesk/`. These are ignored by `.gitignore`, but check `git status` before you push.

## Ideas that help most

- Support for more macOS versions and display layouts.
- More examples for AI agents, headed browsers, and UI testing.
- Documentation fixes from real installs.
- Bug reports with clear logs.
