#!/usr/bin/env bash
# Checks that run on Linux and macOS. CI and contributors use this one entry
# point. macOS-only behavior (virtual displays, Screen Sharing, permissions,
# native helper compilation) is listed in docs/MAC_AUTOMATION.md.
set -uo pipefail
cd "$(dirname "$0")/.."

FAILED=0
step() { printf '\n== %s ==\n' "$1"; }
run() {
  if "$@"; then echo "ok:   $*"; else echo "FAIL: $*"; FAILED=1; fi
}

step "Shell syntax (zsh -n)"
if command -v zsh >/dev/null 2>&1; then
  for f in bin/ghostdesk install.sh uninstall.sh scripts/*.sh; do
    [ -f "$f" ] && run zsh -n "$f"
  done
else
  echo "skip: zsh is not installed here (CI installs it)"
fi

step "Python compile"
run python3 -m py_compile scripts/ram_guard.py scripts/automation_env.py scripts/build_site.py \
  ui/session_ui_server.py examples/*.py examples/hackathon_autopilot/autopilot.py tests/*.py

step "JavaScript syntax"
if command -v node >/dev/null 2>&1; then
  run node --check ui/app.js
  run node --check site/app.js
else
  echo "skip: node is not installed here"
fi

step "Unit tests"
run python3 -m unittest discover -s tests -v

step "Marketing site build and validation"
run python3 scripts/build_site.py --out public

step "macOS native helper compile"
if [ "$(uname -s)" = "Darwin" ] && command -v clang >/dev/null 2>&1; then
  run clang -O2 -fobjc-arc -framework Foundation -framework CoreGraphics src/vdisplay.m -o /tmp/vdisplay
  run clang -O2 -fobjc-arc -framework Foundation -framework ApplicationServices src/permissions.m -o /tmp/ghostdesk-permissions
  run clang -O2 -framework CoreGraphics -framework ApplicationServices src/gclick.m -o /tmp/gclick
  run clang -O2 -fobjc-arc -framework Cocoa -framework CoreGraphics -framework ApplicationServices src/clickprobe.m -o /tmp/ghostdesk-clickprobe
  run clang -O2 -fobjc-arc -framework Cocoa -framework Carbon -framework ApplicationServices src/hotkey.m -o /tmp/ghostdesk-hotkey
  run clang -O2 -fobjc-arc -framework Cocoa src/wallpaper.m -o /tmp/ghostdesk-wallpaper
else
  echo "skip: native helpers compile only on macOS; this host is $(uname -s)"
fi

if [ "$FAILED" -ne 0 ]; then
  printf '\nSome checks failed.\n'
  exit 1
fi
printf '\nAll checks passed.\n'
