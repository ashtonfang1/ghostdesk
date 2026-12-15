#!/bin/zsh
CTL_DIR="/Users/Shared/ghostdesk"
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

for sf in "$CTL_DIR"/sessions/*/session.env(N); do
  SESSION_NAME=""
  SESSION_USER=""
  source "$sf" 2>/dev/null || true
  SNAME="${SESSION_NAME:-${sf:h:t}}"
  SUSR="${SESSION_USER:-ghostdesk}"
  if id "$SUSR" >/dev/null 2>&1; then
    SUID="$(id -u "$SUSR")"
    PLIST="/Users/$SUSR/Library/LaunchAgents/com.ghostdesk.runner.$SNAME.plist"
    sudo launchctl bootout "gui/$SUID" "$PLIST" 2>/dev/null || true
    sudo rm -f "$PLIST"
    sudo pkill -u "$SUSR" -f "/Users/Shared/ghostdesk/runner.sh $SNAME" 2>/dev/null || true
  fi
done

if [ -n "$LEGACY_USER" ] && id "$LEGACY_USER" >/dev/null 2>&1; then
  LUID="$(id -u "$LEGACY_USER")"
  LPLIST="/Users/$LEGACY_USER/Library/LaunchAgents/com.ghostdesk.runner.plist"
  sudo launchctl bootout "gui/$LUID" "$LPLIST" 2>/dev/null || true
  sudo rm -f "$LPLIST"
  sudo pkill -u "$LEGACY_USER" -f "/Users/Shared/ghostdesk/runner.sh$" 2>/dev/null || true
fi

if [ -f "$KEY_PATH.pub" ] && [ -f "$HOME/.ssh/authorized_keys" ]; then
  PUB_KEY="$(cat "$KEY_PATH.pub")"
  grep -vxF "$PUB_KEY" "$HOME/.ssh/authorized_keys" > "$HOME/.ssh/authorized_keys.tmp" || true
  mv "$HOME/.ssh/authorized_keys.tmp" "$HOME/.ssh/authorized_keys"
  chmod 600 "$HOME/.ssh/authorized_keys"
fi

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
echo "(Local macOS users were kept intact so no files inside their home folders are lost; delete them in System Settings -> Users & Groups if desired.)"
