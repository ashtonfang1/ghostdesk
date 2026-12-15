#!/bin/zsh
CTL_DIR="/Users/Shared/ghostdesk"
[ -f "$CTL_DIR/config.env" ] && source "$CTL_DIR/config.env"
BG_USER="${BG_USER:-ghostdesk}"
KEY_PATH="$HOME/.ssh/ghostdesk_tunnel"

RESTORE_HOME_MODE=""
if [ -f "$CTL_DIR/install_meta.env" ]; then
  source "$CTL_DIR/install_meta.env"
  RESTORE_HOME_MODE="${HOME_MODE_BEFORE:-}"
fi

echo "== Uninstalling GhostDesk =="
"$HOME/.local/bin/ghostdesk" shutdown 2>/dev/null || true

if id "$BG_USER" >/dev/null 2>&1; then
  BG_UID="$(id -u "$BG_USER")"
  PLIST_PATH="/Users/$BG_USER/Library/LaunchAgents/com.ghostdesk.runner.plist"
  sudo launchctl bootout "gui/$BG_UID" "$PLIST_PATH" 2>/dev/null || true
  sudo rm -f "$PLIST_PATH"
fi

if [ -f "$KEY_PATH.pub" ] && [ -f "$HOME/.ssh/authorized_keys" ]; then
  PUB_KEY="$(cat "$KEY_PATH.pub")"
  grep -vxF "$PUB_KEY" "$HOME/.ssh/authorized_keys" > "$HOME/.ssh/authorized_keys.tmp" || true
  mv "$HOME/.ssh/authorized_keys.tmp" "$HOME/.ssh/authorized_keys"
  chmod 600 "$HOME/.ssh/authorized_keys"
fi

defaults delete com.apple.ScreenSharing NSAppSleepDisabled >/dev/null 2>&1 || true
rm -f "$HOME/.local/bin/ghostdesk" "$KEY_PATH" "$KEY_PATH.pub"
sudo rm -rf "$CTL_DIR"

if [ -n "$RESTORE_HOME_MODE" ] && [ "$RESTORE_HOME_MODE" != "700" ] && [ "$(stat -f '%Lp' "$HOME" 2>/dev/null)" = "700" ]; then
  chmod "$RESTORE_HOME_MODE" "$HOME" 2>/dev/null || true
  echo "Restored primary home folder permissions to $RESTORE_HOME_MODE."
fi

echo "GhostDesk uninstalled cleanly."
echo "(Local macOS user '$BG_USER' was kept intact so no files inside /Users/$BG_USER are lost; delete it in System Settings -> Users & Groups if desired.)"
