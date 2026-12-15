# GhostDesk CLI Instructions (v4.0.0)

Complete command reference for `ghostdesk`, the unbounded RAM-gated multi-monitor manager for macOS. `ghostdesk help` prints the short version.

## Global syntax

```text
ghostdesk [-m <ID|name>] <command> [options]
```

- `-m`, `--monitor`, `-s`, `--session` select a virtual monitor by ID (`2`), `m<ID>` (`m2`) or name (`"Build box"`, case-insensitive). They work before or after the subcommand and as `-m2`.
- `GHOSTDESK_MONITOR` is used when no flag is given.
- Fallback order: flag / env → `/Users/Shared/ghostdesk/default_monitor` → lowest existing monitor ID → `1`.
- `-m 0` targets **Monitor 0** (host console). Only `status` is allowed; every mutating command exits `1`.
- Installed binary: `/Users/Shared/ghostdesk/bin/ghostdesk` (a `ghostdesk` symlink is placed on your `PATH` by `install.sh`).

## Monitor 0 (host)

```bash
ghostdesk -m 0 status            # live console user, displays, RSS, ACTIVE (Original Session — Protected)
ghostdesk -m 0 status --json
ghostdesk -m 0 shutdown          # exit 1 — protected
ghostdesk monitor remove 0       # exit 1 — protected
```

Monitor 0 is also the first row of `ghostdesk monitors`.

## Monitors & lifecycle

| Command | Description |
| :--- | :--- |
| `ghostdesk monitors [--json]` | Monitor 0 + all virtual monitors `1..N` + Total/Used/Available/Safe RAM bar. Aliases: `list`, `sessions`, `monitor list`. |
| `ghostdesk monitor plan [--resolution WxH\|preset] [--hidpi] [--profile light\|standard\|heavy] [--monitor <ID>] [--json]` | Pre-flight RAM calculation. Creates nothing. Exit `0` if the next monitor (or the given existing monitor) fits, `1` otherwise. |
| `ghostdesk monitor create [--resolution ...] [--hidpi] [--profile ...] [--name "<label>"]` | RAM-gated creation of the next ID. Refuses with exit `1` if it does not fit or pressure ≥ 2. No `--force`. |
| `ghostdesk monitor remove <ID> [--delete-user]` | Stops jobs, tunnel, LaunchAgent and Aqua session, deletes `monitors/m<ID>/`; never Monitor 0. `--delete-user` also deletes the macOS account. |
| `ghostdesk monitor rename <ID> "<new name>"` | Name/rename a monitor (stored as `NAME` and `LABEL` in `monitor.env`). |
| `ghostdesk monitor password <ID> [--reset]` | Show the generated login password (`login_password`, mode 600) or reset it. |
| `ghostdesk monitor repair <ID>` | Re-apply folder ACLs, access groups and the Aqua LaunchAgent. |
| `ghostdesk use <ID\|name>` | Set the default monitor (writes `/Users/Shared/ghostdesk/default_monitor`). `use 0` exits `1`. |
| `ghostdesk boot-all [--hide]` / `ghostdesk shutdown-all` | Apply to every virtual monitor; Monitor 0 is never touched. |
| `ghostdesk ui [--port 4780] [--no-open]` | Start the local web app. |

Resolution presets: `1080p` = 1920×1080, `1440p` = 2560×1440, `4k` = 3840×2160, `ultrawide` = 3440×1440, or `WxH` (min 640×480, max 7680×4320).

Profiles: `light`, `standard` (default), `heavy`.

## RAM guard

```bash
python3 /Users/Shared/ghostdesk/bin/ram_guard.py status
python3 /Users/Shared/ghostdesk/bin/ram_guard.py monitor0 [--json]
python3 /Users/Shared/ghostdesk/bin/ram_guard.py monitor <ID> [--json]
python3 /Users/Shared/ghostdesk/bin/ram_guard.py plan --resolution 4k --hidpi --profile heavy [--json]
```

Standard library only. Telemetry: `sysctl -n hw.memsize`, `hw.pagesize`, `vm_stat`, `kern.memorystatus_vm_pressure_level`, `vm.swapusage`, `ps -axo uid=,rss=`, `stat -f "%Su" /dev/console`, `vdisplay --info` (fallback `system_profiler SPDisplaysDataType`). On non-macOS development hosts it falls back to `/proc/meminfo` and fake commands in `PATH` can simulate any Mac.

Sample output when the monitor fits (8.00 GiB Mac, light load):

```text
== GhostDesk RAM Plan ==
Host Total Specs:            8.00 GiB Unified RAM (Pressure: NORMAL)
Monitor 0 (Original Session): 1.00 GiB used by ashtonfang1 (1 display: 1512x982 (main))
Active Virtual Monitors:      0 running (0.00 GiB live)
Host Safety Reserve:          2.00 GiB
Safe Available RAM:           4.98 GiB
Pending Baseline Shortfall:   0.00 GiB (no pending baseline)
RAM Needed for Monitor 2 (3840x2160, heavy): 4.51 GiB
  Breakdown: session 1.15 GiB + framebuffer 0.49 GiB HiDPI (4 surfaces) + RFB 0.12 GiB + profile heavy 2.75 GiB
Max Additional Monitors Fit Right Now: 1
RESULT: OK — Monitor 2 fits within safe RAM.
```

When the monitor does not fit, or kernel memory pressure is `WARN`/`CRITICAL`, the block ends with a refusal and exit code `1`:

```text
Max Additional Monitors Fit Right Now: 0
REFUSED: Monitor 3 needs 4.51 GiB, but only 3.69 GiB is safely available right now.
  Reason: Needs 4.51 GiB but only 3.69 GiB is safely available (7.58 GiB available minus 2.00 GiB host safety reserve minus 1.89 GiB pending baseline).
  How to fix: stop an existing monitor ('ghostdesk -m <ID> shutdown'), pick a lower --resolution, or use --profile light|standard.
```

On an 8 GiB Mac under heavy load, or for a 4K HiDPI heavy monitor on a loaded machine, `monitor plan` and `monitor create` exit `1` in the same way.

## Per-monitor commands

| Command | Description |
| :--- | :--- |
| `status [--json]` | Monitor identity, display state, tunnel port, viewer, sleep guard, jobs and live/reserved RAM. |
| `boot [--hide]` | RAM-gates boot (offline monitors), starts tunnel/sleep guard, opens an independent Screen Sharing viewer, waits for the Aqua session; on timeout prints a session-limit diagnostic. Alias: `desktop`. |
| `hide` | Hide every Screen Sharing viewer window (no Dock icon, no focus, no throttling). |
| `view` | Open/bring the monitor's viewer on screen. |
| `desktop` | Alias of `boot`. |
| `peek [--open] [out.png]` | Headless screenshot inside the monitor (default `/tmp/ghostdesk_view_<ID>.png`). |
| `record [seconds] [--open] [out.mov]` | Headless screen recording (default 10 s). |
| `resolution [WxH\|preset] [--hidpi]` | Show or change the virtual display size. |
| `shutdown` | Stop jobs, tunnel, sleep guard and the monitor's Aqua session (frees RAM). |
| `open-app "<App>" [args...]` | Open a GUI app inside the monitor. |
| `exec "<cmd>"` | Run a synchronous command inside the monitor (≤10 min). |
| `set-cmd [--job <name>] "<cmd>"` | Set the default workload command or a named job. |
| `start [--job <name>] ["<cmd>"]` | Start a job (continuous, supervised). |
| `stop [--job <name>\|--all]` | Stop a job or all jobs. |
| `restart [--job <name>]` | Restart a job. |
| `jobs` | List jobs and their status. |
| `logs [--job <name>] [--recent\|--clear [--lines N]]` | Show job logs. |
| `push <local_path> [workspace_subpath]` | Copy files into the monitor workspace with monitor-user permissions. |
| `pull <workspace_rel_path> [local_dest]` | Copy files out of the monitor workspace. |
| `clip-set "<text>"` / `clip-get` | Set/get the monitor's own clipboard. |
| `env {list\|set K=V\|unset K\|import <file>\|clear}` | Manage env vars injected into that monitor's jobs. |

## Examples

```bash
# Plan and create named monitors
ghostdesk monitor plan --resolution 1440p --profile standard
ghostdesk monitor create --resolution 1440p --profile standard --name "Build box"
ghostdesk monitor create --resolution 1080p --profile light --name "Scratch"
ghostdesk monitors

# Work inside a monitor by name
ghostdesk -m "Build box" boot --hide
ghostdesk -m "Build box" exec "sw_vers && pwd"
ghostdesk -m "Build box" push ./project app
ghostdesk -m "Build box" start --job dev "cd ~/workspace/app && npm run dev"
ghostdesk -m "Build box" logs --job dev --recent
ghostdesk -m "Build box" peek --open /tmp/build.png

# Manage monitors
ghostdesk monitor rename 2 "Release box"
ghostdesk use "Release box"
ghostdesk -m 2 shutdown
ghostdesk monitor remove 2 --delete-user
```

## Desktop & web app

```bash
ghostdesk ui                    # http://127.0.0.1:4780/ with private token link
ghostdesk ui --port 4781 --no-open
open -a "GhostDesk Sessions"    # optional native WKWebView shell
```

The web app shows Monitor 0 (protected) and every virtual monitor with live previews, live/reserved RAM, RAM bar, Start/Open, Hide screens, Make default, Stop, Remove, Rename (*More info*), and a RAM-gated Add monitor dialog (live plan + create output).

## Exit codes

- `0` success.
- `1` refusal/error: RAM gate refusal, memory pressure WARN/CRITICAL, protected Monitor 0 target, invalid arguments, missing monitor, failed command.

## Diagnostics

```bash
ghostdesk doctor
ghostdesk version
ghostdesk -m 1 status --json
ghostdesk monitors --json
```
