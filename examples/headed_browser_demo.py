#!/usr/bin/env python3
"""Headed browser workspace verification on GhostDesk's separate monitor."""

import signal
import subprocess
import time
from datetime import datetime

running = True


def handle_stop(signum, frame):
    global running
    running = False


signal.signal(signal.SIGTERM, handle_stop)
signal.signal(signal.SIGINT, handle_stop)


def main():
    url = "https://example.com"
    print(f"[{datetime.now().strftime('%H:%M:%S')}] Launching headed Safari ({url}) on separate monitor...", flush=True)
    subprocess.run(["open", "-a", "Safari", url], check=False)

    step = 0
    while running:
        step += 1
        res = subprocess.run(
            [
                "osascript",
                "-e",
                'tell application "System Events" to get name of first application process whose frontmost is true',
            ],
            capture_output=True,
            text=True,
        )
        front_app = res.stdout.strip() or "unknown"
        print(f"[{datetime.now().strftime('%H:%M:%S')}] tick #{step} | isolated frontmost app: {front_app}", flush=True)
        for _ in range(30):
            if not running:
                break
            time.sleep(0.1)


if __name__ == "__main__":
    main()
