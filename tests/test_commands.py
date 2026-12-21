import contextlib
import io
import tempfile
import time
import unittest
from datetime import datetime
from unittest import mock

from screentime import __main__ as commands
from screentime.db import Database
from screentime.rules import Segment


class CommandsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.db = Database(self.folder)
        self.addCleanup(self.db.close)

    def run_command(self, *args):
        output = io.StringIO()
        with mock.patch("sys.argv", ["screentime", "--data", self.folder, *args]), \
                contextlib.redirect_stdout(output):
            commands.main()
        return output.getvalue()

    def add_day(self):
        nine = datetime(2026, 12, 13, 9).timestamp()
        self.db.save(
            [
                Segment(nine, nine + 3600, "active", "word.exe", "input"),
                Segment(nine + 3600, nine + 4200, "away"),
                Segment(nine + 4200, nine + 7800, "active", "chrome.exe", "input"),
                Segment(nine + 7800, nine + 9600, "active", "word.exe", "sound"),
            ],
            [], nine + 9600, lambda exe: exe.removesuffix(".exe").title(),
        )

    def test_duration(self):
        for seconds, text in ((0, "0m 00s"), (59.6, "1m 00s"), (3599, "59m 59s"),
                              (3600, "1h 00m"), (3 * 3600 + 5 * 60, "3h 05m")):
            self.assertEqual(commands.duration(seconds), text)

    def test_today_adds_up_each_app_longest_first(self):
        self.add_day()
        lines = [" ".join(x.split()) for x in self.run_command("today", "2026-12-13").splitlines()]
        self.assertEqual(
            lines,
            ["Sunday 13 December 2026: 2h 30m", "1h 30m Word", "1h 00m Chrome",
             "Categories", "2h 30m Uncategorized (neutral)", "Not counted", "10m 00s Away"],
        )

    def test_another_day_is_empty(self):
        self.add_day()
        self.assertIn("0m 00s", self.run_command("today", "2026-12-12"))

    def test_gaps_lists_times_and_reasons(self):
        self.add_day()
        output = self.run_command("gaps", "2026-12-13")
        self.assertEqual(output.split(), "10:00:00 to 10:10:00 10m 00s Away".split())

    def test_every_gap_reason_has_a_label(self):
        noon = datetime(2026, 12, 13, 12).timestamp()
        states = ("away", "locked", "paused", "excluded", "not_running")
        self.db.save([Segment(noon + i, noon + i + 1, s) for i, s in enumerate(states)], [], 0)
        self.assertEqual(len(self.run_command("gaps", "2026-12-13").splitlines()), len(states))

    def test_pause_and_resume(self):
        self.run_command("pause")
        self.assertEqual(float(self.db.get("paused_until")), -1)
        self.run_command("pause", "15")
        self.assertAlmostEqual(float(self.db.get("paused_until")), time.time() + 900, delta=5)
        self.run_command("resume")
        self.assertEqual(float(self.db.get("paused_until")), 0)

    def test_idle_time_has_a_minimum(self):
        self.run_command("idle", "10")
        with self.assertRaises(SystemExit):
            self.run_command("idle", "0")
        self.assertEqual(float(self.db.get("idle_seconds")), 600)

    def test_app_settings_ignore_case_and_switch_off_again(self):
        output = self.run_command("app", "Ableton.EXE", "--never-idle", "on", "--ignore-mic", "on")
        self.assertIn("never idle, ignore mic", output)
        self.assertEqual(self.db.flagged("never_idle"), {"ableton.exe"})
        self.run_command("app", "ableton.exe", "--never-idle", "off")
        self.assertEqual(self.db.flagged("never_idle"), set())
        self.assertEqual(self.db.flagged("ignore_mic"), {"ableton.exe"})
        output = self.run_command("app", "obs-helper.exe", "--ignore-sound", "on")
        self.assertIn("ignore sound", output)
        self.assertEqual(self.db.flagged("ignore_sound"), {"obs-helper.exe"})


if __name__ == "__main__":
    unittest.main()
