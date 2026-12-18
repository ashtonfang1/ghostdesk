# Contributing to GhostDesk

Thanks for helping improve GhostDesk.

## Report a bug

Open an issue using the bug report template and include:

- Your macOS version and chip (Apple Silicon or Intel).
- What you ran and what you expected to happen.
- The output of `ghostdesk doctor`, `ghostdesk monitors`, and `python3 /Users/Shared/ghostdesk/bin/ram_guard.py status --json`.
- Which monitor is affected (`0` for the protected host, or the virtual monitor ID) and relevant lines from `/Users/Shared/ghostdesk/monitors/m<ID>/runner.log`.

Remove personal paths, tokens, and screenshots before you post.

## Propose a change

1. Fork the repository and create a branch.
2. Keep changes focused. Match the existing style (Zsh scripts, plain Python 3 standard library only — no new pip dependencies — and vanilla JS/CSS for the web app).
3. Do not add a `--force` flag or any bypass to the RAM gate or Monitor 0 protection.
4. Run the checks that apply to your change:

   ```bash
   bash scripts/check.sh
   ```

   On Linux this runs shell syntax (when zsh is installed), Python compile, JS syntax, unit tests and the site build. On macOS it also compiles every native helper. You can run the helper compiles yourself:

   ```bash
   clang -O2 -fobjc-arc -framework Foundation -framework CoreGraphics src/vdisplay.m -o /tmp/vdisplay
   clang -O2 -fobjc-arc -framework Foundation -framework ApplicationServices src/permissions.m -o /tmp/ghostdesk-permissions
   clang -O2 -fobjc-arc -framework Cocoa -framework Carbon -framework ApplicationServices src/hotkey.m -o /tmp/ghostdesk-hotkey
   clang -O2 -framework CoreGraphics -framework ApplicationServices src/gclick.m -o /tmp/gclick
   clang -O2 -fobjc-arc -framework Cocoa -framework CoreGraphics -framework ApplicationServices src/clickprobe.m -o /tmp/ghostdesk-clickprobe
   clang -O2 -fobjc-arc -framework Cocoa src/wallpaper.m -o /tmp/ghostdesk-wallpaper
   ```

5. Test on a real Mac when you change `install.sh`, `runner.sh`, `bin/ghostdesk`, `scripts/automation_env.py`, `scripts/speed.sh`, `src/vdisplay.m`, `src/permissions.m`, `src/clickprobe.m`, `src/hotkey.m`, `src/gclick.m`, `src/wallpaper.m`, `src/sessionui.m`, or the web app. For non-macOS development, the RAM guard and CLI accept fake telemetry commands in `PATH` and `GHOSTDESK_GLOBAL_DIR` / `GHOSTDESK_USERS_ROOT` overrides. Say what you tested in the pull request.

6. Open a pull request with a short description of the problem and the fix.

## Never commit secrets

Do not commit `.env` files, API keys, `profile.json`, SSH keys, `monitor.env`, `worker.env`, `login_password`, screenshots, recordings, or anything from `/Users/Shared/ghostdesk/`. These are ignored by `.gitignore`, but check `git status` before you push.

## Ideas that help most

- Better Aqua session-limit detection and diagnostics on high-RAM Macs.
- More accurate RAM calibration across Apple Silicon and Intel Macs.
- Accessibility and UI refinements for the web app.
- Tests for `ram_guard.py` and automation audit calculation edge cases.
- Reports from real Macs for `ghostdesk automation check` and `automation test`.
