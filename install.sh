#!/bin/zsh
set -e

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
GLOBAL_DIR="/Users/Shared/ghostdesk"
SESSIONS_DIR="$GLOBAL_DIR/sessions"
KEY_PATH="$HOME/.ssh/ghostdesk_tunnel"
BIN_DIR="$HOME/.local/bin"
HACKATHONTOOLS_REPO="https://github.com/ashtonfang1/hackathontools.git"

USER1=""
USER2=""
HT_SOURCE=""
VD_RES="1920x1080"
NON_INTERACTIVE=0
SINGLE_SESSION=0
HOME_MODE_BEFORE="$(stat -f '%Lp' "$HOME" 2>/dev/null || echo 700)"

usage() {
  echo "Usage: ./install.sh [--user <name>] [--user2 <name>] [--hackathontools <path>] [--resolution <WxH>] [--non-interactive] [--single-session]"
  echo ""
  echo "  --user <name>        macOS user for Session 1 (general / Whatever)  [default: ghostdesk]"
  echo "  --user2 <name>       macOS user for Session 2 (hackathontools)       [default: ghostdesk2]"
  echo "  --hackathontools <path>  Copy an existing local hackathontools folder into Session 2 (default: clone GitHub)"
  echo "  --resolution <WxH>   Initial virtual monitor size for new sessions   [default: 1920x1080]"
  echo "  --non-interactive    Never prompt; fail if a user does not exist"
  echo "  --single-session     Install only Session 1 (skip the hackathontools session)"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --user|-u)
      USER1="$2"
      shift 2
      ;;
    --user2)
      USER2="$2"
      shift 2
      ;;
    --hackathontools)
      if [ $# -lt 2 ] || [ -z "$2" ]; then
        echo "Error: --hackathontools requires a folder path (for example: --hackathontools ~/hackathontools)." >&2
        exit 1
      fi
      HT_SOURCE="$2"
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
    --single-session)
      SINGLE_SESSION=1
      shift
      ;;
    --help|-h)
      usage
      exit 0
      ;;
    *)
      usage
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

if [ -n "$HT_SOURCE" ]; then
  case "$HT_SOURCE" in
    "~"/*) HT_SOURCE="$HOME/${HT_SOURCE#\~/}" ;;
    "~") HT_SOURCE="$HOME" ;;
  esac
  if [ ! -d "$HT_SOURCE" ] || [ ! -f "$HT_SOURCE/package.json" ]; then
    echo "Error: --hackathontools '$HT_SOURCE' must be an existing folder containing package.json."
    exit 1
  fi
  HT_SOURCE="$(cd "$HT_SOURCE" && pwd)"
fi

echo "== GhostDesk Multi-Session Installer =="
if [ -z "$USER1" ]; then
  if [ "$NON_INTERACTIVE" -eq 1 ]; then
    USER1="ghostdesk"
  else
    printf "Session 1 isolated macOS username [ghostdesk]: " >/dev/tty
    read -r USER1 </dev/tty
    USER1="${USER1:-ghostdesk}"
  fi
fi
if [ "$SINGLE_SESSION" -eq 0 ] && [ -z "$USER2" ]; then
  if [ "$NON_INTERACTIVE" -eq 1 ]; then
    USER2="ghostdesk2"
  else
    printf "Session 2 (hackathontools) isolated macOS username [ghostdesk2]: " >/dev/tty
    read -r USER2 </dev/tty
    USER2="${USER2:-ghostdesk2}"
  fi
fi

for acct in "$USER1" "$USER2"; do
  [ -z "$acct" ] && continue
  if [[ ! "$acct" =~ ^[a-zA-Z][a-zA-Z0-9_-]*$ ]] || [ ${#acct} -gt 30 ]; then
    echo "Error: Invalid macOS username '$acct'. Use letters, digits, '_' or '-', starting with a letter, max 30 characters."
    exit 1
  fi
  if [ "$acct" = "$(id -un)" ]; then
    echo "Error: Isolated account ('$acct') must be separate from your primary working login ('$(id -un)')."
    exit 1
  fi
done
if [ "$SINGLE_SESSION" -eq 0 ] && [ "$USER1" = "$USER2" ]; then
  echo "Error: Session 1 and Session 2 need two different macOS users ('$USER1' and '$USER2')."
  exit 1
fi

ensure_user() {
  local uname="$1"
  local ulabel="$2"
  if ! id "$uname" >/dev/null 2>&1; then
    if [ "$NON_INTERACTIVE" -eq 1 ]; then
      echo "Error: User '$uname' does not exist and --non-interactive was specified."
      exit 1
    fi
    echo "Creating isolated macOS account '$uname' for $ulabel (requires your Mac admin password)..."
    local upass=""
    while true; do
      printf "Choose a password for '%s': " "$uname" >/dev/tty
      read -rs upass </dev/tty
      echo "" >/dev/tty
      [ -n "$upass" ] && break
      echo "Password cannot be empty."
    done
    sudo sysadminctl -addUser "$uname" -fullName "GhostDesk $ulabel" -password "$upass"
    unset upass
    sudo createhomedir -c -u "$uname" >/dev/null 2>&1 || true
  else
    echo "Using existing macOS account '$uname' for $ulabel."
  fi
}

ensure_user "$USER1" "Whatever"
if [ "$SINGLE_SESSION" -eq 0 ]; then
  ensure_user "$USER2" "Hackathon Tools"
fi

# ---- Migrate a legacy single-session install (files in the root folder) ----
if [ -f "$GLOBAL_DIR/config.env" ] && [ ! -f "$SESSIONS_DIR/general/session.env" ]; then
  OLD_BG_USER="$(source "$GLOBAL_DIR/config.env" 2>/dev/null; echo "${BG_USER:-ghostdesk}")"
  OLD_PLIST="/Users/$OLD_BG_USER/Library/LaunchAgents/com.ghostdesk.runner.plist"
  OLD_UID="$(id -u "$OLD_BG_USER" 2>/dev/null || true)"
  echo "Migrating existing single-session GhostDesk data into session 'general'..."
  if [ -n "$OLD_UID" ]; then
    sudo launchctl bootout "gui/$OLD_UID" "$OLD_PLIST" >/dev/null 2>&1 || true
    sudo pkill -u "$OLD_BG_USER" -f "/Users/Shared/ghostdesk/runner.sh$" >/dev/null 2>&1 || true
  fi
  sudo rm -f "$OLD_PLIST" 2>/dev/null || true
  sudo mkdir -p "$SESSIONS_DIR/general"
  sudo chown "$(id -un):staff" "$SESSIONS_DIR/general"
  sudo chmod 700 "$SESSIONS_DIR/general"
  for item in jobs queue workspace worker.env display.env display_state state task_cmd task.log task.pid clipboard.txt clipboard.done peek.png peek.done record.mov record.done exec.out exec.done vdisplay.pid runner.log; do
    if [ -e "$GLOBAL_DIR/$item" ]; then
      sudo mv "$GLOBAL_DIR/$item" "$SESSIONS_DIR/general/" 2>/dev/null || true
    fi
  done
  sudo chown -R "$(id -un):staff" "$SESSIONS_DIR/general" 2>/dev/null || true
  sudo rm -f "$GLOBAL_DIR/config.env" 2>/dev/null || true
  echo "Migration complete."
fi

echo "Configuring shared runtime, UI and session folders ($GLOBAL_DIR)..."
sudo mkdir -p "$GLOBAL_DIR/bin" "$GLOBAL_DIR/examples" "$GLOBAL_DIR/ui" "$SESSIONS_DIR"
sudo chown "$(id -un):staff" "$SESSIONS_DIR"
sudo chmod 755 "$GLOBAL_DIR" "$GLOBAL_DIR/bin" "$GLOBAL_DIR/examples" "$GLOBAL_DIR/ui"
chmod 711 "$SESSIONS_DIR"

# Record the previous home mode so uninstall.sh can restore it, then block the
# isolated accounts from reading the primary user's personal files.
printf 'HOME_MODE_BEFORE=%s\n' "$HOME_MODE_BEFORE" | sudo tee "$GLOBAL_DIR/install_meta.env" >/dev/null
sudo chmod 644 "$GLOBAL_DIR/install_meta.env"
if [ "$HOME_MODE_BEFORE" != "700" ]; then
  chmod 700 "$HOME"
  echo "Locked your primary home folder to 700 (was $HOME_MODE_BEFORE) so isolated sessions cannot read personal files."
else
  echo "Primary home folder is already locked to 700."
fi

echo "Installing shared GhostDesk runtime..."
sudo cp "$REPO_DIR/scripts/runner.sh" "$GLOBAL_DIR/runner.sh"
sudo cp "$REPO_DIR/bin/ghostdesk" "$GLOBAL_DIR/bin/ghostdesk"
sudo mkdir -p "$GLOBAL_DIR/examples"
sudo cp -R "$REPO_DIR/examples/"* "$GLOBAL_DIR/examples/"
sudo cp "$REPO_DIR/examples/heartbeat_worker.py" "$GLOBAL_DIR/heartbeat_worker.py"
sudo chmod 755 "$GLOBAL_DIR/runner.sh" "$GLOBAL_DIR/bin/ghostdesk"
sudo chmod -R a+rX "$GLOBAL_DIR/examples"
sudo chmod 644 "$GLOBAL_DIR/heartbeat_worker.py"

echo "Installing Session Switcher UI..."
sudo rm -rf "$GLOBAL_DIR/ui"
sudo mkdir -p "$GLOBAL_DIR/ui"
sudo cp -R "$REPO_DIR/ui/"* "$GLOBAL_DIR/ui/"
sudo chmod -R a+rX "$GLOBAL_DIR/ui"
sudo chmod 755 "$GLOBAL_DIR/ui/session_ui_server.py"

if command -v clang >/dev/null 2>&1 && xcrun --show-sdk-path >/dev/null 2>&1; then
  echo "Compiling native CGVirtualDisplay monitor daemon (vdisplay)..."
  if sudo clang -O2 -fobjc-arc -framework Foundation -framework CoreGraphics \
    "$REPO_DIR/src/vdisplay.m" -o "$GLOBAL_DIR/bin/vdisplay" 2>/dev/null; then
    sudo chmod 755 "$GLOBAL_DIR/bin/vdisplay"
    echo "Compiled native virtual monitor binary successfully."
  else
    echo "Note: Could not compile vdisplay.m; falling back to built-in macOS session virtual display."
  fi
else
  echo "Note: Xcode Command Line Tools not detected; using built-in macOS session virtual display."
  echo "      (Optional: run 'xcode-select --install' and re-run ./install.sh for custom virtual monitor resolutions.)"
fi

setup_session() {
  local sname="$1"
  local suser="$2"
  local slabel="$3"
  local snum="$4"
  local sport="$5"
  local sdir="$SESSIONS_DIR/$sname"
  local login_user="$(id -un)"
  local acl_ok=0
  local acl_rights="read,write,execute,delete,append,readattr,writeattr,readextattr,writeextattr,list,search,add_file,add_subdirectory,delete_child,file_inherit,directory_inherit"
  echo "Configuring session '$sname' ($slabel) for macOS user '$suser'..."

  # Each session folder is owned by you and accessible only to you and that
  # session's isolated user (mode 700 + an ACL). The other session's user
  # cannot enter, list, read, or write it.
  mkdir -p "$sdir" "$sdir/jobs" "$sdir/queue" "$sdir/workspace"
  sudo chown -R "$login_user:staff" "$sdir"
  chmod 700 "$sdir"
  if sudo chmod -R +a "$suser allow $acl_rights" "$sdir" 2>/dev/null && \
     sudo -u "$suser" test -r "$sdir" -a -w "$sdir" -a -x "$sdir" 2>/dev/null; then
    acl_ok=1
    echo "  Session folder is private (700 + ACL for '$login_user' and '$suser')."
  else
    echo "  Note: Could not set per-session ACL on this system; using shared folder permissions for '$sname'."
    chmod -R a+rwX "$sdir" 2>/dev/null || sudo chmod -R a+rwX "$sdir"
  fi

  umask 002
  cat > "$sdir/session.env" << EOF_SESSION
SESSION_NAME="$sname"
SESSION_LABEL="$slabel"
SESSION_NUMBER="$snum"
SESSION_USER="$suser"
SESSION_TUNNEL_PORT="$sport"
BG_USER="$suser"
EOF_SESSION
  chmod 644 "$sdir/session.env"
  if [ ! -f "$sdir/display.env" ]; then
    cat > "$sdir/display.env" << EOF_DISP
VD_WIDTH=$INIT_W
VD_HEIGHT=$INIT_H
VD_REFRESH=60
VD_HIDPI=0
EOF_DISP
  fi
  local hb_cmd="/usr/bin/python3 $GLOBAL_DIR/heartbeat_worker.py"
  if [ ! -f "$sdir/jobs/default.cmd" ]; then
    echo "$hb_cmd" > "$sdir/jobs/default.cmd"
    echo "$hb_cmd" > "$sdir/task_cmd"
  fi
  if [ "$sname" = "hackathontools" ] && [ ! -f "$sdir/jobs/devlogs.cmd" ]; then
    echo "cd $sdir/workspace/hackathontools && npm run devlogs" > "$sdir/jobs/devlogs.cmd"
    echo "STOPPED" > "$sdir/jobs/devlogs.state"
  fi
  touch "$sdir/jobs/default.log" "$sdir/jobs/default.state" "$sdir/state" "$sdir/display_state" \
    "$sdir/worker.env" "$sdir/task.log" "$sdir/runner.log"
  chmod 666 "$sdir/display.env" "$sdir/task_cmd" "$sdir/jobs/default.cmd" "$sdir/jobs/default.log" \
    "$sdir/jobs/default.state" "$sdir/state" "$sdir/display_state" "$sdir/worker.env" "$sdir/task.log" \
    "$sdir/runner.log" 2>/dev/null || true
  if [ -f "$sdir/jobs/devlogs.cmd" ]; then
    chmod 666 "$sdir/jobs/devlogs.cmd" "$sdir/jobs/devlogs.state" 2>/dev/null || true
  fi
  if [ "$acl_ok" -eq 1 ] && ! sudo -u "$suser" test -r "$sdir/session.env" -a -w "$sdir/jobs" -a -w "$sdir/queue" -a -w "$sdir/workspace" 2>/dev/null; then
    echo "  Note: ACL inheritance check failed; widening permissions for '$sname' so its session still works."
    chmod -R a+rwX "$sdir" 2>/dev/null || sudo chmod -R a+rwX "$sdir"
  fi
}

fetch_hackathontools() {
  local sdir="$1"
  local ht_dir="$sdir/workspace/hackathontools"
  if [ -f "$ht_dir/package.json" ]; then
    echo "hackathontools is already in the session 2 workspace."
    return 0
  fi
  if [ -n "$HT_SOURCE" ]; then
    rm -rf "$ht_dir"
    mkdir -p "$ht_dir"
    cp -R "$HT_SOURCE/." "$ht_dir/"
    echo "Copied local hackathontools from $HT_SOURCE into Session 2: $ht_dir"
    if [ -f "$ht_dir/.env.example" ] && [ ! -f "$ht_dir/.env" ]; then
      cp "$ht_dir/.env.example" "$ht_dir/.env"
    fi
    chmod -R a+rwX "$ht_dir" 2>/dev/null || true
    echo "hackathontools is ready in session 2: $ht_dir"
    return 0
  fi
  if command -v git >/dev/null 2>&1; then
    rm -rf "$ht_dir"
    if git clone --depth 1 "$HACKATHONTOOLS_REPO" "$ht_dir" >/dev/null 2>&1; then
      echo "Cloned hackathontools into: $ht_dir"
    else
      echo "Note: Could not clone $HACKATHONTOOLS_REPO now. Clone it inside session 2 later."
      return 0
    fi
  else
    echo "Note: git not found. Install Xcode Command Line Tools, then clone $HACKATHONTOOLS_REPO inside session 2."
    return 0
  fi
  # If the repository only contains an uploaded zip, unpack the newest one in place.
  if [ ! -f "$ht_dir/package.json" ]; then
    local zips zpath=""
    zips=("$ht_dir"/*.zip(N))
    if [ ${#zips[@]} -gt 0 ]; then
      zpath="$(ls -t "${zips[@]}" 2>/dev/null | head -n 1)"
    fi
    if [ -n "$zpath" ]; then
      echo "Unpacking $(basename "$zpath") inside the session 2 workspace..."
      unzip -q -o "$zpath" -d "$ht_dir/_unzip" >/dev/null 2>&1 || true
      if [ -f "$ht_dir/_unzip/hackathontools/package.json" ]; then
        cp -R "$ht_dir/_unzip/hackathontools/." "$ht_dir/"
      fi
      rm -rf "$ht_dir/_unzip"
    fi
  fi
  if [ -f "$ht_dir/.env.example" ] && [ ! -f "$ht_dir/.env" ]; then
    cp "$ht_dir/.env.example" "$ht_dir/.env"
  fi
  chmod -R a+rwX "$ht_dir" 2>/dev/null || true
  if [ -f "$ht_dir/package.json" ]; then
    echo "hackathontools is ready in session 2: $ht_dir"
  else
    echo "Note: hackathontools files were not found after cloning. Check $HACKATHONTOOLS_REPO and re-run ./install.sh."
  fi
}

setup_session "general" "$USER1" "Whatever" "1" "5901"
if [ "$SINGLE_SESSION" -eq 0 ]; then
  setup_session "hackathontools" "$USER2" "Hackathon Tools" "2" "5902"
  fetch_hackathontools "$SESSIONS_DIR/hackathontools"
fi

if [ ! -f "$GLOBAL_DIR/default_session" ]; then
  printf 'general\n' | sudo tee "$GLOBAL_DIR/default_session" >/dev/null
  sudo chmod 666 "$GLOBAL_DIR/default_session"
fi

install_launchagent() {
  local sname="$1"
  local suser="$2"
  local sdir="$SESSIONS_DIR/$sname"
  local plist_dir="/Users/$suser/Library/LaunchAgents"
  local plist="$plist_dir/com.ghostdesk.runner.$sname.plist"
  local old_plist="$plist_dir/com.ghostdesk.runner.plist"
  if [ ! -d "/Users/$suser/Library" ]; then
    sudo mkdir -p "/Users/$suser/Library"
    sudo chown "$suser":staff "/Users/$suser/Library"
  fi
  sudo mkdir -p "$plist_dir"
  echo "Installing Aqua LaunchAgent inside '$suser' for session '$sname'..."
  sudo tee "$plist" >/dev/null << EOF_PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.ghostdesk.runner.$sname</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/zsh</string>
    <string>$GLOBAL_DIR/runner.sh</string>
    <string>$sname</string>
  </array>
  <key>LimitLoadToSessionType</key>
  <string>Aqua</string>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>$sdir/runner.log</string>
  <key>StandardErrorPath</key>
  <string>$sdir/runner.log</string>
</dict>
</plist>
EOF_PLIST
  sudo chown -R "$suser":staff "$plist_dir"
  sudo chmod 644 "$plist"
  local uid
  uid="$(id -u "$suser")"
  if sudo launchctl print "gui/$uid" >/dev/null 2>&1; then
    sudo launchctl bootout "gui/$uid" "$old_plist" >/dev/null 2>&1 || true
    sudo rm -f "$old_plist"
    sudo launchctl bootout "gui/$uid" "$plist" >/dev/null 2>&1 || true
    sudo launchctl bootstrap "gui/$uid" "$plist" >/dev/null 2>&1 || true
  fi
}

install_launchagent "general" "$USER1"
if [ "$SINGLE_SESSION" -eq 0 ]; then
  install_launchagent "hackathontools" "$USER2"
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
ln -sf "$GLOBAL_DIR/bin/ghostdesk" "$BIN_DIR/ghostdesk"
grep -q 'export PATH="$HOME/.local/bin:$PATH"' "$HOME/.zshrc" 2>/dev/null || \
  echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.zshrc"
export PATH="$BIN_DIR:$PATH"

build_sessions_app() {
  local app_dir="$HOME/Applications/GhostDesk Sessions.app"
  local res_dir="$app_dir/Contents/Resources"
  local macos_dir="$app_dir/Contents/MacOS"
  mkdir -p "$macos_dir" "$res_dir/ui"
  cp -R "$REPO_DIR/ui/"* "$res_dir/ui/"
  rm -f "$res_dir/ui/assets/AppIcon.icns"
  if [ -f "$REPO_DIR/ui/assets/AppIcon.icns" ]; then
    cp "$REPO_DIR/ui/assets/AppIcon.icns" "$res_dir/AppIcon.icns"
  fi
  cat > "$app_dir/Contents/Info.plist" << 'EOF_APP_PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>GhostDesk Sessions</string>
  <key>CFBundleDisplayName</key>
  <string>GhostDesk Sessions</string>
  <key>CFBundleIdentifier</key>
  <string>com.ghostdesk.sessions</string>
  <key>CFBundleVersion</key>
  <string>3.3.0</string>
  <key>CFBundleShortVersionString</key>
  <string>3.3.0</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleExecutable</key>
  <string>GhostDeskSessions</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>LSMinimumSystemVersion</key>
  <string>12.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSAppTransportSecurity</key>
  <dict>
    <key>NSAllowsLocalNetworking</key>
    <true/>
  </dict>
</dict>
</plist>
EOF_APP_PLIST
  if command -v clang >/dev/null 2>&1 && xcrun --show-sdk-path >/dev/null 2>&1 && \
     clang -O2 -fobjc-arc -framework Cocoa -framework WebKit "$REPO_DIR/src/sessionui.m" -o "$macos_dir/GhostDeskSessions" 2>/dev/null; then
    chmod 755 "$macos_dir/GhostDeskSessions"
    echo "Built native GhostDesk Sessions app: $app_dir"
  else
    cat > "$macos_dir/GhostDeskSessions" << 'EOF_APP_LAUNCHER'
#!/bin/zsh
TOKEN_FILE="$HOME/.ghostdesk_ui_token_4780"
if ! curl -s -m 1 http://127.0.0.1:4780/api/health 2>/dev/null | grep -q '"ghostdesk-ui"'; then
  nohup "$HOME/.local/bin/ghostdesk" ui --no-open >/dev/null 2>&1 &
  for _ in {1..30}; do
    [ -s "$TOKEN_FILE" ] && break
    sleep 0.2
  done
fi
TOKEN="$(tr -d '[:space:]' < "$TOKEN_FILE" 2>/dev/null)"
if [ -n "$TOKEN" ]; then
  open "http://127.0.0.1:4780/?token=${TOKEN}"
else
  open "http://127.0.0.1:4780/"
fi
EOF_APP_LAUNCHER
    chmod 755 "$macos_dir/GhostDeskSessions"
    echo "Installed GhostDesk Sessions launcher (opens the Session Switcher in your browser): $app_dir"
    echo "      (Install Xcode Command Line Tools and re-run ./install.sh for the native app window.)"
  fi
}

build_sessions_app

echo "Disabling App Nap for background display streaming..."
defaults write com.apple.ScreenSharing NSAppSleepDisabled -bool YES >/dev/null 2>&1 || true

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
"$BIN_DIR/ghostdesk" sessions
echo ""
"$BIN_DIR/ghostdesk" doctor
echo ""
echo "Installation complete!"
echo "Next steps:"
echo "  1. source ~/.zshrc"
echo "  2. ghostdesk boot-all"
echo "     Sign in as '$USER1' (Session 1) and choose 'Log in as yourself'."
if [ "$SINGLE_SESSION" -eq 0 ]; then
  echo "     Sign in as '$USER2' (Session 2, hackathontools) and choose 'Log in as yourself'."
fi
echo "  3. ghostdesk hide"
echo "  4. open -a 'GhostDesk Sessions'    (or run: ghostdesk ui)"
echo "     The app previews every session. Browsing never changes a session until you click 'Open screen'."
