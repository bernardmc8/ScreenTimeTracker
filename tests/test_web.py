import http.client
import json
import socket
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from unittest import mock

from screentime import report
from screentime.db import Database
from screentime.report import day_summary
from screentime.rules import Segment
from screentime.web import FILES, STATIC, Dashboard, NoFreePort


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.db = Database(self.folder)
        self.addCleanup(self.db.close)

    def add(self, *segments):
        self.db.save([Segment(*s) for s in segments], [], 0)


class SummaryTest(Base):
    def setUp(self):
        super().setUp()
        self.nine = datetime(2026, 12, 13, 9).timestamp()

    def test_hours_split_at_the_hour_and_add_up_to_the_total(self):
        self.add(
            (self.nine + 1800, self.nine + 9000, "active", "a.exe", "input"),
            (self.nine + 9000, self.nine + 9600, "away"),
            (self.nine + 9600, self.nine + 9900, "active", "b.exe", "input"),
        )
        summary = day_summary(self.db, date(2026, 12, 13))
        self.assertEqual([h["seconds"] for h in summary["hours"][9:12]], [1800, 3600, 2100])
        self.assertEqual(sum(h["seconds"] for h in summary["hours"]), summary["total"])
        self.assertEqual(sum(a["seconds"] for a in summary["apps"]), summary["total"])
        self.assertEqual(summary["gaps"], {"away": 600})

    def test_days_with_a_clock_change(self):
        for length in (23, 25):
            start = self.nine
            bounds = (start, start + length * 3600)
            with mock.patch.object(report, "day_bounds", lambda day: bounds):
                self.add((bounds[1] - 60, bounds[1], "active", "a.exe", "input"))
                summary = day_summary(self.db, date(2026, 12, 13))
            self.assertEqual(len(summary["hours"]), length)
            self.assertEqual(summary["hours"][-1]["seconds"], 60)

    def test_programs_with_the_same_name_stay_separate(self):
        self.add(
            (self.nine, self.nine + 10, "active", "a.exe", "input"),
            (self.nine + 10, self.nine + 30, "active", "b.exe", "input"),
        )
        self.db.con.execute("UPDATE app SET name='Same'")
        apps = day_summary(self.db, date(2026, 12, 13))["apps"]
        self.assertEqual([(a["exe"], a["seconds"]) for a in apps], [("b.exe", 20), ("a.exe", 10)])


class DashboardCase(Base):
    def setUp(self):
        super().setUp()
        self.state = "tracking"
        self.dashboard = Dashboard(self.folder, lambda: self.state, ports=(0,))
        self.addCleanup(self.dashboard.close)
        self.origin = f"http://{self.dashboard.host}"

    def ask(self, method, path, body=None, **headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.dashboard.port, timeout=5)
        self.addCleanup(connection.close)
        connection.request(method, path, body, {k.title(): v for k, v in headers.items()})
        response = connection.getresponse()
        content = response.read()
        if "json" in response.headers["Content-Type"]:
            content = json.loads(content)
        return response.status, content, response.headers


class Outline(HTMLParser):
    """Checks that every tag is closed, and notes which element each page is in."""

    def __init__(self):
        super().__init__()
        self.open = []
        self.pages = {}

    def handle_starttag(self, tag, attrs):
        name = dict(attrs).get("id") or ""
        if name.startswith("page-"):
            self.pages[name] = self.open[-1]
        if tag not in ("meta", "link", "input", "br"):
            self.open.append(tag)

    def handle_endtag(self, tag):
        if not self.open or self.open.pop() != tag:
            raise AssertionError(f"</{tag}> on line {self.getpos()[0]} closes the wrong element")


class MarkupTest(unittest.TestCase):
    def test_no_page_is_inside_another(self):
        outline = Outline()
        outline.feed((STATIC / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(outline.open, [])
        self.assertEqual(outline.pages, dict.fromkeys(
            ("page-today", "page-trends", "page-timeline", "page-focus", "page-settings", "page-categories"), "main"))


class DashboardTest(DashboardCase):
    def test_pages_load_nothing_from_the_internet(self):
        self.assertEqual({name for name, _ in FILES.values()}, {p.name for p in STATIC.iterdir()})
        for path in FILES:
            status, content, headers = self.ask("GET", path)
            self.assertEqual(status, 200)
            self.assertIn("default-src 'self'", headers["Content-Security-Policy"])
            text = content.decode().replace("http://www.w3.org/2000/svg", "")
            self.assertNotIn("http://", text)
            self.assertNotIn("https://", text)

    def test_other_files_cannot_be_read(self):
        for path in ("/../db.py", "/..%2fdb.py", "/static/app.js", "/screentime.db"):
            self.assertEqual(self.ask("GET", path)[0], 404)

    def test_wrong_host_is_refused(self):
        for host in ("evil.example", f"evil.example:{self.dashboard.port}", "127.0.0.1",
                     f"localhost:{self.dashboard.port}"):
            self.assertEqual(self.ask("GET", "/api/day", host=host)[0], 403, host)

    def test_changes_need_the_dashboards_own_origin(self):
        self.assertEqual(self.ask("POST", "/api/pause")[0], 403)
        for origin in ("https://evil.example", "null", "http://127.0.0.1:1"):
            self.assertEqual(self.ask("POST", "/api/pause", origin=origin)[0], 403)
        self.assertEqual(self.db.get("paused_until"), "0")

    def test_other_websites_get_no_permission_to_read(self):
        headers = self.ask("GET", "/api/day", origin="https://evil.example")[2]
        self.assertIsNone(headers["Access-Control-Allow-Origin"])

    def test_only_this_pc_can_connect(self):
        self.assertEqual(self.dashboard._server.server_address[0], "127.0.0.1")

    def test_day(self):
        midnight = datetime.combine(date.today(), datetime.min.time())
        yesterday = (midnight - timedelta(hours=12)).timestamp()
        self.add((yesterday, yesterday + 90, "active", "a.exe", "input"))
        status, data, _ = self.ask("GET", f"/api/day?date={date.today() - timedelta(days=1)}")
        self.assertEqual((status, data["total"]), (200, 90))
        self.assertEqual(data["today"], date.today().isoformat())
        self.assertEqual(data["first_day"], data["day"])
        self.assertEqual(self.ask("GET", "/api/day")[1]["total"], 0)

    def test_bad_dates(self):
        for text in ("tomorrow", "2026-13-01", "0001-01-01", "9999-12-31"):
            self.assertEqual(self.ask("GET", f"/api/day?date={text}")[0], 400, text)

    def test_pause_and_resume(self):
        status, data, _ = self.ask("POST", "/api/pause", '{"minutes": 15}', origin=self.origin)
        self.assertEqual((status, data["state"]), (200, "paused"))
        self.assertAlmostEqual(float(self.db.get("paused_until")), time.time() + 900, delta=5)
        self.ask("POST", "/api/pause", "{}", origin=self.origin)
        self.assertEqual(float(self.db.get("paused_until")), -1)
        data = self.ask("POST", "/api/resume", origin=self.origin)[1]
        self.assertEqual(data["state"], "tracking")

    def test_bad_pause_requests_change_nothing(self):
        for body in ("[]", "{", '{"minutes": -5}', '{"minutes": "15"}', '{"minutes": true}',
                     '{"minutes": NaN}', '{"minutes": 99999}'):
            self.assertEqual(self.ask("POST", "/api/pause", body, origin=self.origin)[0], 400, body)
        self.assertEqual(self.db.get("paused_until"), "0")

    def test_a_stopped_tracker_is_never_shown_as_tracking(self):
        self.state = "error"
        self.assertEqual(self.ask("GET", "/api/status")[1]["state"], "error")

    def test_next_port_is_used_when_one_is_taken(self):
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            taken = other.getsockname()[1]
            with self.assertLogs("screentime.web", "WARNING"):
                second = Dashboard(self.folder, lambda: "tracking", ports=(taken, 0))
            self.assertNotEqual(second.port, taken)
            second.close()
            with self.assertLogs("screentime.web", "WARNING"), self.assertRaises(NoFreePort):
                Dashboard(self.folder, lambda: "tracking", ports=(taken, self.dashboard.port))


if __name__ == "__main__":
    unittest.main()
