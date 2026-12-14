"""Samples Windows once a second and stores what the rules decide."""

import hashlib
import logging
import threading
import time
from datetime import date
from pathlib import Path

from . import winapi
from .db import Database
from .rules import Engine, Sample
from .sites import SiteReports, covered

log = logging.getLogger(__name__)

SAVE_EVERY = 10
# Sound and microphone only matter once input stops, so do not check them before.
CHECK_MEDIA_AFTER = 30
LOCK_SCREENS = ("lockapp.exe", "logonui.exe")


class AlreadyRunning(Exception):
    pass


class Clock:
    """UTC time that runs smoothly, and reports sleep and changes to the PC's clock."""

    def __init__(self, wall=time.time, uptime=winapi.uptime, awake=winapi.awake_time):
        self._wall, self._uptime, self._awake = wall, uptime, awake
        self._offset = wall() - uptime()
        self._asleep = uptime() - awake()

    def read(self):
        """(time, seconds slept since the last read, whether the clock was changed)"""
        uptime = self._uptime()
        asleep = uptime - self._awake()
        slept, self._asleep = asleep - self._asleep, asleep
        error = self._wall() - (self._offset + uptime)
        changed = abs(error) > 2
        self._offset += error if changed else max(-0.05, min(0.05, error))
        return self._offset + uptime, slept, changed


class Tracker:
    def __init__(self, folder, sites=None):
        identity = hashlib.sha256(str(Path(folder).resolve()).lower().encode()).hexdigest()[:16]
        self._instance = winapi.claim_single_instance(f"ScreenTimeTracker-{identity}")
        if not self._instance:
            raise AlreadyRunning
        self._folder = folder
        self._stop = threading.Event()
        self._sites = sites or SiteReports()
        self._erased = "0"
        self._front, self._site = "unknown", None
        self._names = {}
        self.paused = False
        self.last_check = time.monotonic()

    def stop(self):
        self._stop.set()

    def run(self):
        """Track until stop() is called. Uses the database on the calling thread."""
        winapi.init_com()
        self.db = Database(self._folder)
        try:
            self.db.recover()
            self.engine = Engine()
            self.clock = Clock()
            self._settings_version = None
            self._erased = self.db.get("erased")
            self._backup_day = None
            last_save, last_key = 0.0, None
            while not self._stop.is_set():
                try:
                    sample = self.sample()
                    self.engine.step(sample)
                    self.paused = sample.paused
                    key = self.engine.current.key
                    if key != last_key or time.monotonic() - last_save >= SAVE_EVERY:
                        self._save()
                        last_save, last_key = time.monotonic(), key
                        self._backup()
                    self.last_check = time.monotonic()
                except Exception:
                    log.exception("A check failed; trying again")
                self._stop.wait(1)
            self._save()
            self.db.drop_unconfirmed()
        finally:
            self.db.close()

    def sample(self):
        self._load_settings()
        window = winapi.front_window()
        exe, path = winapi.front_app(window)
        t, slept, changed = self.clock.read()
        locked = winapi.is_locked() or exe in LOCK_SCREENS
        if exe and not locked:
            self._front, self._site = exe, self._sites.current(window, exe)
            if exe not in self._names:
                self._names[exe] = (
                    winapi.display_name(path) or exe.removesuffix(".exe").capitalize()
                )
        # With no front window, such as during a UAC prompt, keep the previous app.
        app, site = self._front, self._site
        idle = winapi.idle_seconds()
        sound = mic = False
        if idle >= CHECK_MEDIA_AFTER and not locked:
            try:
                sound = app in winapi.playing_apps()
            except OSError as error:
                log.warning("Could not read sound: %s", error)
            mic = bool(winapi.microphone_users() - self._ignore_mic)
        return Sample(
            t=t, app=app, site=site, idle=idle, sound=sound, mic=mic, locked=locked,
            paused=self._paused_until < 0 or t < self._paused_until,
            excluded=app in self._excluded or covered(site, self._excluded_sites),
            never_idle=app in self._never_idle,
            slept=slept, clock_changed=changed,
        )

    def _load_settings(self):
        version = self.db.data_version()
        if version == self._settings_version:
            return
        self.engine.idle_seconds = float(self.db.get("idle_seconds"))
        self.engine.cap_seconds = float(self.db.get("cap_seconds"))
        self._paused_until = float(self.db.get("paused_until"))  # -1 = until resumed
        self._excluded = self.db.flagged("excluded")
        self._excluded_sites = self.db.excluded_sites()
        self._never_idle = self.db.flagged("never_idle")
        self._ignore_mic = self.db.flagged("ignore_mic")
        erased = self.db.get("erased")
        if erased != self._erased:
            self.engine.forget()
            self._erased = erased
        self._settings_version = version

    def _save(self):
        changed, deleted = self.engine.take_changes()
        try:
            self.db.save(
                changed, deleted, self.engine.confirmed, lambda exe: self._names.get(exe, exe),
                self._erased,
            )
        except Exception:
            # Keep the changes for the next attempt, without duplicates.
            newer = [s for s in self.engine.changed if s not in changed]
            self.engine.changed = changed + newer
            self.engine.deleted = deleted + self.engine.deleted
            raise

    def _backup(self):
        if self._backup_day != date.today():
            self._backup_day = date.today()  # at most one attempt a day
            self.db.daily_backup()
