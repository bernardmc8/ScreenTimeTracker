"""Compares the tracker with a stopwatch across three test apps, an idle gap and a lock.

Takes over the screen: do not touch the keyboard or mouse until the PC locks. Uses a
temporary database. Run with: python -m tests.timed_test [--minutes 10] [--no-lock]
"""

import argparse
import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from pathlib import Path

from screentime import winapi
from screentime.db import Database

from .live_check import ROOT, start

NAMES = ("tracktest-a", "tracktest-b", "tracktest-c")
IDLE_LIMIT = 60
user32 = winapi.user32
user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]


def window(name, hidden):
    import tkinter

    root = tkinter.Tk()
    root.title(name)
    root.geometry("520x160+200+200")
    text = f"{name}\n\nTracker test running.\nPlease do not touch the keyboard or mouse."
    tkinter.Label(root, text=text, font=("Segoe UI", 14)).pack(expand=True)
    if hidden:
        root.withdraw()
    root.update()
    print(int(root.wm_frame(), 16), flush=True)
    root.mainloop()


def open_apps(folder, hidden=False):
    """Start three windows that Windows sees as three different programs."""
    base = Path(sys.base_prefix)
    for file in ("python311.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        if (base / file).exists():
            shutil.copy(base / file, folder)
    dll = f"python{sys.version_info.major}{sys.version_info.minor}.dll"
    if not (Path(folder) / dll).exists():
        shutil.copy(base / dll, folder)
    apps = {}
    for name in NAMES:
        exe = Path(folder) / f"{name}.exe"
        shutil.copy(base / "pythonw.exe", exe)
        process = subprocess.Popen(
            [str(exe), "-m", "tests.timed_test", "--window", name] + ["--hidden"] * hidden,
            cwd=ROOT, env={**os.environ, "PYTHONHOME": str(base)},
            stdout=subprocess.PIPE, text=True,
        )
        apps[name] = (process, int(process.stdout.readline()))
    return apps


def tap():
    """Press F15, a key almost nothing uses, so Windows sees input."""
    user32.keybd_event(0x7E, 0, 0, 0)
    user32.keybd_event(0x7E, 0, 2, 0)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--minutes", type=float, default=10)
    parser.add_argument("--no-lock", action="store_true")
    parser.add_argument("--window")
    parser.add_argument("--hidden", action="store_true")
    args = parser.parse_args()
    if args.window:
        return window(args.window, args.hidden)
    if args.minutes < 4:
        parser.error("the test needs at least 4 minutes")

    a, b, c = NAMES
    idle = IDLE_LIMIT + 30
    unit = (args.minutes * 60 - idle) / 10
    truth = defaultdict(float)
    failures = []
    tracker, apps = None, {}

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        data = str(Path(folder) / "data")
        db = Database(data)
        db.set("idle_seconds", IDLE_LIMIT)

        def use(name, seconds, typing=True):
            for _ in range(15):  # Windows sometimes refuses at first
                tap()
                user32.SetForegroundWindow(apps[name][1])
                time.sleep(0.2)
                if winapi.front_app(winapi.front_window())[0] == f"{name}.exe":
                    break
            else:
                sys.exit(f"Windows would not bring {name} to the front. Run the test again.")
            print(f"  {name} for {seconds:.0f}s", "" if typing else "with no input", flush=True)
            began = time.perf_counter()
            while (left := seconds - (time.perf_counter() - began)) > 0:
                time.sleep(min(left, 5))
                if winapi.front_app(winapi.front_window())[0] != f"{name}.exe":
                    sys.exit("Another window came to the front. Run the test again.")
                if typing:
                    tap()
            elapsed = time.perf_counter() - began + 0.2
            if not typing and winapi.idle_seconds() < seconds - 5:
                sys.exit("The keyboard or mouse was used during the idle part. Run it again.")
            truth[name if typing else "away"] += elapsed

        try:
            apps = open_apps(folder)
            tracker = start(data)
            print(f"Running for about {args.minutes:.0f} minutes. Please do not touch anything.")
            use(a, 2 * unit)
            use(b, 3 * unit)
            use(c, 2 * unit)
            use(a, unit)
            use(a, idle, typing=False)
            use(b, 2 * unit)
            if not args.no_lock:
                print("Locking the PC. Wait at least 10 seconds, then sign back in.", flush=True)
                user32.LockWorkStation()
                deadline = time.time() + 30
                while not winapi.is_locked() and time.time() < deadline:
                    time.sleep(0.1)
                if not winapi.is_locked():
                    sys.exit("Windows did not lock.")
                began = time.perf_counter()
                while winapi.is_locked():
                    time.sleep(0.1)
                truth["locked"] = time.perf_counter() - began
            for process, _ in apps.values():
                process.kill()  # so the wait below is not counted for a test app
            time.sleep(12)  # let the tracker save
        finally:
            if tracker:
                tracker.kill()
                tracker.wait()
            for process, _ in apps.values():
                process.kill()
                process.wait()

        found = defaultdict(float)
        for row in db.segments(0, 1e12):
            key = row["exe"].removesuffix(".exe") if row["state"] == "active" else row["state"]
            found[key] += row["end"] - row["start"]
        db.close()

    print(f"\n{'':<14}{'stopwatch':>10}{'tracker':>10}{'difference':>12}")
    for key, expected in truth.items():
        difference = found[key] - expected
        ok = abs(difference) <= 5
        if not ok:
            failures.append(key)
        print(f"{key:<14}{expected:>9.1f}s{found[key]:>9.1f}s{difference:>+11.1f}s"
              f"  {'PASS' if ok else 'FAIL'}")
    print("\nAll within 5 seconds." if not failures else "\nSome results are off.")
    sys.exit(bool(failures))


if __name__ == "__main__":
    main()
