#!/usr/bin/env python3
"""Sandboxed mouse/keyboard GUI automation template for GhostDesk's separate monitor."""

import signal
import sys
import time
from datetime import datetime

running = True


def handle_shutdown(signum, frame):
    global running
    print(f"[{datetime.now().strftime('%H:%M:%S')}] Stopping isolated GUI agent...", flush=True)
    running = False


signal.signal(signal.SIGTERM, handle_shutdown)
signal.signal(signal.SIGINT, handle_shutdown)


def main():
    try:
        import pyautogui
        pyautogui.FAILSAFE = False
    except ImportError:
        print("Install pyautogui in /Users/Shared/ghostdesk/sessions/general/workspace/.venv first.", flush=True)
        sys.exit(1)

    w, h = pyautogui.size()
    print(f"Attached to isolated GhostDesk monitor ({w}x{h}). Primary cursor untouched.", flush=True)

    cycle = 0
    while running:
        cycle += 1
        cx, cy = w // 2, h // 2
        pyautogui.moveTo(cx, cy, duration=0.15)
        print(f"[{datetime.now().strftime('%H:%M:%S')}] cycle #{cycle} | isolated cursor at ({cx}, {cy})", flush=True)
        for _ in range(50):
            if not running:
                break
            time.sleep(0.1)


if __name__ == "__main__":
    main()
