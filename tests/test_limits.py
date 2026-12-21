import csv
import io
import json
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from screentime.alerts import due
from screentime.db import Database
from screentime.report import day_summary, export, focus, limits
from screentime.rules import Segment
from tests.test_categories import DAY, CategoryCase, at
from tests.test_tracker import TrackerCase
from tests.test_web import DashboardCase


class LimitCase(CategoryCase):
    def limit(self, kind, key, minutes):
        target = {"app": self.db.app_id, "site": self.db.site_id, "category": self.named}[kind](key)
        self.db.set_limit(kind, target, minutes)

    def used(self, now):
        self.db.set("confirmed", now)
        return {r["name"]: r["seconds"] / 3600 for r in limits(self.db, now)}

    def titles(self, now, confirmed=None):
        self.db.set("confirmed", now if confirmed is None else confirmed)
        return [title for title, _ in due(self.db, now)]


class LimitTest(LimitCase):
    def test_apps_sites_and_categories(self):
        self.use(DAY, 9, 1, "chrome.exe", "m.youtube.com")
        self.use(DAY, 10, 2, "chrome.exe", "github.com")
        self.use(DAY, 12, 3)
        self.use(DAY - timedelta(days=1), 9, 5)
        for limit in (("app", "chrome.exe"), ("site", "youtube.com"), ("category", "Work")):
            self.limit(*limit, 60)
        self.assertEqual(self.used(at(DAY, 20)), {"chrome.exe": 3, "youtube.com": 1, "Work": 5})

    def test_a_subdomain_with_its_own_limit_is_separate(self):
        self.use(DAY, 9, 1, "chrome.exe", "music.youtube.com")
        self.use(DAY, 10, 2, "chrome.exe", "m.youtube.com")
        self.limit("site", "youtube.com", 60)
        self.assertEqual(self.used(at(DAY, 20)), {"youtube.com": 3})
        self.limit("site", "music.youtube.com", 60)
        self.assertEqual(self.used(at(DAY, 20)), {"youtube.com": 2, "music.youtube.com": 1})

    def test_each_alert_comes_once_a_day(self):
        self.limit("app", "code.exe", 60)
        self.use(DAY, 9, 1)
        self.assertEqual(self.titles(at(DAY, 9.79)), [])
        self.assertEqual(self.titles(at(DAY, 9.8)), ["code.exe: 80% of your daily limit"])
        self.assertEqual(self.titles(at(DAY, 9.9)), [])
        self.assertEqual(self.titles(at(DAY, 10)), ["code.exe: daily limit reached"])
        self.assertEqual(self.titles(at(DAY, 23)), [])
        tomorrow = DAY + timedelta(days=1)
        self.assertEqual(self.titles(at(tomorrow, 8)), [])
        self.use(tomorrow, 9, 1)
        self.assertEqual(self.titles(at(tomorrow, 9.8)), ["code.exe: 80% of your daily limit"])

    def test_use_after_midnight_counts_towards_the_same_evening(self):
        self.limit("app", "code.exe", 120)
        self.use(DAY, 23, 2)
        self.assertEqual(self.titles(at(DAY, 25)), ["code.exe: daily limit reached"])
        self.assertEqual(self.titles(at(DAY, 27.9)), [])
        self.assertEqual(self.used(at(DAY, 28.1)), {"code.exe": 0})

    def test_idle_time_never_triggers_an_alert(self):
        self.limit("app", "code.exe", 60)
        self.use(DAY, 9, 1)  # stored, but the last activity was at 9:30
        self.assertEqual(self.titles(at(DAY, 10), confirmed=at(DAY, 9.5)), [])
        self.assertEqual(self.titles(at(DAY, 10), confirmed=at(DAY - timedelta(days=1), 9)), [])

    def test_passing_both_levels_at_once_gives_one_alert(self):
        self.use(DAY, 9, 2)
        self.limit("category", "Work", 60)
        self.assertEqual(self.titles(at(DAY, 11)), ["Work: daily limit reached"])
        self.assertEqual(self.titles(at(DAY, 11)), [])

    def test_a_changed_limit_can_alert_again_but_an_unchanged_one_cannot(self):
        self.use(DAY, 9, 2)
        self.limit("app", "code.exe", 60)
        self.titles(at(DAY, 11))
        self.limit("app", "code.exe", 60)
        self.assertEqual(self.titles(at(DAY, 11)), [])
        self.limit("app", "code.exe", 140)
        self.assertEqual(self.titles(at(DAY, 11)), ["code.exe: 80% of your daily limit"])

    def test_deleting_a_category_removes_its_limit(self):
        self.limit("category", "Work", 60)
        self.db.delete_category(self.named("Work"))
        self.assertEqual(limits(self.db, at(DAY, 12)), [])


class FocusTest(LimitCase):
    def start(self, hour, hours, task="Essay"):
        self.db.start_focus(task, hours * 3600, at(DAY, hour))

    def split(self, session):
        return {k: round(v / 60) for k, v in session["split"].items() if v}

    def test_time_is_split_by_rating_and_reason(self):
        nine = at(DAY, 9)
        kinds = [("active", "code.exe"), ("active", "odd.exe"), ("active", "vlc.exe"), ("away",),
                 ("locked",), ("paused",), ("excluded",), ("not_running",)]
        # 10 minutes of each, and the session covers half of the first and 10 minutes of nothing.
        self.add(*((nine + i * 600, nine + i * 600 + 600, *k) for i, k in enumerate(kinds)))
        self.db.start_focus("Essay", 85 * 60, nine + 300)
        self.assertEqual(len(due(self.db, at(DAY, 11))), 0)  # ended over 5 minutes before
        session, = focus(self.db, at(DAY, 11))["sessions"]
        self.assertEqual(self.split(session), {
            "productive": 5, "neutral": 10, "distracting": 10, "away": 20, "untracked": 40,
        })
        self.assertEqual(sum(session["split"].values()), session["end"] - session["start"])

    def test_the_end_is_announced_once(self):
        self.start(9, 1)
        self.assertEqual(self.titles(at(DAY, 9.9)), [])
        self.assertEqual(self.titles(at(DAY, 10) + 2), ["Focus session finished"])
        self.assertEqual(self.titles(at(DAY, 10) + 4), [])
        self.assertEqual(focus(self.db, at(DAY, 12))["sessions"][0]["end"], at(DAY, 10))

    def test_stopping_early(self):
        self.start(9, 1)
        self.assertIsNotNone(focus(self.db, at(DAY, 9.5))["running"])
        self.assertTrue(self.db.stop_focus(at(DAY, 9.5)))
        self.assertFalse(self.db.stop_focus(at(DAY, 9.6)))
        data = focus(self.db, at(DAY, 12))
        self.assertIsNone(data["running"])
        self.assertEqual(data["sessions"][0]["end"], at(DAY, 9.5))
        self.assertEqual(self.titles(at(DAY, 10)), [])

    def test_seconds_not_saved_yet_are_not_untracked(self):
        self.use(DAY, 9, 0.5)
        self.start(9, 1)
        session = focus(self.db, at(DAY, 9.5) + 8)["running"]
        self.assertEqual(self.split(session), {"productive": 30})


class EraseTest(LimitCase):
    def file_contains(self, text):
        return any(text.encode() in p.read_bytes() for p in Path(self.folder).rglob("*") if p.is_file())

    def rows(self):
        return [(r["start"], r["end"], r["exe"] or r["state"]) for r in self.db.segments(0, 1e12)]

    def test_one_day_is_removed_and_its_neighbours_are_not(self):
        start, end = self.db.day_bounds(DAY)
        self.add(
            (start - 100, start + 50, "active", "late.exe", "input"),
            (start + 50, end - 50, "active", "only.exe", "input"),
            (end - 50, end + 100, "active", "early.exe", "input"),
        )
        self.db.start_focus("Essay", 60, start + 60)
        self.db.stop_focus(start + 100)
        self.db.erase(DAY)
        self.assertEqual(self.rows(), [(start - 100, start, "late.exe"), (end, end + 100, "early.exe")])
        self.assertEqual({a["exe"] for a in self.db.apps()}, {"late.exe", "early.exe"})
        self.assertEqual(focus(self.db)["sessions"], [])

    def test_a_record_longer_than_the_day_is_split(self):
        start, end = self.db.day_bounds(DAY)
        row = Segment(start - 100, end + 100, "paused")
        self.db.save([row], [], 0)
        self.db.erase(DAY)
        self.assertEqual(self.rows(), [(start - 100, start, "paused"), (end, end + 100, "paused")])
        row.end += 50  # the tracker is still extending it
        self.db.save([row], [], 0)
        self.assertEqual(self.rows()[1], (end, end + 150, "paused"))

    def test_nothing_survives_in_the_files(self):
        self.use(DAY, 9, 1, "veryprivateapp.exe", "very-private-site.example")
        self.db.start_focus("very private task", 60, at(DAY, 9))
        self.db.daily_backup()
        self.assertTrue(self.file_contains("veryprivateapp"))
        self.db.erase()
        for text in ("veryprivateapp", "very-private-site", "very private task"):
            self.assertFalse(self.file_contains(text), text)
        self.assertEqual(len(list((Path(self.folder) / "backups").iterdir())), 1)

    def test_settings_stay(self):
        for exe in ("flag.exe", "limited.exe", "plain.exe"):
            self.use(DAY, 9, 0, exe)
        self.db.set_app_flag("flag.exe", "never_idle", True)
        self.limit("app", "limited.exe", 60)
        self.db.set_site_excluded("secret.example", True)
        self.db.set("idle_seconds", 120)
        sites = self.db.con.execute("SELECT count(*) FROM site").fetchone()[0]
        self.db.erase()
        self.assertEqual({a["exe"] for a in self.db.apps()}, {"flag.exe", "limited.exe"})
        self.assertEqual(self.db.excluded_sites(), {"secret.example"})
        self.assertEqual(self.db.con.execute("SELECT count(*) FROM site").fetchone()[0], sites)
        self.assertEqual((self.db.get("idle_seconds"), len(self.db.limits())), ("120", 1))


class EraseWhileTrackingTest(TrackerCase):
    def test_the_tracker_does_not_write_deleted_time_back(self):
        typing = {"idle": 0}

        def erase():
            self.windows.idle = 0
            self.db.erase()
            self.erased_at = self.windows.t

        self.run_steps(*[typing] * 20, erase, *[typing] * 15)
        self.assertEqual(self.rows(), [("a.exe", 15)])
        self.assertGreaterEqual(self.db.segments(0, 1e12)[0]["start"], self.erased_at)

    def test_a_deletion_between_a_check_and_its_save(self):
        real, done = Database.save, []

        def save(db, *args, **options):
            if len(done) == 1:
                self.db.erase()
            done.append(1)
            return real(db, *args, **options)

        with mock.patch.object(Database, "save", save):
            self.run_steps({"idle": 0}, {"front": "b.exe", "idle": 0}, {"front": "c.exe", "idle": 0},
                           {"idle": 0}, {"idle": 0})
        # b.exe was seen before the deletion but not saved yet.
        self.assertEqual({name for name, _ in self.rows()}, {"c.exe"})

    def test_deleting_an_old_day_does_not_disturb_the_current_one(self):
        day = self.db.day_of(self.windows.t) - timedelta(days=3)
        start = self.db.day_bounds(day)[0]
        self.db.save([Segment(start, start + 60, "active", "old.exe", "input")], [], 0)

        def erase():
            self.windows.idle = 0
            self.db.erase(day)

        with mock.patch("screentime.db.time.time", lambda: self.windows.t):
            self.run_steps(*[{"idle": 0}] * 5, erase, *[{"idle": 0}] * 5)
        self.assertEqual(self.rows()[-1], ("a.exe", 11))
        self.assertNotIn("old.exe", [name for name, _ in self.rows()])


class SettingsApiTest(DashboardCase):
    use, named = CategoryCase.use, CategoryCase.named

    def post(self, path, **body):
        return self.ask("POST", path, json.dumps(body), origin=self.origin)[:2]

    def test_limits(self):
        self.use(DAY, 9, 1, "chrome.exe", "a.com")
        for kind, key in (("app", "chrome.exe"), ("site", "new.example"), ("category", self.named("Work"))):
            self.assertEqual(self.post("/api/limit", kind=kind, key=key, minutes=30)[0], 200)
        data = self.post("/api/limit", kind="app", key="chrome.exe", minutes=45)[1]
        self.assertEqual([(r["name"], r["minutes"]) for r in data["limits"]],
                         [("chrome.exe", 45), ("new.example", 30), ("Work", 30)])
        self.assertEqual(len(self.ask("GET", "/api/day")[1]["limits"]), 3)
        self.assertEqual(self.ask("GET", f"/api/day?date={DAY - timedelta(days=9)}")[1]["limits"], [])
        data = self.post("/api/limit/delete", id=data["limits"][0]["id"])[1]
        self.assertEqual(len(data["limits"]), 2)

    def test_app_idle_and_site_settings(self):
        self.use(DAY, 9, 1)
        self.post("/api/app", key="code.exe", flag="never_idle", on=True)
        self.post("/api/exclude-site", key="WWW.Secret.example", on=True)
        data = self.post("/api/idle", minutes=10)[1]
        self.assertEqual((data["idle_minutes"], data["excluded_sites"]), (10, ["secret.example"]))
        self.assertTrue(data["apps"][0]["never_idle"])
        self.assertEqual(self.post("/api/exclude-site", key="secret.example", on=False)[1]["excluded_sites"], [])

    def test_ignore_sound_setting(self):
        self.use(DAY, 9, 1, "overlay.exe")
        data = self.post("/api/app", key="overlay.exe", flag="ignore_sound", on=True)[1]
        self.assertTrue(data["apps"][0]["ignore_sound"])
        self.assertEqual(self.db.sound_ignored() & {"overlay.exe"}, {"overlay.exe"})
        data = self.post("/api/app", key="overlay.exe", flag="ignore_sound", on=False)[1]
        self.assertFalse(data["apps"][0]["ignore_sound"])
        self.assertEqual(self.post("/api/app", key="overlay.exe", flag="ignore_sound", on=1)[0], 400)

    def test_cap(self):
        self.use(DAY, 1, 1)
        self.assertEqual(self.ask("GET", "/api/settings")[1]["cap_hours"], 3)
        status, data = self.post("/api/cap", hours=6)
        self.assertEqual((status, data["cap_hours"]), (200, 6))
        self.assertEqual(self.db.get("cap_seconds"), "21600")
        for bad in ({}, {"hours": 0}, {"hours": 25}, {"hours": "3"}, {"hours": True}, {"hours": 1.5}):
            self.assertEqual(self.post("/api/cap", **bad)[0], 400)

    def test_day_start(self):
        self.use(DAY, 1, 1)
        self.assertEqual(self.ask("GET", "/api/settings")[1]["day_start_hour"], 4)
        self.assertEqual(day_summary(self.db, DAY)["total"], 0)
        status, data = self.post("/api/day-start", hour=0)
        self.assertEqual((status, data["day_start_hour"], data["first_day"]), (200, 0, DAY.isoformat()))
        self.assertEqual(day_summary(self.db, DAY)["total"], 3600)

    def test_focus(self):
        status, data = self.post("/api/focus/start", task="  Write   essay ", minutes=25)
        self.assertEqual((status, data["running"]["task"]), (200, "Write essay"))
        self.assertEqual(self.post("/api/focus/start", task="Second", minutes=25)[0], 400)
        data = self.post("/api/focus/stop")[1]
        self.assertIsNone(data["running"])
        data = self.post("/api/focus/delete", id=data["sessions"][0]["id"])[1]
        self.assertEqual(data["sessions"], [])

    def test_a_session_whose_time_is_up_does_not_block_the_next(self):
        self.db.start_focus("Old", 60, time.time() - 600)
        self.assertEqual(self.post("/api/focus/start", minutes=25)[0], 200)

    def test_erase(self):
        self.use(DAY, 9, 1)
        self.use(DAY - timedelta(days=1), 9, 1)
        real = Database.day_of
        with mock.patch.object(Database, "day_of", lambda db, when=None: DAY if when is None else real(db, when)):
            self.assertEqual(self.post("/api/erase", date=DAY.isoformat())[0], 200)
        self.assertEqual(day_summary(self.db, DAY)["total"], 0)
        self.assertEqual(day_summary(self.db, DAY - timedelta(days=1))["total"], 3600)
        self.assertEqual(self.post("/api/erase", everything=True)[0], 200)
        self.assertEqual(self.db.segments(0, 1e12), [])

    def test_bad_requests_change_nothing(self):
        self.use(DAY, 9, 1)
        before = self.db.con.execute("SELECT count(*) FROM site").fetchone()[0]
        for path, body in (
            ("/api/erase", {}), ("/api/erase", {"everything": 1 == 2}), ("/api/erase", {"date": None}),
            ("/api/erase", {"everything": True, "date": DAY.isoformat()}),
            ("/api/erase", {"date": "x"}), ("/api/erase", {"date": "2001-01-01"}),
            ("/api/limit", {"kind": "app", "key": "none.exe", "minutes": 5}),
            ("/api/limit", {"kind": "app", "key": "code.exe", "minutes": 0}),
            ("/api/limit", {"kind": "app", "key": "code.exe", "minutes": 1441}),
            ("/api/limit", {"kind": "app", "key": "code.exe", "minutes": 5.5}),
            ("/api/limit", {"kind": "app", "key": "code.exe", "minutes": True}),
            ("/api/limit", {"kind": "site", "key": "https://a.com/x", "minutes": 5}),
            ("/api/limit", {"kind": "site", "key": "nodots", "minutes": 5}),
            ("/api/limit", {"kind": "category", "key": 999, "minutes": 5}),
            ("/api/limit", {"kind": ["app"], "key": "code.exe", "minutes": 5}),
            ("/api/limit/delete", {"id": 1}), ("/api/idle", {"minutes": 0}), ("/api/idle", {"minutes": 61}),
            ("/api/cap", {"hours": 0}), ("/api/cap", {"hours": 25}), ("/api/cap", {}),
            ("/api/day-start", {}), ("/api/day-start", {"hour": -1}), ("/api/day-start", {"hour": 12}),
            ("/api/day-start", {"hour": "4"}), ("/api/day-start", {"hour": True}),
            ("/api/app", {"key": "code.exe", "flag": "name", "on": True}),
            ("/api/app", {"key": "code.exe", "flag": "excluded", "on": 1}),
            ("/api/app", {"key": "none.exe", "flag": "excluded", "on": True}),
            ("/api/exclude-site", {"key": "", "on": True}), ("/api/exclude-site", {"key": "a.com"}),
            ("/api/focus/start", {"task": "x" * 81, "minutes": 5}), ("/api/focus/start", {"task": "x"}),
            ("/api/focus/start", {"task": 5, "minutes": 5}), ("/api/focus/start", {"minutes": 481}),
            ("/api/focus/stop", {}), ("/api/focus/delete", {"id": 1}),
        ):
            self.assertEqual(self.post(path, **body)[0], 400, (path, body))
            other = self.ask("POST", path, json.dumps(body), origin="https://evil.example")
            self.assertEqual(other[0], 403, path)
        self.assertEqual(day_summary(self.db, DAY)["total"], 3600)
        self.assertEqual((self.db.limits(), self.db.get("idle_seconds")), ([], "300"))
        self.assertEqual(self.db.get("cap_seconds"), "10800")
        self.assertEqual(self.db.get("day_start_hour"), "4")
        self.assertEqual(self.db.con.execute("SELECT count(*) FROM site").fetchone()[0], before)

    def test_export(self):
        self.use(DAY, 9, 1, "chrome.exe", "github.com")
        self.use(DAY, 10, 0.5, "x.exe")
        self.add((at(DAY, 11), at(DAY, 12), "away"))
        self.db.con.execute("UPDATE app SET name='=HYPERLINK(\"x\"), ?' WHERE exe='x.exe'")
        status, content, headers = self.ask("GET", "/api/export.csv")
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        rows = list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline="")))
        self.assertEqual([(r["website"], r["category"], r["seconds"], r["state"]) for r in rows], [
            ("github.com", "Work", "3600.0", "active"), ("", "Uncategorized", "1800.0", "active"),
            ("", "", "3600.0", "away"),
        ])
        self.assertEqual(datetime.fromisoformat(rows[0]["start"]).timestamp(), at(DAY, 9))
        self.assertEqual(rows[1]["app"], "'=HYPERLINK(\"x\"), ?")


if __name__ == "__main__":
    unittest.main()
