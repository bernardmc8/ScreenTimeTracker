"""The background app: tracker, dashboard and tray icon in one process."""

import http.client
import json
import logging
import queue
import threading
import time
import webbrowser

from . import alerts, quests, startup, winapi
from .db import Database
from .sites import SiteReports
from .tracker import AlreadyRunning, Tracker
from .tray import Tray, show_message
from .web import APP_ID, PORTS, Dashboard, NoFreePort

log = logging.getLogger(__name__)

STUCK_SECONDS = 60
ALERT_EVERY = 5
GARDEN_EVERY = 60


class App:
    def __init__(self, folder, ports=PORTS):
        self.folder = folder
        sites = SiteReports()
        self.tracker = Tracker(folder, sites)  # raises AlreadyRunning
        with Database(folder):
            pass  # create or upgrade the file before two threads open it
        self._thread = threading.Thread(target=self._track, name="tracker", daemon=True)
        self._thread.start()
        try:
            self.dashboard = Dashboard(folder, self.status, ports, sites)
        except NoFreePort:
            self.dashboard = None
        self._set("port", self.dashboard.port if self.dashboard else 0)
        self.messages = queue.SimpleQueue()  # (title, text), shown by the tray icon
        self._stopping = threading.Event()
        self._alerts = threading.Thread(target=self._watch, name="alerts", daemon=True)
        self._alerts.start()

    def run(self):
        try:
            winapi.init_com()
            tray = Tray(self)
            if not self.dashboard:
                tray.notify("Tracking works, but the dashboard could not start because its "
                            "ports are in use by other programs.")
            tray.run()
        finally:
            self.stop()

    def stop(self):
        """Save and stop. Safe to call twice."""
        self._stopping.set()
        self.tracker.stop()
        self._thread.join(5)
        self._alerts.join(5)
        if self.dashboard:
            self.dashboard.close()
            self.dashboard = None

    def _track(self):
        try:
            self.tracker.run()
        except Exception:
            log.exception("The tracker stopped")

    def _watch(self):
        failing = False
        tended = float("-inf")
        while not self._stopping.wait(ALERT_EVERY):
            try:
                with Database(self.folder) as db:
                    for message in alerts.due(db):
                        self.messages.put(message)
                    # So that a day also gets its plant if nobody opens the dashboard.
                    if time.monotonic() - tended >= GARDEN_EVERY and quests.is_on(db):
                        tended = time.monotonic()
                        quests.update(db)
                failing = False
            except Exception:
                if not failing:  # do not fill the log with the same problem
                    log.exception("Could not check the limits and quests; trying again")
                failing = True

    def _set(self, key, value):
        with Database(self.folder) as db:
            db.set(key, value)

    # Used by the tray icon

    def status(self):
        stuck = time.monotonic() - self.tracker.last_check > STUCK_SECONDS
        if stuck or not self._thread.is_alive():
            return "error"
        return "paused" if self.tracker.paused else "tracking"

    def tooltip(self):
        text = {"tracking": "tracking", "paused": "paused", "error": "not recording"}
        suffix = "" if self.dashboard else " (dashboard unavailable)"
        return f"Screen time: {text[self.status()]}{suffix}"

    def open_dashboard(self):
        if self.dashboard:
            webbrowser.open(self.dashboard.url)
        else:
            show_message("The dashboard could not start because its ports are in use by other "
                         "programs. Tracking still works.")

    def pause(self, minutes):
        self._set("paused_until", time.time() + minutes * 60 if minutes else -1)

    def resume(self):
        self._set("paused_until", 0)

    def starts_at_login(self):
        return startup.is_enabled()

    def toggle_start_at_login(self):
        startup.set_enabled(not startup.is_enabled())


def find_running(folder, wait=5):
    """The address of the dashboard another copy is serving, or None."""
    deadline = time.monotonic() + wait
    while True:
        with Database(folder) as db:
            port = int(db.get("port") or 0)
        if port and _is_ours(port):
            return f"http://127.0.0.1:{port}/"
        if time.monotonic() >= deadline:
            return None
        time.sleep(0.5)  # the other copy may still be starting


def _is_ours(port):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        connection.request("GET", "/api/status")
        return json.loads(connection.getresponse().read()).get("app") == APP_ID
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def start(folder):
    """Run the tray app, or open the dashboard of the copy already running."""
    try:
        app = App(folder)
    except AlreadyRunning:
        url = find_running(folder)
        if url:
            webbrowser.open(url)
        else:
            show_message("The tracker is already running without a dashboard, perhaps in a "
                         "command window. Stop that copy first.")
        return
    app.run()
