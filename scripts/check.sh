#!/usr/bin/env bash
# Checks that run on Linux and macOS. CI and contributors use this one entry
# point. macOS-only behavior (virtual displays, Screen Sharing, permissions,
# signing) cannot be checked here; see docs/MAC_VERIFICATION.md.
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
  echo "FAIL: zsh is not installed"; FAILED=1
fi

step "Python compile"
run python3 -m py_compile scripts/ram_guard.py scripts/build_site.py ui/session_ui_server.py \
  examples/*.py examples/hackathon_autopilot/autopilot.py tests/*.py

step "JavaScript syntax"
if command -v node >/dev/null 2>&1; then
  run node --check ui/app.js
  run node --check site/app.js
else
  echo "FAIL: node is not installed"; FAILED=1
fi

step "Unit tests"
run python3 -m unittest discover -s tests -v

step "Marketing site build and validation"
run python3 scripts/build_site.py --out public

step "Swift core tests (GhostDeskCore)"
if command -v swift >/dev/null 2>&1; then
  run swift test --package-path app
else
  echo "skip: swift is not installed here (CI runs this in its own job)"
fi

if [ "$FAILED" -ne 0 ]; then
  printf '\nSome checks failed.\n'
  exit 1
fi
printf '\nAll checks passed.\n'
