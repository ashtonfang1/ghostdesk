#!/bin/zsh
set -e

REPO_DIR="$(cd "$(dirname "$0")" && pwd)"
GLOBAL_DIR="/Users/Shared/ghostdesk"
MONITORS_DIR="$GLOBAL_DIR/monitors"
KEY_PATH="$HOME/.ssh/ghostdesk_tunnel"
BIN_DIR="$HOME/.local/bin"

VD_RES="1280x720"
PROFILE="standard"
HIDPI=0
MONITOR_NAME=""
NON_INTERACTIVE=0
NO_CREATE=0
HOME_MODE_BEFORE="$(stat -f '%Lp' "$HOME" 2>/dev/null || echo 700)"
GD_VERSION="$(tr -d '[:space:]' < "$REPO_DIR/VERSION" 2>/dev/null || true)"
GD_VERSION="${GD_VERSION:-4.4.0}"

# Safe key=value reader. Never sources or evaluates the file.
env_get() {
  local file="$1" key="$2" line val
  [ -f "$file" ] || return 0
  while IFS= read -r line || [ -n "$line" ]; do
    line="${line%$'\r'}"
    case "$line" in
      "${key}="*)
        val="${line#*=}"
        val="${(Q)val}"
        printf '%s' "$val"
        return 0
        ;;
    esac
  done < "$file"
  return 0
}

usage() {
  echo "Usage: ./install.sh [--resolution <WxH|preset>] [--profile light|standard|heavy] [--hidpi] [--name \"<label>\"] [--non-interactive] [--no-create]"
  echo ""
  echo "  --resolution <spec>  Initial display for Monitor 1: 720p, 900p, 1080p, 1440p, 4k, ultrawide, or WIDTHxHEIGHT [default: 1280x720]"
  echo "  --profile <tier>     Workload tier for Monitor 1: light, standard, heavy [default: standard]"
  echo "  --hidpi              Start Monitor 1 in HiDPI mode (higher RAM cost)"
  echo "  --name \"<label>\"     Name for Monitor 1 [default: Monitor 1]"
  echo "  --no-create          Install the runtime only; do not create Monitor 1 now"
  echo "  --non-interactive    Never prompt (skip the sharing-toggle pause and make a random monitor password)"
  echo ""
  echo "GhostDesk treats your current primary desktop as Monitor 0 (read-only, protected)."
  echo "Virtual monitors 1..N are created on demand and gated strictly by live hardware RAM."
}

while [ $# -gt 0 ]; do
  case "$1" in
    --resolution|-r)
      [ $# -ge 2 ] || { echo "Error: --resolution requires a value." >&2; exit 1; }
      VD_RES="$2"
      shift 2
      ;;
    --profile|-p)
      [ $# -ge 2 ] || { echo "Error: --profile requires a value." >&2; exit 1; }
      PROFILE="$2"
      shift 2
      ;;
    --hidpi)
      HIDPI=1
      shift
      ;;
    --name)
      [ $# -ge 2 ] || { echo "Error: --name requires a value." >&2; exit 1; }
      MONITOR_NAME="$2"
      shift 2
      ;;
    --no-create)
      NO_CREATE=1
      shift
      ;;
    --non-interactive)
      NON_INTERACTIVE=1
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

if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info[0] >= 3 else 1)' >/dev/null 2>&1; then
  echo "Error: Python 3 is required for the GhostDesk RAM guard and web app."
  echo "       Run 'xcode-select --install' (or install Python 3), then re-run ./install.sh."
  exit 1
fi

parse_res() {
  local spec="$1"
  case "$spec" in
    720p|hd) VD_WIDTH=1280; VD_HEIGHT=720 ;;
    900p) VD_WIDTH=1600; VD_HEIGHT=900 ;;
    1080p|fhd) VD_WIDTH=1920; VD_HEIGHT=1080 ;;
    1440p|qhd|2k) VD_WIDTH=2560; VD_HEIGHT=1440 ;;
    4k|uhd) VD_WIDTH=3840; VD_HEIGHT=2160 ;;
    ultrawide|uw) VD_WIDTH=3440; VD_HEIGHT=1440 ;;
    *)
      if [[ "$spec" == <->x<-> ]]; then
        VD_WIDTH="${spec%%x*}"
        VD_HEIGHT="${spec#*x}"
      else
        return 1
      fi
      ;;
  esac
  VD_WIDTH=$((10#$VD_WIDTH))
  VD_HEIGHT=$((10#$VD_HEIGHT))
  if [ "$VD_WIDTH" -lt 640 ] || [ "$VD_HEIGHT" -lt 480 ] || [ "$VD_WIDTH" -gt 7680 ] || [ "$VD_HEIGHT" -gt 4320 ]; then
    return 1
  fi
  return 0
}

if ! parse_res "$VD_RES"; then
  echo "Error: Invalid resolution '$VD_RES' (use 720p, 900p, 1080p, 1440p, 4k, ultrawide, or WIDTHxHEIGHT from 640x480 to 7680x4320)."
  exit 1
fi
case "$PROFILE" in
  light|standard|heavy) ;;
  *) echo "Error: Invalid profile '$PROFILE' (use light, standard, or heavy)."; exit 1 ;;
esac

echo "== GhostDesk $GD_VERSION Installer (RAM-gated multi-monitor manager) =="

# ---- Retire legacy session LaunchAgents (data is kept and migrated below) ----
retire_legacy_launchagents() {
  local sf sname suser suid plist
  for sf in "$GLOBAL_DIR"/sessions/*/session.env(N); do
    sname="${sf:h:t}"
    suser="$(env_get "$sf" SESSION_USER)"; suser="${suser:-ghostdesk}"
    [[ "$suser" =~ ^[A-Za-z0-9_.-]+$ ]] || continue
    id "$suser" >/dev/null 2>&1 || continue
    suid="$(id -u "$suser")"
    plist="/Users/$suser/Library/LaunchAgents/com.ghostdesk.runner.$sname.plist"
    sudo launchctl bootout "gui/$suid/com.ghostdesk.runner.$sname" >/dev/null 2>&1 || true
    sudo rm -f "$plist" 2>/dev/null || true
    sudo pkill -u "$suser" -f "/Users/Shared/ghostdesk/runner.sh $sname" >/dev/null 2>&1 || true
  done
  if [ -f "$GLOBAL_DIR/config.env" ]; then
    local old_user
    old_user="$(env_get "$GLOBAL_DIR/config.env" BG_USER)"; old_user="${old_user:-ghostdesk}"
    [[ "$old_user" =~ ^[A-Za-z0-9_.-]+$ ]] || old_user="ghostdesk"
    if id "$old_user" >/dev/null 2>&1; then
      local old_uid="$(id -u "$old_user")"
      local old_plist="/Users/$old_user/Library/LaunchAgents/com.ghostdesk.runner.plist"
      sudo launchctl bootout "gui/$old_uid/com.ghostdesk.runner" >/dev/null 2>&1 || true
      sudo rm -f "$old_plist" 2>/dev/null || true
      sudo pkill -u "$old_user" -f "/Users/Shared/ghostdesk/runner.sh$" >/dev/null 2>&1 || true
    fi
  fi
}
retire_legacy_launchagents

echo "Configuring shared runtime, RAM guard, web app and monitor folders ($GLOBAL_DIR)..."
sudo mkdir -p "$GLOBAL_DIR/bin" "$GLOBAL_DIR/examples" "$GLOBAL_DIR/ui" "$MONITORS_DIR"
sudo chown "$(id -un):staff" "$MONITORS_DIR"
sudo chmod 755 "$GLOBAL_DIR" "$GLOBAL_DIR/bin" "$GLOBAL_DIR/examples" "$GLOBAL_DIR/ui"
chmod 711 "$MONITORS_DIR"

# Record the previous home mode so uninstall.sh can restore it, then block the
# isolated accounts from reading the primary user's personal files.
printf 'HOME_MODE_BEFORE=%s\n' "$HOME_MODE_BEFORE" | sudo tee "$GLOBAL_DIR/install_meta.env" >/dev/null
sudo chmod 644 "$GLOBAL_DIR/install_meta.env"
if [ "$HOME_MODE_BEFORE" != "700" ]; then
  chmod 700 "$HOME"
  echo "Locked your primary home folder to 700 (was $HOME_MODE_BEFORE) so isolated monitors cannot read personal files."
else
  echo "Primary home folder is already locked to 700."
fi

echo "Installing shared GhostDesk runtime and RAM guard..."
sudo cp "$REPO_DIR/scripts/runner.sh" "$GLOBAL_DIR/runner.sh"
sudo cp "$REPO_DIR/scripts/speed.sh" "$GLOBAL_DIR/bin/ghostdesk-speed"
sudo cp "$REPO_DIR/bin/ghostdesk" "$GLOBAL_DIR/bin/ghostdesk"
sudo cp "$REPO_DIR/scripts/ram_guard.py" "$GLOBAL_DIR/bin/ram_guard.py"
sudo cp "$REPO_DIR/scripts/automation_env.py" "$GLOBAL_DIR/bin/ghostdesk-automation"
if [ -f "$REPO_DIR/VERSION" ]; then
  sudo cp "$REPO_DIR/VERSION" "$GLOBAL_DIR/VERSION"
  sudo chmod 644 "$GLOBAL_DIR/VERSION"
fi
sudo mkdir -p "$GLOBAL_DIR/examples"
sudo cp -R "$REPO_DIR/examples/"* "$GLOBAL_DIR/examples/"
if [ -f "$REPO_DIR/examples/heartbeat_worker.py" ]; then
  sudo cp "$REPO_DIR/examples/heartbeat_worker.py" "$GLOBAL_DIR/heartbeat_worker.py"
  sudo chmod 644 "$GLOBAL_DIR/heartbeat_worker.py"
fi
sudo chmod 755 "$GLOBAL_DIR/runner.sh" "$GLOBAL_DIR/bin/ghostdesk" "$GLOBAL_DIR/bin/ghostdesk-speed" "$GLOBAL_DIR/bin/ram_guard.py" "$GLOBAL_DIR/bin/ghostdesk-automation"
sudo chmod -R a+rX "$GLOBAL_DIR/examples"

echo "Installing GhostDesk web app..."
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
  echo "Compiling GhostDesk F9 viewer lock helper..."
  if sudo clang -O2 -fobjc-arc -framework Cocoa -framework Carbon -framework ApplicationServices \
    "$REPO_DIR/src/hotkey.m" -o "$GLOBAL_DIR/bin/ghostdesk-hotkey" 2>/dev/null; then
    sudo chmod 755 "$GLOBAL_DIR/bin/ghostdesk-hotkey"
    echo "Compiled F9 viewer lock helper successfully."
  else
    echo "Note: Could not compile hotkey.m; F9 viewer toggle and cursor lock will not be installed."
  fi
  echo "Compiling GhostDesk monitor click helper (gclick)..."
  if sudo clang -O2 -framework CoreGraphics -framework ApplicationServices \
    "$REPO_DIR/src/gclick.m" -o "$GLOBAL_DIR/bin/gclick" 2>/dev/null; then
    sudo chmod 755 "$GLOBAL_DIR/bin/gclick"
    echo "Compiled monitor click helper successfully."
  else
    echo "Note: Could not compile gclick.m; 'ghostdesk click' will not work."
  fi
  echo "Compiling GhostDesk automation permission checker..."
  if sudo clang -O2 -fobjc-arc -framework Foundation -framework ApplicationServices \
    "$REPO_DIR/src/permissions.m" -o "$GLOBAL_DIR/bin/ghostdesk-permissions" 2>/dev/null; then
    sudo chmod 755 "$GLOBAL_DIR/bin/ghostdesk-permissions"
    echo "Compiled automation permission checker successfully."
  else
    echo "Note: Could not compile permissions.m; 'ghostdesk automation check' cannot read grants."
  fi
  echo "Compiling GhostDesk automation click probe..."
  if sudo clang -O2 -fobjc-arc -framework Cocoa -framework CoreGraphics -framework ApplicationServices \
    "$REPO_DIR/src/clickprobe.m" -o "$GLOBAL_DIR/bin/ghostdesk-clickprobe" 2>/dev/null; then
    sudo chmod 755 "$GLOBAL_DIR/bin/ghostdesk-clickprobe"
    echo "Compiled automation click probe successfully."
  else
    echo "Note: Could not compile clickprobe.m; 'ghostdesk automation test' will not work."
  fi
  echo "Compiling GhostDesk static wallpaper helper..."
  if sudo clang -O2 -fobjc-arc -framework Cocoa \
    "$REPO_DIR/src/wallpaper.m" -o "$GLOBAL_DIR/bin/ghostdesk-wallpaper" 2>/dev/null; then
    sudo chmod 755 "$GLOBAL_DIR/bin/ghostdesk-wallpaper"
    echo "Compiled static wallpaper helper successfully."
  else
    echo "Note: Could not compile wallpaper.m; monitor sessions will keep the default animated wallpaper."
  fi
else
  echo "Note: Xcode Command Line Tools not detected; using built-in macOS session virtual display."
  echo "      F9 viewer lock, 'ghostdesk click', automation checks/tests and the static wallpaper helper also need Xcode CLT: run 'xcode-select --install' and re-run ./install.sh."
fi

install_hotkey_agent() {
  local plist="$HOME/Library/LaunchAgents/com.ghostdesk.hotkey.plist"
  local helper="$GLOBAL_DIR/bin/ghostdesk-hotkey"
  local lc="$(command -v launchctl 2>/dev/null || true)"
  [ -z "$lc" ] && [ -x /bin/launchctl ] && lc=/bin/launchctl
  if [ ! -x "$helper" ]; then
    if [ -n "$lc" ]; then
      "$lc" bootout "gui/$(id -u)/com.ghostdesk.hotkey" >/dev/null 2>&1 || true
    fi
    rm -f "$plist"
    echo "Note: F9 viewer lock helper is not installed (compile failed or Xcode Command Line Tools missing)."
    return 0
  fi
  mkdir -p "$HOME/Library/LaunchAgents"
  if [ -n "$lc" ]; then
    "$lc" bootout "gui/$(id -u)/com.ghostdesk.hotkey" >/dev/null 2>&1 || true
  fi
  cat > "$plist" << EOF_HOTKEY_PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.ghostdesk.hotkey</string>
  <key>ProgramArguments</key>
  <array>
    <string>$helper</string>
    <string>--cli</string>
    <string>$GLOBAL_DIR/bin/ghostdesk</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <dict>
    <key>SuccessfulExit</key>
    <false/>
  </dict>
  <key>LimitLoadToSessionType</key>
  <string>Aqua</string>
  <key>StandardOutPath</key>
  <string>/tmp/ghostdesk-hotkey.log</string>
  <key>StandardErrorPath</key>
  <string>/tmp/ghostdesk-hotkey.log</string>
</dict>
</plist>
EOF_HOTKEY_PLIST
  chmod 644 "$plist"
  if [ -n "$lc" ]; then
    if ! "$lc" bootstrap "gui/$(id -u)" "$plist" >/dev/null 2>&1; then
      "$lc" load -w "$plist" >/dev/null 2>&1 || "$lc" kickstart -k "gui/$(id -u)/com.ghostdesk.hotkey" >/dev/null 2>&1 || true
    fi
  fi
  echo "Installed F9 viewer lock LaunchAgent (hide/show Screen Sharing + cursor lock)."
}
install_hotkey_agent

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
  # The GhostDesk app bundle sets this: it is the native front end, so the
  # legacy web-view shell is not needed.
  if [ "${GHOSTDESK_SKIP_LEGACY_APP:-0}" = "1" ]; then
    echo "Skipping the legacy GhostDesk Sessions web shell (native app installed)."
    return 0
  fi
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
  <string>GhostDesk</string>
  <key>CFBundleIdentifier</key>
  <string>com.ghostdesk.sessions</string>
  <key>CFBundleVersion</key>
  <string>4.4.0</string>
  <key>CFBundleShortVersionString</key>
  <string>4.4.0</string>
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
    echo "Installed GhostDesk Sessions launcher (opens the web app in your browser): $app_dir"
    echo "      (Install Xcode Command Line Tools and re-run ./install.sh for the native app window.)"
  fi
}

build_sessions_app

# Stop any old web app server so the updated UI server code is used.
stop_old_ui_server() {
  local pids=() pid cmd stopped=0
  pids=($(pgrep -u "$(id -u)" -f "session_ui_server[.]py" 2>/dev/null || true))
  for pid in $pids; do
    cmd="$(ps -p "$pid" -o command= 2>/dev/null || true)"
    [[ "$cmd" == *"session_ui_server.py"* ]] || continue
    kill "$pid" 2>/dev/null && stopped=1
  done
  if [ "$stopped" -eq 1 ]; then
    sleep 0.4
    echo "Stopped the old GhostDesk web app server so the update can load."
    echo "      Reopen GhostDesk Sessions (or run 'ghostdesk ui') to use the updated web app."
  fi
}
stop_old_ui_server

echo "Disabling App Nap for background display streaming..."
defaults write com.apple.ScreenSharing NSAppSleepDisabled -bool YES >/dev/null 2>&1 || true

# ---- Create the base virtual monitor (Monitor 1) through the RAM-gated CLI ----
existing_ids=($(for mf in "$MONITORS_DIR"/m*/monitor.env(N); do echo "${${mf:h:t}#m}"; done))
if [ "$NO_CREATE" -eq 0 ] && [ ${#existing_ids[@]} -eq 0 ]; then
  echo ""
  echo "Creating your first virtual monitor (Monitor 1) through the RAM gate..."
  create_args=(monitor create --resolution "${VD_WIDTH}x${VD_HEIGHT}" --profile "$PROFILE")
  [ "$HIDPI" -eq 1 ] && create_args+=(--hidpi)
  [ -n "$MONITOR_NAME" ] && create_args+=(--name "$MONITOR_NAME")
  [ "$NON_INTERACTIVE" -eq 1 ] && create_args+=(--random-password)
  if ! "$BIN_DIR/ghostdesk" "${create_args[@]}"; then
    echo ""
    echo "Note: Monitor 1 was not created now (RAM gate refused or account setup was cancelled)."
    echo "      You can create it later with: ghostdesk monitor create --resolution $VD_RES --profile $PROFILE"
  fi
elif [ ${#existing_ids[@]} -gt 0 ]; then
  echo "Existing virtual monitors found (${existing_ids[@]}); keeping their display settings and repairing runtime links..."
  for mid in $existing_ids; do
    "$BIN_DIR/ghostdesk" monitor repair "$mid" 2>/dev/null || true
  done
  echo "Saved display settings are kept, including automation 1920x1080 @ 60 Hz or 1366x768. Run 'ghostdesk -m <ID> speed' only if you want the lighter 1280x720 @ 30 Hz default."
fi

# ---- Best-effort migration of legacy session workspace/worker.env into Monitor 1 ----
if [ -d "$GLOBAL_DIR/sessions/general" ] && [ -d "$MONITORS_DIR/m1" ]; then
  if [ -s "$GLOBAL_DIR/sessions/general/worker.env" ] && [ ! -s "$MONITORS_DIR/m1/worker.env" ]; then
    cp -f "$GLOBAL_DIR/sessions/general/worker.env" "$MONITORS_DIR/m1/worker.env" 2>/dev/null || true
    chmod 666 "$MONITORS_DIR/m1/worker.env" 2>/dev/null || true
  fi
  if [ -d "$GLOBAL_DIR/sessions/general/workspace" ] && [ -z "$(ls -A "$MONITORS_DIR/m1/workspace" 2>/dev/null)" ]; then
    cp -R "$GLOBAL_DIR/sessions/general/workspace/." "$MONITORS_DIR/m1/workspace/" 2>/dev/null || true
    chmod -R a+rwX "$MONITORS_DIR/m1/workspace" 2>/dev/null || true
    echo "Copied the old Session 1 workspace into Monitor 1 ($MONITORS_DIR/m1/workspace)."
  fi
fi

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
"$BIN_DIR/ghostdesk" monitors
echo ""
"$BIN_DIR/ghostdesk" doctor
echo ""
if [ ${#existing_ids[@]} -gt 0 ]; then
  for mid in "${existing_ids[@]}"; do
    if "$BIN_DIR/ghostdesk" monitor password "$mid" 2>/dev/null | grep -q "Password: (not stored"; then
      echo "Monitor $mid has no login password set."
      echo "      Open the GhostDesk web app, select Monitor $mid, open More info > Login password, and set one before signing in."
      echo ""
    fi
  done
fi
echo "Installation complete!"
echo ""
echo "Existing CLI macro? One guided command creates/reuses a monitor, sets a 1x 60 Hz display at (0, 0),";
echo "guides permissions, proves clicks land, hides the viewer, and runs your macro unchanged:"
echo "  ghostdesk automation start --resolution 1920x1080 --macro /path/to/your-macro"
echo "  (use --resolution 1366x768 for lower rendering load; see docs/MAC_AUTOMATION.md)"
echo "TinyRecorder macro? Pass the .tinyrec file or --tinyrecorder; GhostDesk installs TinyRecorder in the monitor:"
echo "  ghostdesk automation start --resolution 1920x1080 --macro /path/to/MyMacro.tinyrec"
echo "  ghostdesk automation start --resolution 1920x1080 --tinyrecorder"
echo "Repeated clicks? Use your local autoclicker app (for example AutoClicker.app) in the monitor:"
echo "  ghostdesk -m 1 autoclicker"
echo "  (or include it in guided setup: ghostdesk automation start --resolution 1920x1080 --autoclicker)"
echo ""
echo "Next steps:"
echo "  0. ghostdesk -m <ID> speed    Apply the fastest monitor settings now (1280x720 @ 30 Hz or smaller,\n                                  no HiDPI, reduced visual effects, static wallpaper)"
echo "  1. source ~/.zshrc"
echo "  2. ghostdesk ui               Open the GhostDesk web app (or open -a 'GhostDesk Sessions')"
if [ -f "$MONITORS_DIR/m1/monitor.env" ] && "$BIN_DIR/ghostdesk" monitor password 1 2>/dev/null | grep -q "Password: (not stored"; then
  echo "     Select Monitor 1, open More info > Login password, and set a login password."
fi
echo "  3. ghostdesk -m 1 boot        Sign in as ghostdesk1 with its login password"
echo "  4. ghostdesk -m 1 hide        Go invisible after sign-in"
echo "     F9 hides/shows the GhostDesk viewer and locks your cursor to it while visible."
echo "     The F9 helper selects View > Adaptive Quality in Screen Sharing automatically once it is active (check with ghostdesk doctor)."
echo "     The first time you open the viewer, macOS asks for Accessibility for ghostdesk-hotkey; turn it on in System Settings -> Privacy & Security -> Accessibility."
echo "     For TinyRecorder inside a monitor: ghostdesk -m 1 tinyrecorder (installs TinyRecorder there if needed, opens Accessibility + Input Monitoring)."
echo "     For an autoclicker inside a monitor: ghostdesk -m 1 autoclicker (finds a local autoclicker app in /Applications or ~/Applications and launches it in the monitor; /Applications apps run in place, ~/Applications apps are copied in; opens Accessibility; you can also pass an app name such as \"Auto Clicker for Mac\" or --autoclicker-app PATH)."
echo "  5. ghostdesk monitor create --profile light --name \"Scratch\"   (defaults to 1280x720 @ 30 Hz)"
echo "     IDs auto-increment (1, 2, 3, ... N) with no software cap; the RAM gate keeps your Mac safe."
