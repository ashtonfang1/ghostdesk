#!/bin/zsh
CTL_DIR="/Users/Shared/ghostdesk"
USERS_ROOT="/Users"
LEGACY_USER=""
[ -f "$CTL_DIR/config.env" ] && source "$CTL_DIR/config.env" && LEGACY_USER="${BG_USER:-ghostdesk}"
RESTORE_HOME_MODE=""
if [ -f "$CTL_DIR/install_meta.env" ]; then
  source "$CTL_DIR/install_meta.env"
  RESTORE_HOME_MODE="${HOME_MODE_BEFORE:-}"
fi
KEY_PATH="$HOME/.ssh/ghostdesk_tunnel"

echo "== Uninstalling GhostDesk =="
[ -x "$HOME/.local/bin/ghostdesk" ] && "$HOME/.local/bin/ghostdesk" shutdown-all 2>/dev/null || true

stop_runner_for() {
  local susr="$1"
  local skey="$2"
  [ -z "$susr" ] && return 0
  id "$susr" >/dev/null 2>&1 || return 0
  local suid="$(id -u "$susr")"
  local plist="$USERS_ROOT/$susr/Library/LaunchAgents/com.ghostdesk.runner.plist"
  sudo launchctl bootout "gui/$suid/com.ghostdesk.runner" 2>/dev/null || true
  sudo launchctl bootout "gui/$suid" "$plist" 2>/dev/null || true
  sudo rm -f "$plist"
  sudo pkill -u "$susr" -f "runner.sh ${skey}" 2>/dev/null || true
  if [ "$susr" != "$(id -un)" ]; then
    sudo launchctl bootout "gui/$suid" 2>/dev/null || true
  fi
}

# Virtual monitors 1..N (monitors/m<ID>/monitor.env)
for mf in "$CTL_DIR"/monitors/*/monitor.env(N); do
  MID=""
  MUSER=""
  source "$mf" 2>/dev/null || true
  MID="${MONITOR_ID:-${${mf:h:t}#m}}"
  MUSER="${BG_USER:-ghostdesk$MID}"
  stop_runner_for "$MUSER" "m$MID"
done

# Legacy session layout (sessions/<name>/session.env)
for sf in "$CTL_DIR"/sessions/*/session.env(N); do
  SESSION_NAME=""
  SESSION_USER=""
  source "$sf" 2>/dev/null || true
  SNAME="${SESSION_NAME:-${sf:h:t}}"
  SUSR="${SESSION_USER:-ghostdesk}"
  stop_runner_for "$SUSR" "$SNAME"
done

if [ -n "$LEGACY_USER" ] && id "$LEGACY_USER" >/dev/null 2>&1; then
  LUID="$(id -u "$LEGACY_USER")"
  LPLIST="$USERS_ROOT/$LEGACY_USER/Library/LaunchAgents/com.ghostdesk.runner.plist"
  sudo launchctl bootout "gui/$LUID/com.ghostdesk.runner" 2>/dev/null || true
  sudo rm -f "$LPLIST"
  sudo pkill -u "$LEGACY_USER" -f "/Users/Shared/ghostdesk/runner.sh$" 2>/dev/null || true
fi

if [ -f "$KEY_PATH.pub" ] && [ -f "$HOME/.ssh/authorized_keys" ]; then
  PUB_KEY="$(cat "$KEY_PATH.pub")"
  grep -vxF "$PUB_KEY" "$HOME/.ssh/authorized_keys" > "$HOME/.ssh/authorized_keys.tmp" || true
  mv "$HOME/.ssh/authorized_keys.tmp" "$HOME/.ssh/authorized_keys"
  chmod 600 "$HOME/.ssh/authorized_keys"
fi

HOTKEY_PLIST="$HOME/Library/LaunchAgents/com.ghostdesk.hotkey.plist"
LC="$(command -v launchctl 2>/dev/null || true)"
[ -z "$LC" ] && [ -x /bin/launchctl ] && LC=/bin/launchctl
if [ -n "$LC" ]; then
  "$LC" bootout "gui/$(id -u)/com.ghostdesk.hotkey" >/dev/null 2>&1 || true
fi
rm -f "$HOTKEY_PLIST" /tmp/ghostdesk-hotkey.log
pkill -u "$(id -u)" -f "bin/ghostdesk-hotkey" >/dev/null 2>&1 || true
defaults delete com.apple.ScreenSharing NSAppSleepDisabled >/dev/null 2>&1 || true
rm -f "$HOME/.local/bin/ghostdesk" "$KEY_PATH" "$KEY_PATH.pub"
rm -f "$HOME"/.ghostdesk_ui_token_*(N) 2>/dev/null || true
rm -rf "$HOME/Applications/GhostDesk Sessions.app"
sudo rm -rf "$CTL_DIR"

if [ -n "$RESTORE_HOME_MODE" ] && [ "$RESTORE_HOME_MODE" != "700" ] && [ "$(stat -f '%Lp' "$HOME" 2>/dev/null)" = "700" ]; then
  chmod "$RESTORE_HOME_MODE" "$HOME" 2>/dev/null || true
  echo "Restored primary home folder permissions to $RESTORE_HOME_MODE."
fi

echo "GhostDesk uninstalled cleanly."
echo "(Monitor 0 — your original session — was never touched. Local macOS users were kept intact so no files inside their home folders are lost; delete them in System Settings -> Users & Groups if desired.)"
