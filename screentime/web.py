"""The dashboard's web server. It answers this PC only."""

import csv
import io
import json
import logging
import sqlite3
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import quests
from .db import APP_FLAGS, Database
from .defaults import RATINGS
from .report import (
    day_summary, export, first_day, focus, limits, open_windows, settings, sorting, timeline,
    trends,
)
from .sites import BROWSERS, EXTENSION, SiteReports, Tab, clean_host, extension_id

log = logging.getLogger(__name__)

PORTS = (48620, 48621, 48622)  # the browser extension will look on the same three
APP_ID = "screentime-tracker"
STATIC = Path(__file__).resolve().parent / "static"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
} | {
    f"/{name}.js": (f"{name}.js", "text/javascript; charset=utf-8")
    for name in ("app", "common", "today", "trends", "timeline", "focus", "garden", "categories",
                 "settings")
}


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, address reuse would let two programs share one port.
    allow_reuse_address = False


class NoFreePort(Exception):
    pass


class Dashboard:
    def __init__(self, folder, status, ports=PORTS, sites=None):
        """status() returns "tracking", "paused" or "error"."""
        self.folder, self.status = folder, status
        self.sites = sites or SiteReports()
        self.extension_origin = f"chrome-extension://{extension_id()}"
        self._seen = {}
        handler = type("Handler", (_Handler,), {"dashboard": self})
        for port in ports:
            try:
                self._server = _Server(("127.0.0.1", port), handler)
                break
            except OSError as error:
                log.warning("Port %s is not available: %s", port, error)
        else:
            raise NoFreePort
        self.port = self._server.server_address[1]
        self.host = f"127.0.0.1:{self.port}"
        self.url = f"http://{self.host}/"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def extension_seen(self, browser):
        """Remember when each browser's extension last checked in, to the minute."""
        now = time.time()
        if now - self._seen.get(browser, 0) >= 60:
            self._seen[browser] = now
            with Database(self.folder) as db:
                db.set(f"extension_{browser}", now)

    def close(self):
        self._server.shutdown()
        self._server.server_close()


class _BadRequest(Exception):
    pass


class _Handler(BaseHTTPRequestHandler):
    dashboard: Dashboard
    timeout = 10
    server_version = "ScreenTime"
    sys_version = ""

    def do_GET(self):
        self._answer(self._get)

    def do_POST(self):
        # Read it even if the request is refused: closing with unread data can lose the answer.
        length = self.headers.get("Content-Length", "0")
        fits = length.isdecimal() and int(length) <= 20_000
        self._content = self.rfile.read(int(length)) if fits else None
        self._answer(self._post)

    def _answer(self, respond):
        # A website can point its own name at 127.0.0.1; the Host header gives it away.
        if self.headers.get("Host") != self.dashboard.host:
            return self._send_json(403, {"error": "Wrong host"})
        try:
            respond(urlsplit(self.path))
        except _BadRequest as error:
            self._send_json(400, {"error": str(error)})
        except ConnectionError:
            pass  # the browser went away
        except Exception:
            log.exception("Could not answer %s", self.path)
            self._send_json(500, {"error": "Something went wrong. See tracker.log."})

    def _get(self, url):
        if url.path in FILES:
            name, kind = FILES[url.path]
            return self._send(200, kind, (STATIC / name).read_bytes())
        if url.path == "/api/status":
            with Database(self.dashboard.folder) as db:
                return self._send_json(200, self._status(db))
        views = {
            "/api/day": self._day,
            "/api/timeline": lambda db, query: timeline(db, self._date(db, query)),
            "/api/trends": self._trends,
            "/api/focus": lambda db, query: focus(db),
            "/api/garden": lambda db, query: quests.month_view(db, self._date(db, query)),
            "/api/categories": lambda db, query: sorting(db),
            "/api/settings": lambda db, query: settings(db),
        }
        if url.path == "/api/export.csv":
            return self._export()
        if url.path not in views:
            return self._send_json(404, {"error": "Not found"})
        query = {name: values[0] for name, values in parse_qs(url.query).items()}
        with Database(self.dashboard.folder) as db:
            data = views[url.path](db, query)
            data |= {"today": db.day_of().isoformat(), "status": self._status(db)}
        self._send_json(200, data)

    def _date(self, db, query):
        try:
            day = date.fromisoformat(query["date"]) if "date" in query else db.day_of()
        except ValueError:
            day = None
        # Windows cannot convert times before 1970, and these leave room for a month around them.
        if day is None or not 1971 <= day.year <= 2999:
            raise _BadRequest("Not a valid date")
        return day

    def _day(self, db, query):
        day = self._date(db, query)
        return day_summary(db, day) | {
            "open": open_windows(db, day),
            "garden": quests.day_view(db, day),
            "limits": limits(db) if day == db.day_of() else [],
            "extension": {
                "folder": str(EXTENSION),
                "seen": {b: float(db.get(f"extension_{b}") or 0) for b in BROWSERS},
            }
        }

    def _export(self):
        text = io.StringIO()
        with Database(self.dashboard.folder) as db:
            csv.writer(text).writerows(export(db))
        # The mark at the start makes Excel read accents correctly.
        self._send(200, "text/csv; charset=utf-8", text.getvalue().encode("utf-8-sig"), {
            "Content-Disposition": f'attachment; filename="screen-time-{date.today()}.csv"',
        })

    def _trends(self, db, query):
        period = query.get("period", "week")
        if period not in ("week", "month"):
            raise _BadRequest("The period must be week or month")
        return trends(db, period, self._date(db, query))

    def _post(self, url):
        # Other websites can send requests here, but not with these origins.
        origin = f"http://{self.dashboard.host}"
        if url.path == "/api/site":
            origin = self.dashboard.extension_origin
        if self.headers.get("Origin") != origin:
            return self._send_json(403, {"error": "Wrong origin"})
        if url.path == "/api/site":
            return self._site(self._body())
        if url.path in ("/api/category", "/api/category/delete", "/api/assign"):
            with Database(self.dashboard.folder) as db:
                self._change_categories(db, url.path, self._body())
                return self._send_json(200, sorting(db))
        changes = {
            "/api/limit": (self._set_limit, settings),
            "/api/limit/delete": (self._delete_limit, settings),
            "/api/idle": (self._set_idle, settings),
            "/api/cap": (self._set_cap, settings),
            "/api/day-start": (self._set_day_start, settings),
            "/api/quests": (self._set_quests, settings),
            "/api/quests/swap": (self._swap_quest, lambda db: {}),
            "/api/app": (self._set_app, settings),
            "/api/exclude-site": (self._exclude_site, settings),
            "/api/erase": (self._erase, settings),
            "/api/focus/start": (self._start_focus, focus),
            "/api/focus/stop": (self._stop_focus, focus),
            "/api/focus/delete": (self._delete_focus, focus),
        }
        if url.path in changes:
            change, answer = changes[url.path]
            with Database(self.dashboard.folder) as db:
                change(db, self._body())
                return self._send_json(200, answer(db))
        if url.path == "/api/pause":
            minutes = self._body().get("minutes")
            if minutes is None:
                until = -1
            elif type(minutes) in (int, float) and 0 < minutes <= 24 * 60:
                until = time.time() + minutes * 60
            else:
                raise _BadRequest("Minutes must be between 0 and 1440")
        elif url.path == "/api/resume":
            until = 0
        else:
            return self._send_json(404, {"error": "Not found"})
        with Database(self.dashboard.folder) as db:
            db.set("paused_until", until)
            self._send_json(200, self._status(db))

    def _change_categories(self, db, path, body):
        if path == "/api/assign":
            kind, key, category = (body.get(k) for k in ("kind", "key", "category"))
            if kind not in ("app", "site") or not isinstance(key, str):
                raise _BadRequest("Not a valid app or website")
            if category is not None:
                self._known_category(db, category)
            if not db.assign(kind, key, category):
                raise _BadRequest("That app or website is not in the list")
            return
        id = body.get("id")
        if path == "/api/category/delete":
            self._known_category(db, id)
            return db.delete_category(id)
        name, rating = body.get("name"), body.get("rating")
        name = " ".join(name.split()) if isinstance(name, str) else ""
        if not 1 <= len(name) <= 40:
            raise _BadRequest("Give the category a name of up to 40 characters")
        if name.lower() == "uncategorized":
            raise _BadRequest("That name is used for anything without a category")
        if rating not in list(RATINGS):
            raise _BadRequest("Not a valid rating")
        try:
            if id is None:
                db.add_category(name, rating)
            else:
                self._known_category(db, id)
                db.change_category(id, name, rating)
        except sqlite3.IntegrityError:
            raise _BadRequest(f"There is already a category called {name}") from None

    @staticmethod
    def _minutes(value, most):
        if type(value) is not int or not 1 <= value <= most:
            raise _BadRequest(f"Give a whole number of minutes from 1 to {most}")
        return value

    @staticmethod
    def _host(text):
        host = clean_host(text) if isinstance(text, str) else None
        if not host or "." not in host and host != "localhost":
            raise _BadRequest("Give a website name such as youtube.com, without https:// or a page")
        return host

    @staticmethod
    def _known_app(db, exe):
        for app in db.apps():
            if app["exe"] == exe:
                return app
        raise _BadRequest("That app is not in the list")

    def _set_limit(self, db, body):
        kind, key = body.get("kind"), body.get("key")
        minutes = self._minutes(body.get("minutes"), 24 * 60)
        if kind == "app":
            target = self._known_app(db, key)["id"]
        elif kind == "category":
            self._known_category(db, key)
            target = key
        elif kind == "site":
            target = db.site_id(self._host(key))
        else:
            raise _BadRequest("Choose what to limit")
        db.set_limit(kind, target, minutes)

    def _delete_limit(self, db, body):
        if type(body.get("id")) is not int or not db.delete_limit(body["id"]):
            raise _BadRequest("That limit no longer exists")

    def _set_idle(self, db, body):
        db.set("idle_seconds", self._minutes(body.get("minutes"), 60) * 60)

    def _set_cap(self, db, body):
        hours = body.get("hours")
        if type(hours) is not int or not 1 <= hours <= 24:
            raise _BadRequest("Give a whole number of hours from 1 to 24")
        db.set("cap_seconds", hours * 3600)

    def _set_day_start(self, db, body):
        hour = body.get("hour")
        if type(hour) is not int or not 0 <= hour <= 11:
            raise _BadRequest("A day can start from midnight to 11 AM")
        db.set("day_start_hour", hour)

    def _set_quests(self, db, body):
        if type(body.get("on")) is not bool:
            raise _BadRequest("Not a valid setting")
        db.set("quests", int(body["on"]))

    def _swap_quest(self, db, body):
        if not quests.is_on(db) or body.get("kind") not in list(quests.KINDS) \
                or not quests.swap(db, body["kind"]):
            raise _BadRequest("That quest cannot be swapped. You can swap one a day, until it is done.")

    def _set_app(self, db, body):
        flag, on = body.get("flag"), body.get("on")
        if flag not in list(APP_FLAGS) or type(on) is not bool:
            raise _BadRequest("Not a valid setting")
        db.set_app_flag(self._known_app(db, body.get("key"))["exe"], flag, on)

    def _exclude_site(self, db, body):
        if type(body.get("on")) is not bool:
            raise _BadRequest("Not a valid setting")
        db.set_site_excluded(self._host(body.get("key")), body["on"])

    def _erase(self, db, body):
        # Neither an empty request nor a mistyped one may delete everything.
        if body == {"everything": True}:
            return db.erase()
        if set(body) != {"date"} or not isinstance(body["date"], str):
            raise _BadRequest("Choose what to delete")
        day = self._date(db, body)
        if not first_day(db) <= day <= db.day_of():
            raise _BadRequest("Nothing was recorded on that day")
        db.erase(day)

    def _start_focus(self, db, body):
        task = body.get("task", "")
        task = " ".join(task.split()) if isinstance(task, str) else None
        if task is None or len(task) > 80:
            raise _BadRequest("Give the task a name of up to 80 characters")
        minutes = self._minutes(body.get("minutes"), 8 * 60)
        now = time.time()
        db.end_finished_focus(now)
        try:
            db.start_focus(task, minutes * 60, now)
        except sqlite3.IntegrityError:
            raise _BadRequest("A focus session is already running") from None

    def _stop_focus(self, db, body):
        if not db.stop_focus(time.time()):
            raise _BadRequest("No focus session is running")

    def _delete_focus(self, db, body):
        if type(body.get("id")) is not int or not db.delete_focus(body["id"]):
            raise _BadRequest("That session no longer exists")

    def _known_category(self, db, id):
        if type(id) is not int or id not in {c["id"] for c in db.categories()}:
            raise _BadRequest("That category no longer exists")

    def _site(self, body):
        profile, browser, host = (body.get(k) for k in ("profile", "browser", "site"))
        if not (isinstance(profile, str) and 0 < len(profile) <= 64 and browser in list(BROWSERS)):
            raise _BadRequest("Not a valid report")
        if host is not None:
            host = clean_host(host) if isinstance(host, str) else None
            if not host:
                raise _BadRequest("Not a valid site")
        number, tabs = body.get("window"), body.get("tabs", [])
        if not (number is None or type(number) is int) or not isinstance(tabs, list):
            raise _BadRequest("Not a valid report")
        self.dashboard.sites.record(profile, browser, host, number, [self._tab(t) for t in tabs])
        self.dashboard.extension_seen(browser)
        self._send_json(200, {"app": APP_ID})

    @staticmethod
    def _tab(tab):
        window, host, active, audible = (
            tab.get(k) if isinstance(tab, dict) else None
            for k in ("window", "site", "active", "audible")
        )
        host = clean_host(host) if isinstance(host, str) else None
        if type(window) is not int or not host or not type(active) is type(audible) is bool:
            raise _BadRequest("Not a valid tab")
        return Tab(window, host, active, audible)

    def _status(self, db):
        until = float(db.get("paused_until"))
        state = self.dashboard.status()
        if state != "error":  # the tracker takes up to a second to notice a change
            state = "paused" if until < 0 or until > time.time() else "tracking"
        return {"app": APP_ID, "state": state, "paused_until": until}

    def _body(self):
        try:
            if self._content is None:
                raise ValueError
            body = json.loads(self._content or b"{}")
            if not isinstance(body, dict):
                raise ValueError
            return body
        except ValueError:
            raise _BadRequest("Not valid JSON") from None

    def _send_json(self, code, value):
        self._send(code, "application/json", json.dumps(value).encode())

    def _send(self, code, kind, body, headers=None):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'",
        )
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass  # do not log which days were viewed
