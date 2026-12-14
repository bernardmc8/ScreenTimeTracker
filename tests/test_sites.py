import contextlib
import io
import json
import re
import sqlite3
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from screentime import __main__ as commands, db as db_module, sites as sites_module, web
from screentime.db import Database
from screentime.report import day_summary
from screentime.rules import Segment
from screentime.sites import EXTENSION, SiteReports, Tab, clean_host, covered, extension_id
from tests.test_rules import Simulation
from tests.test_tracker import TrackerCase
from tests.test_web import DashboardCase


class HostTest(unittest.TestCase):
    def test_clean_host(self):
        for text, host in {
            "www.YouTube.com": "youtube.com", "music.youtube.com": "music.youtube.com",
            "docs.google.com.": "docs.google.com", "localhost": "localhost",
            "192.168.1.1": "192.168.1.1", "[::1]": "[::1]", "xn--mnchen-3ya.de": "xn--mnchen-3ya.de",
        }.items():
            self.assertEqual(clean_host(text), host)

    def test_anything_more_than_a_host_is_refused(self):
        for text in ("", "https://youtube.com", "youtube.com/watch?v=1", "youtube.com:443",
                     "user@site.com", "a b.com", "<b>.com", "a..com", "a." * 200 + "com"):
            self.assertIsNone(clean_host(text), text)

    def test_rules_cover_subdomains_but_not_lookalikes(self):
        rules = {"youtube.com"}
        self.assertTrue(covered("youtube.com", rules))
        self.assertTrue(covered("music.youtube.com", rules))
        self.assertFalse(covered("notyoutube.com", rules))
        self.assertFalse(covered("youtube.com.evil.net", rules))
        self.assertFalse(covered(None, rules))


class ReportsTest(unittest.TestCase):
    CHROME, PRIVATE, EDGE = 1, 2, 3

    def setUp(self):
        self.now = 0
        self.front = self.CHROME
        windows = {1: "chrome.exe", 2: "chrome.exe", 3: "msedge.exe", 4: "word.exe"}
        fake = mock.Mock(
            front_window=lambda: self.front, front_app=lambda window: (windows[window], None)
        )
        patch = mock.patch.object(sites_module, "winapi", fake)
        patch.start()
        self.addCleanup(patch.stop)
        self.reports = SiteReports(clock=lambda: self.now)

    def test_confirmed_site(self):
        self.reports.record("p", "chrome", "a.com")
        self.assertEqual(self.reports.current(self.CHROME, "chrome.exe"), "a.com")
        self.reports.record("p", "chrome", "b.com")
        self.assertEqual(self.reports.current(self.CHROME, "chrome.exe"), "b.com")

    def test_private_window_does_not_inherit_the_site_even_without_a_new_report(self):
        self.reports.record("p", "chrome", "a.com")
        self.assertIsNone(self.reports.current(self.PRIVATE, "chrome.exe"))

    def test_new_tab_page_clears_the_site(self):
        self.reports.record("p", "chrome", "a.com")
        self.reports.record("p", "chrome", None)
        self.assertIsNone(self.reports.current(self.CHROME, "chrome.exe"))

    def test_report_that_arrives_after_switching_away_is_ignored(self):
        self.front = 4
        self.reports.record("p", "chrome", "a.com")
        self.assertIsNone(self.reports.current(4, "word.exe"))
        self.assertIsNone(self.reports.current(self.CHROME, "chrome.exe"))

    def test_site_expires_without_check_ins(self):
        self.reports.record("p", "chrome", "a.com")
        self.now = 60
        self.assertEqual(self.reports.current(self.CHROME, "chrome.exe"), "a.com")
        self.now = 61
        self.assertIsNone(self.reports.current(self.CHROME, "chrome.exe"))

    def test_background_browser_does_not_clear_the_one_in_front(self):
        self.front = self.EDGE
        self.reports.record("edge-profile", "edge", "a.com")
        self.reports.record("chrome-profile", "chrome", None)
        self.assertEqual(self.reports.current(self.EDGE, "msedge.exe"), "a.com")

    def test_old_profiles_are_forgotten(self):
        for number in range(100):
            self.now += 61
            self.reports.record(f"p{number}", "chrome", "a.com")
        self.assertEqual(len(self.reports._reports), 1)


class RulesSiteTest(unittest.TestCase):
    def test_changing_site_starts_a_new_segment(self):
        sim = Simulation()
        sim.run(60, "chrome.exe", typing=True, site="a.com")
        sim.run(30, "chrome.exe", typing=True, site="b.com")
        sim.run(30, "chrome.exe", typing=True)
        self.assertEqual([s.site for s in sim.stored], ["a.com", "b.com", None])
        self.assertAlmostEqual(sim.total(app="chrome.exe"), 120, delta=2)

    def test_gaps_never_carry_a_site(self):
        sim = Simulation()
        sim.run(10, "chrome.exe", typing=True, site="a.com")
        for signal in ("locked", "paused", "excluded"):
            sim.run(10, "chrome.exe", typing=True, site="a.com", **{signal: True})
        self.assertEqual({s.site for s in sim.stored if s.state != "active"}, {None})


class StorageTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_upgrade_keeps_existing_history(self):
        with mock.patch.object(db_module, "MIGRATIONS", db_module.MIGRATIONS[:1]):
            Database(self.folder).close()
        con = sqlite3.connect(self.folder / "screentime.db")
        con.execute("INSERT INTO app (id, exe, name) VALUES (1, 'a.exe', 'A')")
        con.execute("INSERT INTO segment (start, end, state, app_id) VALUES (10, 70, 'active', 1)")
        con.commit()
        con.close()
        with Database(self.folder) as db:
            row, = db.segments(0, 100)
            self.assertEqual((row["name"], row["end"] - row["start"], row["site"]), ("A", 60, None))
        self.assertTrue((self.folder / "backups" / f"before-v{len(db_module.MIGRATIONS)}.db").exists())

    def test_sites_are_part_of_the_browsers_time(self):
        nine = datetime(2026, 12, 13, 9).timestamp()
        with Database(self.folder) as db:
            db.save(
                [
                    Segment(nine, nine + 60, "active", "chrome.exe", "input", "a.com"),
                    Segment(nine + 60, nine + 90, "active", "chrome.exe", "input"),
                    Segment(nine + 90, nine + 190, "active", "msedge.exe", "input", "a.com"),
                ],
                [], 0,
            )
            summary = day_summary(db, date(2026, 12, 13))
        self.assertEqual(summary["total"], 190)
        self.assertEqual(summary["sites"], [{"host": "a.com", "seconds": 160}])

    def test_site_command(self):
        def run(*args):
            output = io.StringIO()
            with mock.patch("sys.argv", ["x", "--data", str(self.folder), "site", *args]), \
                    contextlib.redirect_stdout(output):
                commands.main()
            return output.getvalue()

        self.assertIn("excluded", run("www.Reddit.com", "--exclude", "on"))
        with Database(self.folder) as db:
            self.assertEqual(db.excluded_sites(), {"reddit.com"})
        self.assertEqual(run("reddit.com", "--exclude", "off").strip(), "reddit.com")
        with self.assertRaises(SystemExit):
            run("https://reddit.com/r/all", "--exclude", "on")


class TrackerSiteTest(TrackerCase):
    def setUp(self):
        super().setUp()
        self.site = {1: "a.com"}

    def make(self):
        tracker = super().make()
        tracker._sites = mock.Mock(
            current=lambda window, exe: self.site.get(window), audible=lambda: set()
        )
        return tracker

    def run_chrome(self, *steps):
        self.windows.front = "chrome.exe"
        self.run_steps(*steps)
        return [
            (r["site"] or r["state"], round(r["end"] - r["start"]))
            for r in self.db.segments(0, 1e12)
        ]

    def test_sites_are_stored_per_window(self):
        rows = self.run_chrome({"idle": 0}, {"idle": 0, "window": 2}, {"idle": 0})
        self.assertEqual(rows, [("a.com", 2), ("active", 1)])

    def test_excluded_site_and_its_subdomains_leave_no_name(self):
        self.site = {1: "a.com", 2: "mail.secret.com"}
        self.db.set_site_excluded("secret.com", True)
        rows = self.run_chrome({"idle": 0}, {"idle": 0, "window": 2}, {"idle": 0})
        self.assertEqual(rows, [("a.com", 2), ("excluded", 1)])
        self.assertEqual([s["host"] for s in self.db.sites()], ["a.com", "secret.com"])


class ExtensionApiTest(DashboardCase):
    def setUp(self):
        super().setUp()
        self.dashboard.sites = mock.Mock()
        self.extension = f"chrome-extension://{extension_id()}"

    def report(self, origin=None, **body):
        body = {"profile": "p", "browser": "chrome", "site": "www.a.com", **body}
        return self.ask("POST", "/api/site", json.dumps(body), origin=origin or self.extension)[0]

    def test_report_is_cleaned_and_recorded(self):
        self.assertEqual(self.report(), 200)
        self.dashboard.sites.record.assert_called_once_with("p", "chrome", "a.com", None, [])
        seen = self.ask("GET", "/api/day")[1]["extension"]["seen"]
        self.assertGreater(seen["chrome"], 0)
        self.assertEqual(seen["edge"], 0)

    def test_other_windows_and_tabs_are_cleaned_and_recorded(self):
        tab = {"window": 7, "site": "www.B.com", "active": True, "audible": False}
        self.assertEqual(self.report(window=7, tabs=[tab]), 200)
        self.dashboard.sites.record.assert_called_once_with(
            "p", "chrome", "a.com", 7, [Tab(7, "b.com", True, False)]
        )

    def test_bad_tabs_are_refused(self):
        tab = {"window": 7, "site": "b.com", "active": True, "audible": False}
        for tabs in ("b.com", {}, ["b.com"], [None], [tab | {"window": "7"}], [tab | {"window": True}],
                     [tab | {"site": "https://b.com/page"}], [tab | {"site": None}],
                     [tab | {"active": 1}], [tab | {"audible": None}], [tab, {}]):
            self.assertEqual(self.report(tabs=tabs), 400, tabs)
        self.assertEqual(self.report(window="7"), 400)
        self.dashboard.sites.record.assert_not_called()

    def test_only_our_extension_can_report(self):
        for origin in (self.origin, "chrome-extension://" + "a" * 32, "https://evil.example"):
            self.assertEqual(self.report(origin), 403)
        self.dashboard.sites.record.assert_not_called()

    def test_extension_cannot_change_settings(self):
        self.assertEqual(self.ask("POST", "/api/pause", origin=self.extension)[0], 403)

    def test_bad_reports_are_refused(self):
        for body in ({"site": "https://a.com/private"}, {"site": 5}, {"site": ""},
                     {"browser": "firefox"}, {"browser": []}, {"profile": ""},
                     {"profile": "p" * 65}, {"profile": None}):
            self.assertEqual(self.report(**body), 400, body)
        self.dashboard.sites.record.assert_not_called()


class ExtensionFilesTest(unittest.TestCase):
    def test_manifest_asks_for_no_more_than_it_needs(self):
        manifest = json.loads((EXTENSION / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(set(manifest["permissions"]), {"tabs", "alarms", "storage"})
        self.assertEqual(manifest["host_permissions"], ["http://127.0.0.1/*"])
        self.assertEqual(manifest["incognito"], "not_allowed")
        self.assertRegex(extension_id(), r"^[a-p]{32}$")
        for icon in manifest["icons"].values():
            self.assertTrue((EXTENSION / icon).exists())

    def test_extension_and_server_agree(self):
        script = (EXTENSION / "background.js").read_text(encoding="utf-8")
        ports = re.search(r"PORTS = \[(.*?)\]", script)[1]
        self.assertEqual(tuple(int(p) for p in ports.split(",")), web.PORTS)
        self.assertIn(f'APP_ID = "{web.APP_ID}"', script)


if __name__ == "__main__":
    unittest.main()
