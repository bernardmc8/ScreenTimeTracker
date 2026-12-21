"""Commands: python -m screentime tray | run | today | gaps | probe | pause | resume | app | site | idle"""

import argparse
import logging
import logging.handlers
import sys
import time
from datetime import date, datetime
from pathlib import Path

from . import winapi
from .db import Database
from .report import day_summary
from .rules import ACTIVE
from .sites import clean_host
from .tracker import AlreadyRunning, Tracker

DATA = Path(__file__).resolve().parent.parent / "data"
REASONS = {
    "away": "Away",
    "locked": "Locked or asleep",
    "paused": "Paused",
    "excluded": "Excluded",
    "not_running": "Tracker not running",
}


def duration(seconds):
    seconds = round(seconds)
    hours, minutes = seconds // 3600, seconds % 3600 // 60
    return f"{hours}h {minutes:02}m" if hours else f"{minutes}m {seconds % 60:02}s"


def start_log(folder):
    folder.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        folder / "tracker.log", maxBytes=500_000, backupCount=1, encoding="utf-8"
    )
    logging.basicConfig(
        level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(message)s"
    )


def tray(args):
    from .app import start

    start_log(args.data)
    try:
        start(args.data)
    except Exception:
        # There is no console to show an error in.
        logging.exception("The app stopped")
        raise


def run(args):
    start_log(args.data)
    try:
        tracker = Tracker(args.data)
    except AlreadyRunning:
        sys.exit("The tracker is already running.")
    print("Tracking. Press Ctrl+C to stop.", flush=True)
    import signal

    signal.signal(signal.SIGINT, lambda *_: tracker.stop())
    tracker.run()
    print("Stopped.")


def today(args):
    with Database(args.data) as db:
        day = args.day or db.day_of()
        summary = day_summary(db, day)
    print(f"{day:%A %d %B %Y}: {duration(summary['total'])}")
    for app in summary["apps"]:
        print(f"  {duration(app['seconds']):>9}  {app['name']}")
    if summary["sites"]:
        print("Websites (part of the browser time above)")
        for site in summary["sites"]:
            print(f"  {duration(site['seconds']):>9}  {site['host']}")
    if summary["categories"]:
        print("Categories")
        for category in summary["categories"]:
            print(f"  {duration(category['seconds']):>9}  {category['name']} ({category['rating']})")
    if summary["gaps"]:
        print("Not counted")
        for state, seconds in summary["gaps"].items():
            print(f"  {duration(seconds):>9}  {REASONS[state]}")


def gaps(args):
    with Database(args.data) as db:
        rows = db.segments(*db.day_bounds(args.day or db.day_of()))
    for row in rows:
        if row["state"] != ACTIVE:
            a, b = (datetime.fromtimestamp(row[k]) for k in ("start", "end"))
            length = duration(row["end"] - row["start"])
            print(f"{a:%H:%M:%S} to {b:%H:%M:%S}  {length:>9}  {REASONS[row['state']]}")


def probe(args):
    """Show the live signals, to check how an app behaves. Stores nothing."""
    winapi.init_com()
    stop = time.monotonic() + args.seconds
    while time.monotonic() < stop:
        playing = ", ".join(f"{k} {v:.3f}" for k, v in winapi.playing_apps().items())
        print(
            f"{datetime.now():%H:%M:%S}  front: {winapi.front_app(winapi.front_window())[0]}"
            f" | on screen: {', '.join(str(winapi.front_app(w)[0]) for w in winapi.visible_windows())}"
            f" | display kept on: {'yes' if winapi.display_kept_on() else 'no'}"
            f" | no input: {winapi.idle_seconds():.0f}s"
            f" | sound: {playing or 'none'}"
            f" | microphone: {', '.join(sorted(winapi.microphone_users())) or 'none'}",
            flush=True,
        )
        time.sleep(1)


def pause(args):
    until = time.time() + args.minutes * 60 if args.minutes else -1
    with Database(args.data) as db:
        db.set("paused_until", until)
    print(f"Paused for {args.minutes} minutes." if args.minutes else "Paused until resumed.")


def resume(args):
    with Database(args.data) as db:
        db.set("paused_until", 0)
    print("Resumed.")


def idle(args):
    if args.minutes < 1:
        sys.exit("The idle time must be at least 1 minute.")
    with Database(args.data) as db:
        db.set("idle_seconds", args.minutes * 60)
    print(f"Counting stops after {args.minutes} minutes without activity.")


def app(args):
    flags = {"never_idle": args.never_idle, "ignore_mic": args.ignore_mic,
             "ignore_sound": args.ignore_sound, "excluded": args.exclude}
    with Database(args.data) as db:
        if args.exe:
            for flag, value in flags.items():
                if value:
                    db.set_app_flag(args.exe.lower(), flag, value == "on")
        rows = db.apps()
    for row in rows:
        settings = [name.replace("_", " ") for name in flags if row[name]]
        print(f"{row['exe']:<32} {row['name']:<32} {', '.join(settings)}")


def site(args):
    host = None
    with Database(args.data) as db:
        if args.host:
            host = clean_host(args.host)
            if not host:
                sys.exit("Give a site name such as youtube.com, without https:// or a page.")
            if args.exclude:
                db.set_site_excluded(host, args.exclude == "on")
        rows = db.sites(also=host)
    for row in rows:
        print(f"{row['host']:<48} {'excluded' if row['excluded'] else ''}".rstrip())


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    parser = argparse.ArgumentParser(prog="screentime")
    parser.add_argument("--data", type=Path, default=DATA, help="data folder")
    commands = parser.add_subparsers(required=True)

    def command(function, text):
        sub = commands.add_parser(function.__name__, help=text)
        sub.set_defaults(function=function)
        return sub

    command(tray, "track with a tray icon and dashboard")
    command(run, "track in this window until stopped")
    for function, text in ((today, "totals for a day"), (gaps, "uncounted time and why")):
        sub = command(function, text)
        sub.add_argument("day", nargs="?", type=date.fromisoformat)
    command(probe, "show live signals without storing them").add_argument(
        "seconds", nargs="?", type=int, default=60
    )
    command(pause, "stop counting").add_argument("minutes", nargs="?", type=int)
    command(resume, "start counting again")
    command(idle, "set the idle time").add_argument("minutes", type=int)
    sub = command(app, "list apps, or change one")
    sub.add_argument("exe", nargs="?", help="program name, such as ableton.exe")
    for option in ("--never-idle", "--ignore-mic", "--ignore-sound", "--exclude"):
        sub.add_argument(option, choices=("on", "off"))
    sub = command(site, "list websites, or exclude one")
    sub.add_argument("host", nargs="?", help="site name, such as youtube.com")
    sub.add_argument("--exclude", choices=("on", "off"))

    args = parser.parse_args()
    args.function(args)


if __name__ == "__main__":
    main()
