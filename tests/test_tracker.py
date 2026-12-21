"""The tracker loop, with a fake Windows in place of the real one."""

import sqlite3
import tempfile
import unittest
from unittest import mock

from screentime import tracker as tracker_module
from screentime.db import Database
from screentime.tracker import AlreadyRunning, Tracker


class FakeWindows:
    """Stands in for winapi, the clock and the one-second wait."""

    def __init__(self):
        self.t = 1_800_000_000.0
        self.front = "a.exe"
        self.window = 1
        self.idle = 0.0
        self.locked = False
        self.playing = {}
        self.mic = set()
        self.mic_checks = 0
        self.media_checks = 0
        self.shown = []
        self.kept_on = False
        self.script = []
        self.stopped = False

    # winapi
    def claim_single_instance(self, name):
        return 1

    def init_com(self):
        pass

    def front_window(self):
        return self.window

    def front_app(self, window):
        return self.front, self.front and rf"C:\apps\{self.front}"

    def display_name(self, path):
        return path.rsplit("\\", 1)[-1].removesuffix(".exe").upper()

    def is_locked(self):
        return self.locked

    def idle_seconds(self):
        return self.idle

    def playing_apps(self):
        self.media_checks += 1
        if isinstance(self.playing, Exception):
            raise self.playing
        return self.playing

    def microphone_users(self):
        self.mic_checks += 1
        return set(self.mic)

    def visible_windows(self):
        return list(self.shown)

    def display_kept_on(self):
        return self.kept_on

    # Clock
    def read(self):
        return self.t, 0.0, False

    # threading.Event: each wait moves one second on, then runs the next script step
    def is_set(self):
        return self.stopped

    def set(self):
        self.stopped = True

    def wait(self, _):
        self.t += 1
        self.idle += 1
        if self.script:
            self.script.pop(0)()
        else:
            self.stopped = True


class TrackerCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.windows = FakeWindows()
        for name, value in (("winapi", self.windows), ("Clock", lambda: self.windows)):
            patch = mock.patch.object(tracker_module, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.db = Database(self.folder)
        self.addCleanup(self.db.close)

    def make(self):
        tracker = Tracker(self.folder)
        tracker._stop = self.windows
        return tracker

    def run_steps(self, *steps):
        """Run the tracker, one step a second. A step is a dict of signals or a function."""
        def action(step):
            return step if callable(step) else lambda: vars(self.windows).update(step)

        self.windows.script = [action(s) for s in steps]
        tracker = self.make()
        tracker.run()
        return tracker

    def rows(self):
        return [
            (r["exe"] or r["state"], round(r["end"] - r["start"]))
            for r in self.db.segments(0, 1e12)
        ]

    def sample(self, **signals):
        vars(self.windows).update(signals)
        tracker = self.make()
        tracker.db, tracker.clock = self.db, self.windows
        tracker.engine = mock.Mock()
        tracker._settings_version = None
        self.tracker = tracker
        return tracker.sample()


class TrackerTest(TrackerCase):
    def test_app_switches_are_stored_with_display_names(self):
        typing = {"idle": 0}
        self.run_steps(typing, typing, {"front": "b.exe", "idle": 0}, typing, typing)
        self.assertEqual(self.rows(), [("a.exe", 3), ("b.exe", 2)])
        self.assertEqual({r["exe"]: r["name"] for r in self.db.apps()}, {"a.exe": "A", "b.exe": "B"})

    def test_stopping_drops_time_after_the_last_input(self):
        self.run_steps({"idle": 0}, {"idle": 0}, {}, {}, {})
        self.assertEqual(self.rows(), [("a.exe", 2)])

    def test_restart_records_the_time_between_runs(self):
        self.run_steps({"idle": 0}, {"idle": 0})
        self.windows.t += 100
        self.windows.idle, self.windows.stopped = 0, False
        with mock.patch("screentime.db.time.time", lambda: self.windows.t):
            self.run_steps({"idle": 0}, {"idle": 0})
        self.assertEqual([name for name, _ in self.rows()], ["a.exe", "not_running", "a.exe"])

    def test_pause_from_another_connection_takes_effect_while_running(self):
        typing = {"idle": 0}

        def pause():
            self.windows.idle = 0
            self.db.set("paused_until", -1)

        def resume():
            self.windows.idle = 0
            self.db.set("paused_until", 0)

        self.run_steps(typing, pause, typing, typing, resume, typing)
        self.assertEqual(self.rows(), [("a.exe", 2), ("paused", 3), ("a.exe", 1)])

    def test_timed_pause_ends_by_itself(self):
        self.db.set("paused_until", self.windows.t + 60)
        self.assertTrue(self.sample().paused)
        self.windows.t += 60
        self.assertFalse(self.tracker.sample().paused)

    def test_idle_time_setting_is_used(self):
        self.db.set("idle_seconds", 60)
        self.run_steps(*[{}] * 90)
        self.assertEqual([name for name, _ in self.rows()], ["away"])

    def test_one_failed_check_does_not_stop_tracking(self):
        real = self.windows.front_app
        calls = iter([real, mock.Mock(side_effect=OSError("boom")), real])
        self.windows.front_app = lambda window: next(calls, real)(window)
        with self.assertLogs("screentime.tracker", "ERROR"):
            self.run_steps(*[{"idle": 0}] * 5)
        self.assertEqual(self.rows(), [("a.exe", 5)])

    def test_failed_save_is_retried_without_loss_or_duplicates(self):
        real, calls = Database.save, []

        def flaky(*args):
            calls.append(1)
            if len(calls) in (2, 3):  # the switch to b.exe, and the first retry
                raise sqlite3.OperationalError("database is locked")
            return real(*args)

        with mock.patch.object(Database, "save", flaky):
            with self.assertLogs("screentime.tracker", "ERROR"):
                self.run_steps(
                    {"idle": 0}, {"front": "b.exe", "idle": 0}, {"idle": 0}, {"idle": 0}
                )
        self.assertGreater(len(calls), 3)
        self.assertEqual(self.rows(), [("a.exe", 2), ("b.exe", 2)])

    def test_no_front_window_keeps_the_previous_app(self):
        self.sample(front="a.exe")
        self.windows.front = None
        self.assertEqual(self.tracker.sample().app, "a.exe")

    def test_lock_screen_counts_as_locked_and_not_as_an_app(self):
        sample = self.sample(front="lockapp.exe")
        self.assertTrue(sample.locked)
        self.assertNotEqual(sample.app, "lockapp.exe")

    def test_only_the_front_apps_sound_counts(self):
        self.assertFalse(self.sample(idle=60, playing={"spotify.exe": 0.5}).sound)
        self.assertTrue(self.sample(idle=60, playing={"a.exe": 0.5}).sound)

    def test_ignored_sound_does_not_count(self):
        # A program that only listens is ignored from the start, before it is ever recorded.
        self.assertFalse(self.sample(idle=60, front="rainmeter.exe", playing={"rainmeter.exe": 0.5}).sound)
        self.db.set_app_flag("a.exe", "ignore_sound", True)
        self.assertFalse(self.sample(idle=60, front="a.exe", playing={"a.exe": 0.5}).sound)
        self.db.set_app_flag("a.exe", "ignore_sound", False)
        self.assertTrue(self.sample(idle=60, front="a.exe", playing={"a.exe": 0.5}).sound)

    def test_unticking_ignore_sound_for_a_listener_makes_its_sound_count(self):
        self.db.set_app_flag("rainmeter.exe", "ignore_sound", False)
        self.assertTrue(self.sample(idle=60, front="rainmeter.exe", playing={"rainmeter.exe": 0.5}).sound)

    def test_sound_and_microphone_are_only_checked_when_needed(self):
        self.sample(idle=5)
        self.assertEqual((self.windows.media_checks, self.windows.mic_checks), (1, 0))
        self.sample(idle=60, locked=True)
        self.assertEqual((self.windows.media_checks, self.windows.mic_checks), (1, 0))

    def test_sound_errors_are_treated_as_silence(self):
        with self.assertLogs("screentime.tracker", "WARNING"):
            sample = self.sample(idle=60, playing=OSError("audio service stopped"), mic={"zoom.exe"})
        self.assertFalse(sample.sound)
        self.assertTrue(sample.mic)

    def test_ignored_microphone_app_does_not_hide_a_real_call(self):
        self.db.set_app_flag("voicemod.exe", "ignore_mic", True)
        self.assertFalse(self.sample(idle=60, mic={"voicemod.exe"}).mic)
        self.assertTrue(self.sample(idle=60, mic={"voicemod.exe", "zoom.exe"}).mic)

    def test_app_settings_apply_to_the_front_app(self):
        self.db.set_app_flag("a.exe", "never_idle", True)
        self.db.set_app_flag("b.exe", "excluded", True)
        first = self.sample(front="a.exe")
        second = self.sample(front="b.exe")
        self.assertEqual((first.never_idle, first.excluded), (True, False))
        self.assertEqual((second.never_idle, second.excluded), (False, True))

    def test_excluded_app_is_stored_without_its_name(self):
        self.db.set_app_flag("secret.exe", "excluded", True)
        self.run_steps({"idle": 0}, {"front": "secret.exe", "idle": 0}, {"idle": 0})
        self.assertEqual(self.rows(), [("a.exe", 2), ("excluded", 1)])

    def test_second_copy_is_refused(self):
        self.windows.claim_single_instance = lambda name: None
        with self.assertRaises(AlreadyRunning):
            self.make()


if __name__ == "__main__":
    unittest.main()
