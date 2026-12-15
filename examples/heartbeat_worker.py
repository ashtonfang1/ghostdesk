#!/usr/bin/env python3
"""Default GhostDesk isolated monitor verification worker."""

import os
import platform
import signal
import sys
import time
from datetime import datetime

running = True


def handle_stop(signum, frame):
    global running
    print(f"[{datetime.now().strftime('%H:%M:%S')}] Signal {signum} received; exiting cleanly...", flush=True)
    running = False


signal.signal(signal.SIGTERM, handle_stop)
signal.signal(signal.SIGINT, handle_stop)

print(
    f"GhostDesk worker active | user={os.environ.get('USER')} | job={os.environ.get('GHOSTDESK_JOB', 'default')} "
    f"| host={platform.node()} | pid={os.getpid()}",
    flush=True,
)

tick = 0
while running:
    tick += 1
    print(f"[{datetime.now().strftime('%H:%M:%S')}] separate monitor heartbeat #{tick}", flush=True)
    for _ in range(20):
        if not running:
            break
        time.sleep(0.1)

sys.exit(0)
