#!/bin/zsh
# GhostDesk Isolated Monitor Session Daemon (runner.sh)
# Bound strictly to a background macOS user's Aqua GUI session via LaunchAgent.
# Usage: runner.sh m<ID>   (legacy: runner.sh <session-name>, or no argument for old root layout)

umask 000
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$HOME/.local/bin:$PATH"

GLOBAL_DIR="${GHOSTDESK_GLOBAL_DIR:-/Users/Shared/ghostdesk}"
MONITOR_KEY=""
MONITOR_ID=""
CTL_DIR=""

if [ -n "${1:-}" ]; then
  if [[ "$1" == m<-> ]]; then
    MONITOR_KEY="$1"
    MONITOR_ID="${MONITOR_KEY#m}"
    CTL_DIR="$GLOBAL_DIR/monitors/$MONITOR_KEY"
    if [ -f "$CTL_DIR/monitor.env" ]; then
      source "$CTL_DIR/monitor.env" 2>/dev/null || true
    fi
  else
    SESSION_NAME="${1//[^a-zA-Z0-9_-]/}"
    CTL_DIR="$GLOBAL_DIR/sessions/$SESSION_NAME"
    if [ -f "$CTL_DIR/session.env" ]; then
      source "$CTL_DIR/session.env" 2>/dev/null || true
    fi
    MONITOR_KEY="$SESSION_NAME"
  fi
else
  CTL_DIR="$GLOBAL_DIR"   # legacy single-session layout
fi
MONITOR_KEY="${MONITOR_KEY:-${CTL_DIR:t}}"
JOBS_DIR="$CTL_DIR/jobs"
WORKSPACE_DIR="$CTL_DIR/workspace"
WORKER_ENV="$CTL_DIR/worker.env"

CMD_QUEUE_DIR="$CTL_DIR/queue"
DISPLAY_ENV="$CTL_DIR/display.env"
DISPLAY_STATE="$CTL_DIR/display_state"
VDISPLAY_BIN="$GLOBAL_DIR/bin/vdisplay"
VDISPLAY_PID_FILE="$CTL_DIR/vdisplay.pid"
RUNNER_PID_FILE="$CTL_DIR/runner.pid"

EXEC_OUT="$CTL_DIR/exec.out"
EXEC_DONE="$CTL_DIR/exec.done"
PEEK_FILE="$CTL_DIR/peek.png"
PEEK_DONE="$CTL_DIR/peek.done"
REC_FILE="$CTL_DIR/record.mov"
REC_DONE="$CTL_DIR/record.done"
CLIP_FILE="$CTL_DIR/clipboard.txt"
CLIP_DONE="$CTL_DIR/clipboard.done"

DEFAULT_STATE_FILE="$CTL_DIR/state"
DEFAULT_PID_FILE="$CTL_DIR/task.pid"
DEFAULT_LOG_FILE="$CTL_DIR/task.log"
DEFAULT_CMD_FILE="$CTL_DIR/task_cmd"

mkdir -p "$CTL_DIR" "$JOBS_DIR" "$WORKSPACE_DIR" "$CMD_QUEUE_DIR"
echo "$$" > "$RUNNER_PID_FILE" 2>/dev/null || true
chmod 666 "$RUNNER_PID_FILE" 2>/dev/null || true

defaults write NSGlobalDomain NSAppSleepDisabled -bool YES >/dev/null 2>&1 || true
defaults -currentHost write com.apple.screensaver idleTime 0 >/dev/null 2>&1 || true

# Faster monitor session: less transparency/motion, no window/Dock/Space
# animations. Best-effort; the runner still works if the helper is missing.
if [ -x "$GLOBAL_DIR/bin/ghostdesk-speed" ]; then
  "$GLOBAL_DIR/bin/ghostdesk-speed" >> "$CTL_DIR/runner.log" 2>&1 || true
fi

sanitize_job() {
  local raw="${1:-default}"
  raw="${raw//[^a-zA-Z0-9_-]/}"
  [ -z "$raw" ] && raw="default"
  echo "$raw"
}

job_cmd_file()   { echo "$JOBS_DIR/$(sanitize_job "$1").cmd"; }
job_pid_file()   { echo "$JOBS_DIR/$(sanitize_job "$1").pid"; }
job_state_file() { echo "$JOBS_DIR/$(sanitize_job "$1").state"; }
job_log_file()   { echo "$JOBS_DIR/$(sanitize_job "$1").log"; }

if [ -s "$DEFAULT_CMD_FILE" ] && [ ! -s "$(job_cmd_file default)" ]; then
  cp -f "$DEFAULT_CMD_FILE" "$(job_cmd_file default)"
fi

is_job_running() {
  local pfile
  pfile="$(job_pid_file "$1")"
  if [ -f "$pfile" ]; then
    local pid
    pid="$(cat "$pfile" 2>/dev/null)"
    [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null
    return $?
  fi
  return 1
}

sync_default_mirrors() {
  local dstate="STOPPED"
  if is_job_running "default"; then
    dstate="RUNNING"
    cp -f "$(job_pid_file default)" "$DEFAULT_PID_FILE" 2>/dev/null || true
  else
    rm -f "$DEFAULT_PID_FILE" 2>/dev/null || true
  fi
  echo "$dstate" > "$DEFAULT_STATE_FILE"
  [ -f "$(job_cmd_file default)" ] && cp -f "$(job_cmd_file default)" "$DEFAULT_CMD_FILE" 2>/dev/null || true
  if [ ! -L "$DEFAULT_LOG_FILE" ]; then
    rm -f "$DEFAULT_LOG_FILE" 2>/dev/null || true
    ln -s "$(job_log_file default)" "$DEFAULT_LOG_FILE" 2>/dev/null || touch "$DEFAULT_LOG_FILE"
  fi
}

is_vdisplay_running() {
  if [ -f "$VDISPLAY_PID_FILE" ]; then
    local vpid
    vpid="$(cat "$VDISPLAY_PID_FILE" 2>/dev/null)"
    [ -n "$vpid" ] && kill -0 "$vpid" 2>/dev/null
    return $?
  fi
  return 1
}

stop_vdisplay() {
  if is_vdisplay_running; then
    local vpid
    vpid="$(cat "$VDISPLAY_PID_FILE" 2>/dev/null)"
    kill -TERM "$vpid" 2>/dev/null || true
    for _ in {1..10}; do
      kill -0 "$vpid" 2>/dev/null || break
      sleep 0.1
    done
    kill -KILL "$vpid" 2>/dev/null || true
  fi
  rm -f "$VDISPLAY_PID_FILE"
}

start_vdisplay() {
  # Fastest default: 1280x720 at 30 Hz without HiDPI.
  local width=1280
  local height=720
  local refresh=30
  local hidpi=0
  if [ -f "$DISPLAY_ENV" ]; then
    source "$DISPLAY_ENV"
    width="${VD_WIDTH:-1280}"
    height="${VD_HEIGHT:-720}"
    refresh="${VD_REFRESH:-30}"
    hidpi="${VD_HIDPI:-0}"
  fi

  if [ -x "$VDISPLAY_BIN" ]; then
    stop_vdisplay
    local hidpi_flag="--no-hidpi"
    [ "$hidpi" = "1" ] && hidpi_flag="--hidpi"
    local serial_arg=()
    [[ "$MONITOR_ID" == <-> ]] && serial_arg=(--serial "$MONITOR_ID")
    "$VDISPLAY_BIN" --width "$width" --height "$height" --refresh "$refresh" "$hidpi_flag" \
      --name "GhostDesk Monitor ${MONITOR_ID:-$MONITOR_KEY}" \
      "${serial_arg[@]}" --state-file "$DISPLAY_STATE" >> "$CTL_DIR/runner.log" 2>&1 &
    echo $! > "$VDISPLAY_PID_FILE"
  else
    echo "SESSION_VIRTUAL_DISPLAY (built-in macOS virtual framebuffer; ${width}x${height}${hidpi:+ HiDPI=$hidpi})" > "$DISPLAY_STATE"
  fi
}

# Apply the static wallpaper when the virtual display is ready. Retries cover the
# short gap between starting vdisplay and the display appearing in the session.
schedule_static_wallpaper() {
  local wp="$GLOBAL_DIR/bin/ghostdesk-wallpaper"
  [ -x "$wp" ] || return 0
  (
    for _ in {1..20}; do
      [ -s "$DISPLAY_STATE" ] && break
      sleep 0.25
    done
    "$wp" >> "$CTL_DIR/runner.log" 2>&1 || true
    sleep 1
    "$wp" >> "$CTL_DIR/runner.log" 2>&1 || true
    sleep 2
    "$wp" >> "$CTL_DIR/runner.log" 2>&1 || true
  ) &
}

stop_job() {
  local jname
  jname="$(sanitize_job "$1")"
  local pfile sfile lfile
  pfile="$(job_pid_file "$jname")"
  sfile="$(job_state_file "$jname")"
  lfile="$(job_log_file "$jname")"

  if is_job_running "$jname"; then
    local pid
    pid="$(cat "$pfile" 2>/dev/null)"
    echo "--- [$jname] Stopping PID $pid at $(date) ---" >> "$lfile"
    pkill -TERM -P "$pid" 2>/dev/null || true
    kill -TERM "$pid" 2>/dev/null || true
    for _ in {1..15}; do
      kill -0 "$pid" 2>/dev/null || break
      sleep 0.2
    done
    if kill -0 "$pid" 2>/dev/null; then
      pkill -KILL -P "$pid" 2>/dev/null || true
      kill -KILL "$pid" 2>/dev/null || true
    fi
  fi
  rm -f "$pfile"
  echo "STOPPED" > "$sfile"
  [ "$jname" = "default" ] && sync_default_mirrors
}

stop_all_jobs() {
  local pf jn
  for pf in "$JOBS_DIR"/*.pid(N); do
    jn="${pf:t:r}"
    stop_job "$jn"
  done
  sync_default_mirrors
}

start_job() {
  local jname
  jname="$(sanitize_job "$1")"
  local cfile pfile sfile lfile
  cfile="$(job_cmd_file "$jname")"
  pfile="$(job_pid_file "$jname")"
  sfile="$(job_state_file "$jname")"
  lfile="$(job_log_file "$jname")"

  touch "$lfile"
  chmod 666 "$lfile" 2>/dev/null || true

  if is_job_running "$jname"; then
    return
  fi
  if [ ! -s "$cfile" ]; then
    echo "[ERROR] No command configured for job '$jname'. Run: ghostdesk -m ${MONITOR_ID:-1} set-cmd --job $jname \"<cmd>\"" >> "$lfile"
    echo "STOPPED" > "$sfile"
    return
  fi

  local task_cmd
  task_cmd="$(cat "$cfile")"
  echo "--- [$jname] Started $(date) :: $task_cmd ---" >> "$lfile"
  (
    cd "$WORKSPACE_DIR" 2>/dev/null || true
    export GHOSTDESK_SESSION=1
    export GHOSTDESK_MONITOR="${MONITOR_ID:-$MONITOR_KEY}"
    export GHOSTDESK_WORKSPACE="$WORKSPACE_DIR"
    export GHOSTDESK_JOB="$jname"
    if [ -f "$WORKER_ENV" ]; then
      set -a
      source "$WORKER_ENV" 2>/dev/null || true
      set +a
    fi
    exec /bin/zsh -c "$task_cmd"
  ) >> "$lfile" 2>&1 &
  local child_pid=$!
  echo "$child_pid" > "$pfile"
  echo "RUNNING" > "$sfile"
  chmod 666 "$pfile" "$sfile" 2>/dev/null || true
  [ "$jname" = "default" ] && sync_default_mirrors
}

run_open_app() {
  local payload="$1"
  if [ -n "$payload" ]; then
    echo "--- Opening app/target '$payload' on isolated monitor at $(date) ---" >> "$(job_log_file default)"
    /bin/zsh -c "open $payload" >> "$(job_log_file default)" 2>&1 || true
  fi
}

run_one_off_exec() {
  local cmd_str="$1"
  local req_id="${2:-}"
  local out_file="$EXEC_OUT"
  local done_file="$EXEC_DONE"
  if [ -n "$req_id" ]; then
    out_file="$CTL_DIR/exec_${req_id}.out"
    done_file="$CTL_DIR/exec_${req_id}.done"
  fi
  rm -f "$done_file"
  # Run in the background so one long command never blocks the request queue.
  (
    (
      cd "$WORKSPACE_DIR" 2>/dev/null || true
      export GHOSTDESK_SESSION=1
      export GHOSTDESK_MONITOR="${MONITOR_ID:-$MONITOR_KEY}"
      export GHOSTDESK_WORKSPACE="$WORKSPACE_DIR"
      if [ -f "$WORKER_ENV" ]; then
        set -a
        source "$WORKER_ENV" 2>/dev/null || true
        set +a
      fi
      if [ -n "$cmd_str" ]; then
        /bin/zsh -c "$cmd_str"
      else
        echo "No command provided."
        false
      fi
    ) > "$out_file" 2>&1
    echo "$?" > "$done_file"
    chmod 666 "$out_file" "$done_file" 2>/dev/null || true
  ) &
}

run_peek_capture() {
  local req_id="${1:-}"
  local out_file="$PEEK_FILE"
  local done_file="$PEEK_DONE"
  if [ -n "$req_id" ]; then
    out_file="$CTL_DIR/peek_${req_id}.png"
    done_file="$CTL_DIR/peek_${req_id}.done"
  fi
  rm -f "$done_file" "$out_file"
  if /usr/sbin/screencapture -x "$out_file" >> "$CTL_DIR/runner.log" 2>&1 && [ -s "$out_file" ]; then
    chmod 666 "$out_file" 2>/dev/null || true
    echo "0" > "$done_file"
  else
    echo "1" > "$done_file"
  fi
  chmod 666 "$done_file" 2>/dev/null || true
}

run_video_record() {
  local secs="${1:-10}"
  [[ "$secs" == <-> ]] || secs=10
  [ "$secs" -lt 1 ] && secs=1
  [ "$secs" -gt 600 ] && secs=600
  rm -f "$REC_DONE" "$REC_FILE"
  (
    if /usr/sbin/screencapture -x -V "$secs" "$REC_FILE" >> "$CTL_DIR/runner.log" 2>&1 && [ -s "$REC_FILE" ]; then
      chmod 666 "$REC_FILE" 2>/dev/null || true
      echo "0" > "$REC_DONE"
    else
      echo "1" > "$REC_DONE"
    fi
    chmod 666 "$REC_DONE" 2>/dev/null || true
  ) &
}

run_clip_set() {
  rm -f "$CLIP_DONE"
  if [ -f "$CLIP_FILE" ]; then
    /usr/bin/pbcopy < "$CLIP_FILE" 2>/dev/null && echo "0" > "$CLIP_DONE" || echo "1" > "$CLIP_DONE"
  else
    echo "1" > "$CLIP_DONE"
  fi
  chmod 666 "$CLIP_DONE" 2>/dev/null || true
}

run_clip_get() {
  rm -f "$CLIP_DONE"
  if /usr/bin/pbpaste > "$CLIP_FILE" 2>/dev/null; then
    chmod 666 "$CLIP_FILE" 2>/dev/null || true
    echo "0" > "$CLIP_DONE"
  else
    echo "1" > "$CLIP_DONE"
  fi
  chmod 666 "$CLIP_DONE" 2>/dev/null || true
}

process_request_file() {
  local req_file="$1"
  local REQ_ACTION=""
  local REQ_JOB="default"
  local REQ_ARG=""
  local REQ_ID=""
  source "$req_file" 2>/dev/null || true
  rm -f "$req_file"

  case "$REQ_ACTION" in
    start)          start_job "$REQ_JOB" ;;
    stop)           stop_job "$REQ_JOB" ;;
    stop-all)       stop_all_jobs ;;
    restart)        stop_job "$REQ_JOB"; start_job "$REQ_JOB" ;;
    reload-display) start_vdisplay; schedule_static_wallpaper ;;
    open-app)       run_open_app "$REQ_ARG" ;;
    exec)           run_one_off_exec "$REQ_ARG" "$REQ_ID" ;;
    peek)           run_peek_capture "$REQ_ID" ;;
    record)         run_video_record "$REQ_ARG" ;;
    clip-set)       run_clip_set ;;
    clip-get)       run_clip_get ;;
    clear-logs)     : > "$(job_log_file "$REQ_JOB")" ;;
  esac
}

reap_finished_jobs() {
  local sf jn pf
  for sf in "$JOBS_DIR"/*.state(N); do
    jn="${sf:t:r}"
    pf="$(job_pid_file "$jn")"
    if is_job_running "$jn"; then
      [ "$(cat "$sf" 2>/dev/null)" != "RUNNING" ] && echo "RUNNING" > "$sf"
    else
      [ -f "$pf" ] && rm -f "$pf"
      [ "$(cat "$sf" 2>/dev/null)" != "STOPPED" ] && echo "STOPPED" > "$sf"
    fi
  done
  sync_default_mirrors
}

cleanup() {
  stop_all_jobs
  stop_vdisplay
  rm -f "$RUNNER_PID_FILE" 2>/dev/null || true
  exit 0
}

trap cleanup INT TERM

start_vdisplay
schedule_static_wallpaper
sync_default_mirrors

while true; do
  for req in "$CMD_QUEUE_DIR"/*.req(N); do
    process_request_file "$req"
  done
  reap_finished_jobs
  sleep 0.2
done
