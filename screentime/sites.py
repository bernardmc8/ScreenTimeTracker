"""Which website is in front, as confirmed by the browser extension."""

import base64
import hashlib
import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from . import winapi

EXTENSION = Path(__file__).resolve().parent.parent / "extension"
BROWSERS = {"chrome": "chrome.exe", "edge": "msedge.exe"}
FRESH_SECONDS = 60  # the extension checks in every 30 seconds

_HOST = re.compile(r"[a-z0-9_-]+(\.[a-z0-9_-]+)*|\[[0-9a-f:.]+\]")


def extension_id():
    """The fixed ID that Chrome and Edge derive from the key in the manifest."""
    manifest = json.loads((EXTENSION / "manifest.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
    return "".join(chr(ord("a") + int(digit, 16)) for digit in digest)


def clean_host(text):
    """A host name in its stored form, or None if it is not one."""
    host = text.strip().lower().rstrip(".").removeprefix("www.")
    return host if len(host) <= 253 and _HOST.fullmatch(host) else None


def covered(host, rules):
    """True if the host or a domain above it is in rules: youtube.com covers m.youtube.com."""
    while host:
        if host in rules:
            return True
        host = host.partition(".")[2]
    return False


@dataclass
class _Report:
    host: str | None
    window: int | None
    exe: str | None
    time: float


class SiteReports:
    """The latest word from each browser profile that has the extension.

    A report only counts for the window that was in front when it arrived. Switching
    to any other window, such as a private one, therefore drops the site at once.
    """

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._reports: dict[str, _Report] = {}

    def record(self, profile, browser, host):
        """Store a report. host is None when no ordinary web page is in front."""
        window = exe = None
        if host:
            window = winapi.front_window()
            exe = winapi.front_app(window)[0]
            if exe != BROWSERS[browser]:
                host = None  # the browser lost the front while the report was on its way
        now = self._clock()
        with self._lock:
            self._reports = {
                k: r for k, r in self._reports.items() if now - r.time <= FRESH_SECONDS
            }
            self._reports[profile] = _Report(host, window, exe, now)

    def current(self, window, exe):
        """The confirmed site in this window, or None."""
        now = self._clock()
        with self._lock:
            matching = [
                r for r in self._reports.values()
                if r.host and r.window == window and r.exe == exe
                and now - r.time <= FRESH_SECONDS
            ]
        return max(matching, key=lambda r: r.time).host if matching else None
