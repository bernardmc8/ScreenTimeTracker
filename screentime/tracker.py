"""Samples Windows once a second and stores what the rules decide."""

import hashlib
import logging
import threading
import time
from datetime import date
from pathlib import Path

from . import winapi
from .db import Database
from .defaults import CALL_ONLY, MUSIC
from .rules import FRONT, HIDDEN, SCREEN, Engine, Hearing, Open, Sample
from .sites import SiteReports, covered

log = logging.getLogger(__name__)

SAVE_EVERY = 10
# The microphone only matters once input stops, so do not check it before.
CHECK_MIC_AFTER = 30
# Without input for this long, a video that plays on another display gets the time.
WATCH_AFTER = 60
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
        self._hearing = Hearing()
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
            self._learn_name(exe, path)
        # With no front window, such as during a UAC prompt, keep the previous app.
        app, site = self._front, self._site
        idle = winapi.idle_seconds()
        paused = self._paused_until < 0 or t < self._paused_until
        sound = mic = False
        video = None
        others = frozenset()
        if not locked and not paused:
            sounding, sounding_sites = self._sounds()
            sound = app in sounding
            if site and any(exe == app for exe, _ in sounding_sites):
                sound = (app, site) in sounding_sites  # not another tab of the same browser
            mic = idle >= CHECK_MIC_AFTER and bool(winapi.microphone_users() - self._ignore_mic)
            playing = self._hearing.update(t, sounding | sounding_sites)
            shown = self._shown(window)
            if idle >= WATCH_AFTER and not (sound or mic or app in self._never_idle):
                video = self._video(shown, playing)
                if video:
                    if not self._is_excluded(app, site):
                        shown.append((app, site))  # now only on screen
                    app, site, sound = *video, True
            others = self._others(app, site, shown, playing)
        return Sample(
            t=t, app=app, site=site, idle=idle, sound=sound, mic=mic, locked=locked, paused=paused,
            excluded=self._is_excluded(app, site), never_idle=app in self._never_idle,
            slept=slept, clock_changed=changed, others=others, video=bool(video),
        )

    def _learn_name(self, exe, path):
        if exe not in self._names:
            self._names[exe] = winapi.display_name(path) or exe.removesuffix(".exe").capitalize()

    def _is_excluded(self, app, site):
        return app in self._excluded or covered(site, self._excluded_sites)

    def _sounds(self):
        """Programs that make sound now, and (program, site) for tabs that do."""
        try:
            apps = set(winapi.playing_apps()) - self._ignore_sound
        except OSError as error:
            log.warning("Could not read sound: %s", error)
            return set(), set()
        if apps & CALL_ONLY:
            apps -= CALL_ONLY - winapi.microphone_users()
        return apps, {(exe, site) for exe, site in self._sites.audible() if exe in apps}

    def _shown(self, front):
        """(program, site) for each window on screen. Site is None if there is none or unknown."""
        shown = []
        try:
            windows = winapi.visible_windows()
        except OSError as error:
            log.warning("Could not list the windows: %s", error)
            return []
        for window in windows:
            exe, path = winapi.front_app(window)
            if exe and exe not in LOCK_SCREENS and window != front:
                self._learn_name(exe, path)
                shown.append((exe, self._sites.at(window, exe)))
        return [entry for entry in shown if not self._is_excluded(*entry)]

    def _video(self, shown, playing):
        """The app and site of a video that is on screen, or None."""
        if not winapi.display_kept_on():
            return None
        with_tabs = {p[0] for p in playing if isinstance(p, tuple)}
        for exe, site in shown:
            # A site plays when its own tab does. Go by the program if no tab is known to play.
            heard = (exe, site) in playing if site and exe in with_tabs else exe in playing
            if heard and exe not in MUSIC and not covered(site, MUSIC):
                return exe, site
        return None

    def _others(self, app, site, shown, playing):
        """What is open besides the active app and site: one entry for each."""
        shown_apps = {exe for exe, _ in shown}
        shown_sites = {entry for entry in shown if entry[1]}
        playing_sites = {p for p in playing if isinstance(p, tuple)}
        allowed_sites = {p for p in playing_sites if not self._is_excluded(*p)}
        # A browser that only plays an excluded site must not show up either.
        secret = {exe for exe, _ in playing_sites} - {exe for exe, _ in allowed_sites}
        playing_apps = playing - playing_sites - self._excluded - secret
        result = set()
        for front, on_screen, heard in (
            ((app, None), {(exe, None) for exe in shown_apps}, {(exe, None) for exe in playing_apps}),
            ((app, site), shown_sites, allowed_sites),
        ):
            for what in on_screen | heard:
                place = FRONT if what == front else SCREEN if what in on_screen else HIDDEN
                if place != FRONT or what in heard:
                    result.add(Open(*what, place, what in heard))
        return frozenset(result)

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
        self._ignore_sound = self.db.sound_ignored()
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
