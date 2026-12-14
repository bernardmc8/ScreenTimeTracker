import sqlite3
import tempfile
import unittest
from datetime import date, datetime
from unittest import mock

from screentime import db as db_module
from screentime.db import Database
from screentime.rules import Segment
from screentime.tracker import Clock


class DatabaseTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.db = Database(self.folder.name)
        self.addCleanup(lambda: self.db.close())

    def rows(self):
        return [(r["start"], r["end"], r["state"], r["exe"]) for r in self.db.segments(0, 1e12)]

    def test_save_updates_and_deletes(self):
        one, two = Segment(10, 20, "active", "a.exe", "input"), Segment(20, 30, "away")
        self.db.save([one, two], [], 20)
        one.end = 15
        self.db.save([one], [two], 15)
        self.assertEqual(self.rows(), [(10, 15, "active", "a.exe")])

    def test_failed_save_changes_nothing(self):
        good, bad = Segment(10, 20, "active", "a.exe", "input"), Segment(30, 20, "away")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.save([good, bad], [], 20)
        self.assertEqual(self.rows(), [])
        self.assertIsNone(good.id)

    def test_recovery_after_a_crash(self):
        self.db.save(
            [
                Segment(0, 100, "active", "a.exe", "input"),
                Segment(100, 140, "active", "b.exe", "input"),
                Segment(140, 160, "active", "c.exe", "input"),
            ],
            [], 120,
        )
        self.db.recover(now=500)
        self.assertEqual(
            self.rows(),
            [(0, 100, "active", "a.exe"), (100, 120, "active", "b.exe"),
             (120, 500, "not_running", None)],
        )

    def test_recovery_after_a_crash_while_paused(self):
        self.db.save([Segment(0, 50, "active", "a.exe", "input"), Segment(50, 90, "paused")], [], 50)
        self.db.recover(now=200)
        self.assertEqual(self.rows()[1:], [(50, 90, "paused", None), (90, 200, "not_running", None)])

    def test_first_start_records_no_gap(self):
        self.db.recover(now=500)
        self.assertEqual(self.rows(), [])

    def test_days_are_clipped_at_four_in_the_morning(self):
        four = datetime(2026, 12, 14, 4).timestamp()
        self.db.save([Segment(four - 60, four + 90, "active", "a.exe", "input")], [], 0)
        lengths = [
            sum(r["end"] - r["start"] for r in self.db.segments(*self.db.day_bounds(day)))
            for day in (date(2026, 12, 13), date(2026, 12, 14))
        ]
        self.assertEqual(lengths, [60, 90])

    def test_every_time_is_inside_the_day_it_belongs_to(self):
        for hour in (0, 2, 4, 11):
            self.db.set("day_start_hour", hour)
            # A whole year, so that clock changes are covered where the PC has them.
            for when in range(int(datetime(2026, 1, 1).timestamp()), int(datetime(2027, 1, 1).timestamp()), 1800):
                start, end = self.db.day_bounds(self.db.day_of(when))
                self.assertTrue(start <= when < end, (hour, datetime.fromtimestamp(when)))

    def test_late_evenings_belong_to_the_day_before(self):
        night = datetime(2026, 12, 14, 3, 59).timestamp()
        self.assertEqual(self.db.day_of(night), date(2026, 12, 13))
        self.assertEqual(self.db.day_of(night + 60), date(2026, 12, 14))
        self.db.set("day_start_hour", 0)
        self.assertEqual(self.db.day_of(night), date(2026, 12, 14))

    def test_settings_changes_are_visible_to_another_connection(self):
        before = self.db.data_version()
        other = Database(self.folder.name)
        other.set_app_flag("ableton live 12 suite.exe", "never_idle", True)
        other.close()
        self.assertNotEqual(self.db.data_version(), before)
        self.assertEqual(self.db.flagged("never_idle"), {"ableton live 12 suite.exe"})

    def test_backups_keep_seven_days(self):
        folder = self.db.folder / "backups"
        folder.mkdir()
        for day in range(1, 11):
            (folder / f"day-2020-01-{day:02}.db").touch()
        self.db.daily_backup()
        names = sorted(p.name for p in folder.iterdir())
        self.assertEqual(len(names), 7)
        copy = sqlite3.connect(folder / names[-1])
        self.assertEqual(copy.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        copy.close()

    def test_upgrade_backs_up_first_and_rolls_back_on_failure(self):
        self.db.close()
        broken = db_module.MIGRATIONS + ["CREATE TABLE extra (x); CREATE TABLE extra (x);"]
        with mock.patch.object(db_module, "MIGRATIONS", broken):
            with self.assertRaises(sqlite3.OperationalError):
                Database(self.folder.name)
        self.db = Database(self.folder.name)
        self.assertTrue((self.db.folder / "backups" / f"before-v{len(broken)}.db").exists())
        tables = {r[0] for r in self.db.con.execute("SELECT name FROM sqlite_master")}
        self.assertNotIn("extra", tables)


class ClockTest(unittest.TestCase):
    def test_sleep_and_clock_changes(self):
        now = {"wall": 1000.0, "up": 50.0, "awake": 50.0}
        clock = Clock(*(lambda k=k: now[k] for k in ("wall", "up", "awake")))

        def advance(**amounts):
            for key, amount in amounts.items():
                now[key] += amount
            return clock.read()

        self.assertEqual(advance(wall=1, up=1, awake=1), (1001, 0, False))
        self.assertEqual(advance(wall=600, up=600, awake=1), (1601, 599, False))
        self.assertEqual(advance(wall=-3600, up=1, awake=1), (-1999, 0, True))
        self.assertEqual(advance(wall=1, up=1, awake=1), (-1998, 0, False))


if __name__ == "__main__":
    unittest.main()
