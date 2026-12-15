#!/bin/zsh
set -e

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
CTL_DIR="/Users/Shared/ghostdesk"
KEY_PATH="$HOME/.ssh/ghostdesk_tunnel"
BIN_DIR="$HOME/.local/bin"

BG_USER=""
VD_RES="1920x1080"
NON_INTERACTIVE=0
HOME_MODE_BEFORE="$(stat -f '%Lp' "$HOME" 2>/dev/null || echo 700)"

while [ $# -gt 0 ]; do
  case "$1" in
    --user|-u)
      BG_USER="$2"
      shift 2
      ;;
    --resolution|-r)
      VD_RES="$2"
      shift 2
      ;;
    --non-interactive)
      NON_INTERACTIVE=1
      shift
      ;;
    *)
      echo "Usage: ./install.sh [--user <username>] [--resolution <WxH>] [--non-interactive]"
      exit 1
      ;;
  esac
done

if [ "$(uname -s)" != "Darwin" ]; then
  echo "Error: GhostDesk requires macOS (Darwin)."
  exit 1
fi

if [[ ! "$VD_RES" =~ ^([0-9]+)x([0-9]+)$ ]]; then
  echo "Error: Invalid resolution '$VD_RES' (expected WIDTHxHEIGHT, e.g. 1920x1080)."
  exit 1
fi
INIT_W="${match[1]}"
INIT_H="${match[2]}"

echo "== GhostDesk Separate Virtual Monitor Installer =="
if [ -z "$BG_USER" ]; then
  if [ "$NON_INTERACTIVE" -eq 1 ]; then
    BG_USER="ghostdesk"
  else
    printf "Isolated macOS account username [ghostdesk]: " >/dev/tty
    read -r BG_USER </dev/tty
    BG_USER="${BG_USER:-ghostdesk}"
  fi
fi

if [ "$BG_USER" = "$(id -un)" ]; then
  echo "Error: Isolated account ('$BG_USER') must be separate from your primary working login ('$(id -un)')."
  exit 1
fi

if ! id "$BG_USER" >/dev/null 2>&1; then
  if [ "$NON_INTERACTIVE" -eq 1 ]; then
    echo "Error: User '$BG_USER' does not exist and --non-interactive was specified."
    exit 1
  fi
  echo "Creating isolated macOS account '$BG_USER' (requires your Mac admin password)..."
  while true; do
    printf "Choose a password for '%s': " "$BG_USER" >/dev/tty
    read -rs BG_PASS </dev/tty
    echo "" >/dev/tty
    [ -n "$BG_PASS" ] && break
    echo "Password cannot be empty."
  done
  sudo sysadminctl -addUser "$BG_USER" -fullName "GhostDesk Monitor" -password "$BG_PASS"
  unset BG_PASS
  sudo createhomedir -c -u "$BG_USER" >/dev/null 2>&1 || true
else
  echo "Using existing macOS account '$BG_USER'."
fi

echo "Configuring shared IPC, multi-job queue & workspace ($CTL_DIR)..."
sudo mkdir -p "$CTL_DIR/bin" "$CTL_DIR/jobs" "$CTL_DIR/queue" "$CTL_DIR/workspace" "$CTL_DIR/examples"
sudo chmod 777 "$CTL_DIR" "$CTL_DIR/jobs" "$CTL_DIR/queue" "$CTL_DIR/workspace"
sudo chmod 755 "$CTL_DIR/bin" "$CTL_DIR/examples"

# Record the previous home mode so uninstall.sh can restore it, then block the
# isolated account from reading the primary user's personal files.
printf 'HOME_MODE_BEFORE=%s\n' "$HOME_MODE_BEFORE" | sudo tee "$CTL_DIR/install_meta.env" >/dev/null
sudo chmod 644 "$CTL_DIR/install_meta.env"
if [ "$HOME_MODE_BEFORE" != "700" ]; then
  chmod 700 "$HOME"
  echo "Locked your primary home folder to 700 (was $HOME_MODE_BEFORE) so '$BG_USER' cannot read personal files."
else
  echo "Primary home folder is already locked to 700."
fi

sudo cp "$REPO_DIR/scripts/runner.sh" "$CTL_DIR/runner.sh"
sudo cp -R "$REPO_DIR/examples/"* "$CTL_DIR/examples/"
sudo cp "$REPO_DIR/examples/heartbeat_worker.py" "$CTL_DIR/heartbeat_worker.py"
sudo chmod 755 "$CTL_DIR/runner.sh"
sudo chmod -R a+rX "$CTL_DIR/examples"
sudo chmod 644 "$CTL_DIR/heartbeat_worker.py"

if command -v clang >/dev/null 2>&1 && xcrun --show-sdk-path >/dev/null 2>&1; then
  echo "Compiling native CGVirtualDisplay monitor daemon (vdisplay)..."
  if sudo clang -O2 -fobjc-arc -framework Foundation -framework CoreGraphics \
    "$REPO_DIR/src/vdisplay.m" -o "$CTL_DIR/bin/vdisplay" 2>/dev/null; then
    sudo chmod 755 "$CTL_DIR/bin/vdisplay"
    echo "Compiled native virtual monitor binary successfully."
  else
    echo "Note: Could not compile vdisplay.m; falling back to built-in macOS session virtual display."
  fi
else
  echo "Note: Xcode Command Line Tools not detected; using built-in macOS session virtual display."
  echo "      (Optional: run 'xcode-select --install' and re-run ./install.sh for custom virtual monitor resolutions.)"
fi

umask 000
echo "BG_USER=\"$BG_USER\"" > "$CTL_DIR/config.env"
if [ ! -f "$CTL_DIR/display.env" ]; then
  cat << EOF_DISP > "$CTL_DIR/display.env"
VD_WIDTH=$INIT_W
VD_HEIGHT=$INIT_H
VD_REFRESH=60
VD_HIDPI=0
EOF_DISP
fi
if [ ! -f "$CTL_DIR/jobs/default.cmd" ]; then
  echo "/usr/bin/python3 $CTL_DIR/heartbeat_worker.py" > "$CTL_DIR/jobs/default.cmd"
  echo "/usr/bin/python3 $CTL_DIR/heartbeat_worker.py" > "$CTL_DIR/task_cmd"
fi
touch "$CTL_DIR/jobs/default.log" "$CTL_DIR/jobs/default.state" "$CTL_DIR/state" "$CTL_DIR/display_state" "$CTL_DIR/worker.env"
chmod 666 "$CTL_DIR/config.env" "$CTL_DIR/display.env" "$CTL_DIR/task_cmd" \
  "$CTL_DIR/jobs/default.cmd" "$CTL_DIR/jobs/default.log" "$CTL_DIR/jobs/default.state" \
  "$CTL_DIR/state" "$CTL_DIR/display_state" "$CTL_DIR/worker.env"

echo "Disabling App Nap for background display streaming..."
defaults write com.apple.ScreenSharing NSAppSleepDisabled -bool YES >/dev/null 2>&1 || true

echo "Installing Aqua LaunchAgent inside '$BG_USER'..."
BG_LAUNCH_DIR="/Users/$BG_USER/Library/LaunchAgents"
PLIST_PATH="$BG_LAUNCH_DIR/com.ghostdesk.runner.plist"
if [ ! -d "/Users/$BG_USER/Library" ]; then
  sudo mkdir -p "/Users/$BG_USER/Library"
  sudo chown "$BG_USER":staff "/Users/$BG_USER/Library"
fi
sudo mkdir -p "$BG_LAUNCH_DIR"
sudo tee "$PLIST_PATH" >/dev/null << 'EOF_PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.ghostdesk.runner</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/zsh</string>
    <string>/Users/Shared/ghostdesk/runner.sh</string>
  </array>
  <key>LimitLoadToSessionType</key>
  <string>Aqua</string>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>/Users/Shared/ghostdesk/runner.log</string>
  <key>StandardErrorPath</key>
  <string>/Users/Shared/ghostdesk/runner.log</string>
</dict>
</plist>
EOF_PLIST
sudo chown -R "$BG_USER":staff "$BG_LAUNCH_DIR"
sudo chmod 644 "$PLIST_PATH"

BG_UID="$(id -u "$BG_USER")"
if sudo launchctl print "gui/$BG_UID" >/dev/null 2>&1; then
  sudo launchctl bootout "gui/$BG_UID" "$PLIST_PATH" >/dev/null 2>&1 || true
  sudo launchctl bootstrap "gui/$BG_UID" "$PLIST_PATH" >/dev/null 2>&1 || true
fi

echo "Configuring passwordless loopback SSH tunnel key..."
mkdir -p "$HOME/.ssh" && chmod 700 "$HOME/.ssh"
if [ ! -f "$KEY_PATH" ]; then
  ssh-keygen -t ed25519 -f "$KEY_PATH" -N "" -C "ghostdesk-loopback-tunnel" -q
fi
chmod 600 "$KEY_PATH"
PUB_KEY="$(cat "$KEY_PATH.pub")"
touch "$HOME/.ssh/authorized_keys" && chmod 600 "$HOME/.ssh/authorized_keys"
grep -qxF "$PUB_KEY" "$HOME/.ssh/authorized_keys" || echo "$PUB_KEY" >> "$HOME/.ssh/authorized_keys"

echo "Installing 'ghostdesk' CLI into $BIN_DIR..."
mkdir -p "$BIN_DIR"
cp "$REPO_DIR/bin/ghostdesk" "$BIN_DIR/ghostdesk"
chmod 755 "$BIN_DIR/ghostdesk"
grep -q 'export PATH="$HOME/.local/bin:$PATH"' "$HOME/.zshrc" 2>/dev/null || \
  echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.zshrc"
export PATH="$BIN_DIR:$PATH"

if [ "$NON_INTERACTIVE" -eq 0 ]; then
  if ! nc -z localhost 22 >/dev/null 2>&1 || ! nc -z localhost 5900 >/dev/null 2>&1; then
    echo ""
    echo "ACTION REQUIRED: Enable 'Remote Login' and 'Screen Sharing' in System Settings -> General -> Sharing."
    open "x-apple.systempreferences:com.apple.Sharing-Settings.extension" 2>/dev/null || true
    printf "Press Enter once both toggles are ON... " >/dev/tty
    read -r _ </dev/tty
  fi
fi

echo ""
"$BIN_DIR/ghostdesk" doctor
echo ""
echo "Installation complete!"
echo "Next steps:"
echo "  1. source ~/.zshrc"
echo "  2. ghostdesk boot       (sign into '$BG_USER' and select 'Log in as yourself')"
echo "  3. ghostdesk hide       (make viewer completely invisible on your primary screen)"
echo "  4. ghostdesk start      (test default job, then try 'ghostdesk peek --open')"
