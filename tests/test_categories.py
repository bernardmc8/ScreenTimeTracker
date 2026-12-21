import json
import sqlite3
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

from screentime import db as db_module
from screentime import defaults
from screentime.db import Database
from screentime.report import day_summary, period_bounds, sorting, timeline, trends
from screentime.sites import clean_host
from tests.test_web import Base, DashboardCase

DAY = date(2026, 12, 9)  # a Wednesday


def at(day, hour):
    return datetime(day.year, day.month, day.day).timestamp() + hour * 3600


class CategoryCase(Base):
    def use(self, day, hour, hours, app="code.exe", site=None):
        self.add((at(day, hour), at(day, hour + hours), "active", app, "input", site))

    def named(self, name):
        return next(c["id"] for c in self.db.categories() if c["name"] == name)

    def day(self, day=DAY):
        return {c["name"]: c["seconds"] / 3600 for c in day_summary(self.db, day)["categories"]}


class DefaultsTest(unittest.TestCase):
    def test_sites_are_in_the_form_the_extension_reports(self):
        hosts = [h for text in defaults.SITES.values() for h in text.split()]
        hosts += [h for text in defaults.ADDED_SITES.values() for h in text.split()]
        self.assertEqual([h for h in hosts if clean_host(h) != h], [])
        self.assertEqual(len(hosts), len(set(hosts)))

    def test_programs_are_lower_case_and_listed_once(self):
        patterns = [p for p, _ in defaults._PATTERNS + defaults._ADDED_PATTERNS]
        self.assertEqual([p for p in patterns if p != p.lower().strip() or not p], [])
        self.assertEqual(len(patterns), len(set(patterns)))

    def test_names_with_a_version(self):
        self.assertEqual(defaults.app_category("ableton live 12 suite.exe"), 3)
        self.assertIsNone(defaults.app_category("my code.exe"))
        self.assertEqual(defaults.app_category("cubase13.exe"), 3)

    def test_added_apps_use_the_starting_categories(self):
        ids = {id for id, *_ in defaults.CATEGORIES}
        self.assertLessEqual(set(defaults.ADDED_APPS) | set(defaults.ADDED_SITES), ids)
        self.assertEqual(defaults.app_category("hearthstone.exe"), 7)
        self.assertEqual(defaults.app_category("applicationframehost.exe"), 8)
        self.assertEqual(defaults.app_category("javaw.exe"), 7)  # already listed, for Minecraft


class ResolvingTest(CategoryCase):
    def test_a_site_replaces_the_browsers_category(self):
        self.use(DAY, 9, 1, "chrome.exe", "github.com")
        self.use(DAY, 10, 2, "chrome.exe", "m.youtube.com")
        self.use(DAY, 12, 3, "chrome.exe", "unknown.example")
        self.use(DAY, 15, 1, "chrome.exe")
        self.assertEqual(self.day(), {"Work": 1, "Video": 2, "Uncategorized": 4})
        self.db.assign("app", "chrome.exe", self.named("Study"))
        self.assertEqual(self.day(), {"Work": 1, "Video": 2, "Study": 4})

    def test_the_nearest_domain_wins(self):
        self.use(DAY, 9, 1, "chrome.exe", "docs.google.com")
        self.use(DAY, 10, 1, "chrome.exe", "news.google.com")
        self.db.site_id("google.com")
        self.db.assign("site", "google.com", self.named("Social"))
        self.assertEqual(self.day(), {"Work": 1, "Social": 1})
        self.db.assign("site", "news.google.com", self.named("Study"))
        self.assertEqual(self.day(), {"Work": 1, "Study": 1})

    def test_changes_apply_to_past_days(self):
        self.use(DAY, 9, 1)
        self.db.assign("app", "code.exe", self.named("Games"))
        self.assertEqual(self.day(), {"Games": 1})
        self.db.change_category(self.named("Games"), "Fun", "productive")
        self.assertEqual(day_summary(self.db, DAY)["ratings"],
                         {"productive": 3600, "neutral": 0, "distracting": 0})

    def test_deleting_a_category_keeps_the_time(self):
        self.use(DAY, 9, 1)
        work = self.named("Work")
        self.assertTrue(self.db.delete_category(work))
        self.assertEqual(self.day(), {"Uncategorized": 1})
        # A new category must not take over programs that belonged to the deleted one.
        self.assertNotEqual(self.db.add_category("New", "neutral"), work)
        self.use(DAY, 10, 1, "excel.exe")
        self.assertEqual(self.day(), {"Uncategorized": 2})

    def test_new_categories_get_a_free_colour_or_none(self):
        self.db.delete_category(self.named("Study"))
        for name in ("One", "Two", "Three"):
            self.db.add_category(name, "neutral")
        slots = {c["name"]: c["slot"] for c in self.db.categories()}
        self.assertEqual([slots[n] for n in ("One", "Two", "Three")], [2, None, None])

    def test_listed_sites_are_only_those_used(self):
        self.use(DAY, 9, 1, "chrome.exe", "m.youtube.com")
        site, = sorting(self.db)["sites"]
        self.assertEqual(
            (site["key"], site["category"], site["parent"], site["parent_category"], site["seconds"]),
            ("m.youtube.com", None, "youtube.com", "Video", 3600),
        )


class UpgradeTest(Base):
    def test_existing_apps_and_sites_are_sorted(self):
        folder = self.folder + "/old"
        with mock.patch.object(db_module, "MIGRATIONS", db_module.MIGRATIONS[:2]):
            Database(folder).close()
        con = sqlite3.connect(folder + "/screentime.db")
        con.execute("INSERT INTO app (id, exe, name) VALUES (1, 'chrome.exe', 'Chrome')")
        con.execute("INSERT INTO app (id, exe, name) VALUES (2, 'ableton live 12.exe', 'Live')")
        con.execute("INSERT INTO site (id, host, excluded) VALUES (1, 'reddit.com', 1)")
        start = at(DAY, 9)
        con.executemany(
            "INSERT INTO segment (start, end, state, app_id, site_id) VALUES (?, ?, 'active', ?, ?)",
            [(start, start + 60, 1, 1), (start + 60, start + 90, 2, None)],
        )
        con.commit()
        con.close()
        with Database(folder) as db:
            summary = day_summary(db, DAY)
            self.assertEqual({c["name"]: c["seconds"] for c in summary["categories"]},
                             {"Social": 60, "Creative": 30})
            self.assertEqual(db.excluded_sites(), {"reddit.com"})


class AddedListTest(Base):
    OLD = 7  # migrations before the added apps and sites

    def old_database(self, name):
        folder = self.folder + "/" + name
        with mock.patch.object(db_module, "MIGRATIONS", db_module.MIGRATIONS[:self.OLD]):
            Database(folder).close()
        return folder, sqlite3.connect(folder + "/screentime.db")

    def test_only_what_has_no_category_is_sorted(self):
        folder, con = self.old_database("old")
        con.executemany("INSERT INTO app (id, exe, name, category_id) VALUES (?, ?, ?, ?)", [
            (1, "hearthstone.exe", "Hearthstone", None),  # not sorted: now Games
            (2, "gmod.exe", "Garry's Mod", 1),  # sorted by hand to Work: stays
            (3, "code.exe", "Code", 1),
            (4, "my own tool.exe", "Mine", None),  # not listed: stays blank
            (5, "cubase13.exe", "Cubase", None),  # a pattern
        ])
        con.executemany("INSERT INTO site (host, category_id) VALUES (?, ?)", [
            ("dropbox.com", None), ("perplexity.ai", 6), ("a-site-i-made.example", None)])
        con.commit()
        con.close()
        with Database(folder) as db:
            apps = dict(db.con.execute("SELECT exe, category_id FROM app").fetchall())
            self.assertEqual(apps, {"hearthstone.exe": 7, "gmod.exe": 1, "code.exe": 1,
                                    "my own tool.exe": None, "cubase13.exe": 3})
            sites = dict(db.con.execute("SELECT host, category_id FROM site").fetchall())
            self.assertEqual((sites["dropbox.com"], sites["perplexity.ai"], sites["tracker.gg"]), (1, 6, 7))
            self.assertIsNone(sites["a-site-i-made.example"])
            self.assertTrue((db.folder / "backups" / f"before-v{len(db_module.MIGRATIONS)}.db").exists())

    def test_a_deleted_category_is_left_alone(self):
        folder, con = self.old_database("old")
        con.execute("DELETE FROM category WHERE id=7")
        con.execute("INSERT INTO app (id, exe, name) VALUES (1, 'hearthstone.exe', 'Hearthstone')")
        con.commit()
        con.close()
        with Database(folder) as db:  # must not fail on a missing category
            self.assertIsNone(db.con.execute("SELECT category_id FROM app").fetchone()[0])
            self.assertIsNone(db.con.execute("SELECT 1 FROM site WHERE host='tracker.gg'").fetchone())
            self.assertEqual(db.con.execute("SELECT category_id FROM site WHERE host='dropbox.com'").fetchone()[0], 1)

    def test_listeners_start_with_ignore_sound(self):
        folder, con = self.old_database("old")
        self.assertEqual(db_module.MIGRATIONS[self.OLD:][-1], db_module.MIGRATIONS[-1])
        con.executemany("INSERT INTO app (exe, name) VALUES (?, ?)",
                        [("overwolf.exe", "Overwolf"), ("code.exe", "Code")])
        con.commit()
        con.close()
        with Database(folder) as db:
            flags = dict(db.con.execute("SELECT exe, ignore_sound FROM app").fetchall())
            self.assertEqual(flags, {"overwolf.exe": 1, "code.exe": 0})
            self.assertIn("rainmeter.exe", db.sound_ignored())  # not recorded yet, still ignored
            db.set_app_flag("overwolf.exe", "ignore_sound", False)
            self.assertNotIn("overwolf.exe", db.sound_ignored())
            self.assertEqual(db.app_id("wallpaper64.exe"), 3)
            self.assertEqual(db.con.execute("SELECT ignore_sound FROM app WHERE id=3").fetchone()[0], 1)

    def test_a_new_database_has_them_too(self):
        with Database(self.folder + "/new") as db:
            site = db.con.execute("SELECT category_id FROM site WHERE host='tracker.gg'").fetchone()
            self.assertEqual(site[0], 7)
            self.assertEqual(db.app_id("hearthstone.exe"), 1)
            self.assertEqual(db.con.execute("SELECT category_id FROM app").fetchone()[0], 7)


class TotalsTest(CategoryCase):
    def test_every_view_adds_up_to_the_same_total(self):
        # Odd lengths, across hours and days, with gaps, websites and several categories.
        uses = [("chrome.exe", "github.com"), ("chrome.exe", "m.youtube.com"), ("chrome.exe", None),
                ("code.exe", None), ("msedge.exe", "github.com"), ("odd.exe", None), (None, None)]
        time, number, rows = at(date(2026, 11, 28), 5), 0, []
        while time < at(date(2026, 12, 16), 3):
            app, site = uses[number * 5 % len(uses)]
            end = time + 61.7 + (number * 977) % 6000
            rows.append((time, end, "active", app, "input", site) if app else (time, end, "away"))
            time, number = end, number + 1
        self.add(*rows)
        views = {p: trends(self.db, p, DAY, now=time) for p in ("week", "month")}
        for period, view in views.items():
            self.assertAlmostEqual(sum(c["seconds"] for c in view["categories"]), view["total"], 3)
            for shown in view["days"]:
                day = date.fromisoformat(shown["day"])
                summary, line = day_summary(self.db, day), timeline(self.db, day)
                active = [b for b in line["blocks"] if b["state"] == "active"]
                totals = {
                    "trends": shown["total"],
                    "trends categories": sum(c["seconds"] for c in shown["categories"]),
                    "timeline": line["total"],
                    "timeline blocks": sum(b["end"] - b["start"] for b in active),
                    "apps": sum(a["seconds"] for a in summary["apps"]),
                    "hours": sum(h["seconds"] for h in summary["hours"]),
                    "categories": sum(c["seconds"] for c in summary["categories"]),
                    "ratings": sum(summary["ratings"].values()),
                }
                for name, total in totals.items():
                    self.assertAlmostEqual(total, summary["total"], 3, f"{period} {day} {name}")
                self.assertEqual(
                    {c["name"]: round(c["seconds"], 3) for c in shown["categories"]},
                    {c["name"]: round(c["seconds"], 3) for c in summary["categories"]},
                )
                browsers = sum(a["seconds"] for a in summary["apps"]
                               if a["exe"] in ("chrome.exe", "msedge.exe"))
                self.assertLessEqual(sum(s["seconds"] for s in summary["sites"]), browsers + 0.001)
        self.assertGreater(views["week"]["total"], 0)


class TimelineTest(CategoryCase):
    def test_neighbours_merge_and_switches_count_real_changes(self):
        nine = at(DAY, 9)
        self.add(
            (nine, nine + 60, "active", "code.exe", "input"),
            (nine + 60, nine + 100, "active", "code.exe", "media"),
            (nine + 100, nine + 200, "active", "chrome.exe", "input", "a.com"),
            (nine + 200, nine + 300, "active", "chrome.exe", "input", "b.com"),
            (nine + 300, nine + 400, "away"),
            (nine + 400, nine + 450, "active", "chrome.exe", "input", "b.com"),
        )
        line = timeline(self.db, DAY)
        self.assertEqual([b["seconds"] for b in line["blocks"]], [100, 100, 100, 100, 50])
        self.assertEqual((line["switches"], line["longest"], line["total"]), (2, 100, 350))
        self.assertEqual(line["blocks"][0]["category"], "Work")
        self.assertNotIn("category", line["blocks"][3])

    def test_time_apart_does_not_merge(self):
        self.use(DAY, 9, 1)
        self.use(DAY, 11, 1)
        self.assertEqual(len(timeline(self.db, DAY)["blocks"]), 2)

    def test_empty_day(self):
        line = timeline(self.db, DAY)
        self.assertEqual((line["blocks"], line["total"], line["switches"]), ([], 0, 0))


class TrendsTest(CategoryCase):
    def test_weeks_start_on_monday_and_months_on_the_first(self):
        self.assertEqual(period_bounds("week", DAY), (date(2026, 12, 7), date(2026, 12, 14)))
        self.assertEqual(period_bounds("week", date(2026, 12, 13)), period_bounds("week", DAY))
        self.assertEqual(period_bounds("month", date(2026, 12, 31)),
                         (date(2026, 12, 1), date(2027, 1, 1)))
        self.assertEqual(period_bounds("month", date(2028, 2, 29)),
                         (date(2028, 2, 1), date(2028, 3, 1)))

    def test_an_unfinished_week_is_compared_up_to_the_same_point(self):
        self.use(date(2026, 11, 30), 4, 1)                  # the Monday before
        self.use(DAY - timedelta(days=7), 9, 2)             # Wednesday, before and after 10:00
        self.use(DAY - timedelta(days=5), 9, 4, "vlc.exe")  # Friday, later in the week
        self.use(DAY, 9, 1)
        view = trends(self.db, "week", DAY, now=at(DAY, 10))
        self.assertEqual((view["total"], view["previous"]), (3600, 2 * 3600))
        self.assertTrue(view["under_way"])
        view = trends(self.db, "week", DAY, now=at(date(2026, 12, 20), 10))
        self.assertEqual(view["previous"], 7 * 3600)
        music = next(c for c in view["categories"] if c["name"] == "Video")
        self.assertEqual((music["seconds"], music["previous"]), (0, 4 * 3600))

    def test_no_comparison_with_a_period_that_was_not_fully_tracked(self):
        self.use(date(2026, 12, 1), 9, 2)  # a Tuesday
        self.use(DAY, 9, 1)
        view = trends(self.db, "week", DAY, now=at(DAY, 12))
        self.assertIsNone(view["previous"])
        self.assertEqual({c["previous"] for c in view["categories"]}, {None})

    def test_a_long_month_after_a_short_one(self):
        self.use(date(2026, 2, 1), 4, 1)
        self.use(date(2026, 2, 28), 20, 1)
        self.use(date(2026, 3, 1), 9, 5)
        view = trends(self.db, "month", date(2026, 3, 31), now=at(date(2026, 3, 31), 5))
        self.assertEqual((view["previous"], view["total"]), (2 * 3600, 5 * 3600))

    def test_average_is_over_days_with_screen_time(self):
        self.use(DAY, 9, 1)
        self.use(DAY - timedelta(days=1), 9, 3)
        view = trends(self.db, "week", DAY, now=at(DAY, 12))
        self.assertEqual((view["average"], view["days_used"], len(view["days"])), (7200, 2, 7))


class CategoryApiTest(DashboardCase):
    use, named = CategoryCase.use, CategoryCase.named

    def post(self, path, **body):
        return self.ask("POST", path, json.dumps(body), origin=self.origin)[:2]

    def test_views(self):
        self.use(DAY, 9, 1)
        for path in (f"/api/timeline?date={DAY}", f"/api/trends?period=month&date={DAY}",
                     f"/api/trends?date={DAY}", f"/api/day?date={DAY}"):
            status, data, _ = self.ask("GET", path)
            self.assertEqual((status, data["total"], data["today"]),
                             (200, 3600, self.db.day_of().isoformat()), path)
        self.assertEqual(self.ask("GET", "/api/categories")[1]["apps"][0]["key"], "code.exe")

    def test_bad_view_requests(self):
        for path in ("/api/trends?period=year", "/api/trends?date=1970-01-01",
                     "/api/trends?period=month&date=9999-12-31", "/api/timeline?date=x"):
            self.assertEqual(self.ask("GET", path)[0], 400, path)

    def test_add_change_assign_and_delete(self):
        self.use(DAY, 9, 1)
        status, data = self.post("/api/category", name="  Side   project ", rating="productive")
        self.assertEqual(status, 200)
        new = next(c for c in data["categories"] if c["name"] == "Side project")
        self.assertEqual(self.post("/api/assign", kind="app", key="code.exe", category=new["id"])[0], 200)
        self.post("/api/category", id=new["id"], name="Project", rating="neutral")
        category, = day_summary(self.db, DAY)["categories"]
        self.assertEqual((category["name"], category["rating"]), ("Project", "neutral"))
        data = self.post("/api/category/delete", id=new["id"])[1]
        self.assertIsNone(data["apps"][0]["category"])

    def test_renaming_only_the_capitals_is_allowed(self):
        work = self.named("Work")
        self.assertEqual(self.post("/api/category", id=work, name="WORK", rating="neutral")[0], 200)

    def test_bad_changes_are_refused(self):
        self.use(DAY, 9, 1)
        before = self.ask("GET", "/api/categories")[1]
        for path, body in (
            ("/api/category", {"name": "work", "rating": "neutral"}),
            ("/api/category", {"name": "Uncategorized", "rating": "neutral"}),
            ("/api/category", {"name": "   ", "rating": "neutral"}),
            ("/api/category", {"name": "x" * 41, "rating": "neutral"}),
            ("/api/category", {"name": 5, "rating": "neutral"}),
            ("/api/category", {"name": "A", "rating": "great"}),
            ("/api/category", {"name": "A", "rating": ["neutral"]}),
            ("/api/category", {"id": 999, "name": "A", "rating": "neutral"}),
            ("/api/category", {"id": True, "name": "A", "rating": "neutral"}),
            ("/api/category", {"id": 2, "name": "Work", "rating": "neutral"}),
            ("/api/category/delete", {}),
            ("/api/category/delete", {"id": "1"}),
            ("/api/assign", {"kind": "app", "key": "code.exe", "category": 999}),
            ("/api/assign", {"kind": "app", "key": "none.exe", "category": 1}),
            ("/api/assign", {"kind": "table", "key": "code.exe", "category": 1}),
            ("/api/assign", {"kind": ["app"], "key": "code.exe", "category": 1}),
            ("/api/assign", {"kind": "app", "key": None, "category": 1}),
        ):
            self.assertEqual(self.post(path, **body)[0], 400, body)
        for path in ("/api/category", "/api/category/delete", "/api/assign"):
            body = json.dumps({"id": 1, "name": "X", "rating": "neutral"})
            self.assertEqual(self.ask("POST", path, body, origin="https://evil.example")[0], 403)
            self.assertEqual(
                self.ask("POST", path, body, origin=self.dashboard.extension_origin)[0], 403
            )
        after = self.ask("GET", "/api/categories")[1]
        for key in ("categories", "apps", "sites"):
            self.assertEqual(after[key], before[key])


if __name__ == "__main__":
    unittest.main()
