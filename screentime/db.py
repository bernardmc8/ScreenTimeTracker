"""SQLite storage. Times are UTC seconds since 1970."""

import logging
import sqlite3
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

from .defaults import COLORS, HOSTS, LISTENERS, added_sql, app_category, listeners_sql, music_sql, starting_sql
from .rules import ACTIVE, NOT_RUNNING, OPEN

log = logging.getLogger(__name__)

# Each entry upgrades the database by one version. Never edit one that has shipped.
MIGRATIONS = [
    """
    CREATE TABLE app (
        id INTEGER PRIMARY KEY,
        exe TEXT NOT NULL UNIQUE,
        name TEXT NOT NULL,
        never_idle INTEGER NOT NULL DEFAULT 0,
        ignore_mic INTEGER NOT NULL DEFAULT 0,
        excluded INTEGER NOT NULL DEFAULT 0
    );
    CREATE TABLE segment (
        id INTEGER PRIMARY KEY,
        start REAL NOT NULL,
        end REAL NOT NULL,
        state TEXT NOT NULL,
        app_id INTEGER REFERENCES app(id),
        via TEXT,
        CHECK (end >= start),
        CHECK ((state = 'active') = (app_id IS NOT NULL))
    );
    CREATE INDEX segment_start ON segment(start);
    CREATE INDEX segment_end ON segment(end);
    CREATE TABLE setting (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """,
    """
    CREATE TABLE site (
        id INTEGER PRIMARY KEY,
        host TEXT NOT NULL UNIQUE,
        excluded INTEGER NOT NULL DEFAULT 0
    );
    ALTER TABLE segment ADD COLUMN site_id INTEGER REFERENCES site(id);
    """,
    # AUTOINCREMENT: a deleted starting category's id must not pass to a new one.
    """
    CREATE TABLE category (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL UNIQUE COLLATE NOCASE,
        rating TEXT NOT NULL CHECK (rating IN ('productive', 'neutral', 'distracting')),
        slot INTEGER UNIQUE
    );
    ALTER TABLE app ADD COLUMN category_id INTEGER REFERENCES category(id) ON DELETE SET NULL;
    ALTER TABLE site ADD COLUMN category_id INTEGER REFERENCES category(id) ON DELETE SET NULL;
    CREATE INDEX segment_site ON segment(site_id);
    """ + starting_sql(),
    # alert_level is the highest alert sent on alert_day: 80 or 100.
    """
    CREATE TABLE daily_limit (
        id INTEGER PRIMARY KEY,
        app_id INTEGER UNIQUE REFERENCES app(id) ON DELETE CASCADE,
        site_id INTEGER UNIQUE REFERENCES site(id) ON DELETE CASCADE,
        category_id INTEGER UNIQUE REFERENCES category(id) ON DELETE CASCADE,
        minutes INTEGER NOT NULL CHECK (minutes > 0),
        alert_day TEXT,
        alert_level INTEGER NOT NULL DEFAULT 0,
        CHECK ((app_id IS NOT NULL) + (site_id IS NOT NULL) + (category_id IS NOT NULL) = 1)
    );
    CREATE TABLE focus (
        id INTEGER PRIMARY KEY,
        task TEXT NOT NULL,
        start REAL NOT NULL,
        planned REAL NOT NULL,
        end REAL
    );
    CREATE UNIQUE INDEX focus_one_running ON focus((end IS NULL)) WHERE end IS NULL;
    """,
    # What was open besides the active time. A browser has rows of its own, without a site,
    # and its websites have theirs, so never add the two up.
    """
    CREATE TABLE alongside (
        id INTEGER PRIMARY KEY,
        start REAL NOT NULL,
        end REAL NOT NULL,
        app_id INTEGER NOT NULL REFERENCES app(id),
        site_id INTEGER REFERENCES site(id),
        place TEXT NOT NULL CHECK (place IN ('front', 'screen', 'hidden')),
        playing INTEGER NOT NULL,
        CHECK (end >= start),
        CHECK (place = 'screen' OR playing)
    );
    CREATE INDEX alongside_start ON alongside(start);
    CREATE INDEX alongside_end ON alongside(end);
    CREATE INDEX alongside_site ON alongside(site_id);
    """,
    music_sql(),
    # A quest asks for count times seconds, or for less than seconds of a category (all that is
    # distracting if it is NULL). A plant is stored once its day has ended.
    """
    CREATE TABLE quest (
        day TEXT NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('focus', 'break', 'balance')),
        count INTEGER NOT NULL,
        seconds REAL NOT NULL,
        category_id INTEGER REFERENCES category(id) ON DELETE SET NULL,
        swapped INTEGER NOT NULL DEFAULT 0,
        done REAL,
        PRIMARY KEY (day, kind)
    );
    CREATE TABLE plant (
        day TEXT PRIMARY KEY,
        stage INTEGER NOT NULL CHECK (stage BETWEEN 0 AND 3),
        category_id INTEGER REFERENCES category(id) ON DELETE SET NULL
    );
    """,
    # More apps and sites for the starting categories. Only what has no category yet.
    added_sql(),
    # Ignore sound: a program whose sound is not counted. The programs in LISTENERS start with it.
    listeners_sql(),
]

# The tables with recorded time, and their columns besides id, start and end.
RECORDS = {"segment": "state, app_id, via, site_id", "alongside": "app_id, site_id, place, playing"}

BACKUPS_KEPT = 7
DEFAULTS = {
    "idle_seconds": "300", "cap_seconds": "10800", "paused_until": "0", "erased": "0",
    "day_start_hour": "4",  # so a late evening belongs to the day it began on
    "quests": "1",
}
APP_FLAGS = ("never_idle", "ignore_mic", "excluded", "ignore_sound")


class Database:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / "screentime.db"
        self.con = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        self.con.row_factory = sqlite3.Row
        try:
            self.con.execute("PRAGMA journal_mode=WAL")
            self.con.execute("PRAGMA foreign_keys=ON")
            self._migrate()
        except BaseException:
            self.con.close()
            raise

    def close(self):
        self.con.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _migrate(self):
        version = self.con.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise RuntimeError("This database was made by a newer version of the app.")
        if 0 < version < len(MIGRATIONS):
            self._backup_to(f"before-v{len(MIGRATIONS)}.db")
        for number, script in enumerate(MIGRATIONS[version:], version + 1):
            self.con.executescript(f"BEGIN; {script} PRAGMA user_version={number}; COMMIT;")

    @contextmanager
    def transaction(self):
        """Nobody else can write in between, such as to delete what was just read."""
        self.con.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.con.execute("COMMIT")
        except BaseException:
            if self.con.in_transaction:
                self.con.execute("ROLLBACK")
            raise

    # Backups

    def _backup_to(self, name):
        folder = self.folder / "backups"
        folder.mkdir(exist_ok=True)
        partial = folder / (name + ".partial")
        partial.unlink(missing_ok=True)
        target = sqlite3.connect(partial)
        try:
            self.con.backup(target)
        finally:
            target.close()
        partial.replace(folder / name)

    def daily_backup(self):
        name = f"day-{datetime.now():%Y-%m-%d}.db"
        if not (self.folder / "backups" / name).exists():
            self._backup_to(name)
        for old in sorted((self.folder / "backups").glob("day-*.db"))[:-BACKUPS_KEPT]:
            old.unlink()

    # Settings and apps

    def get(self, key):
        row = self.con.execute("SELECT value FROM setting WHERE key=?", (key,)).fetchone()
        return row[0] if row else DEFAULTS.get(key)

    def set(self, key, value):
        self.con.execute(
            "INSERT INTO setting VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value)),
        )

    def day_bounds(self, day):
        """UTC start and end of a day, 23 or 25 hours at clock changes."""
        start = datetime(day.year, day.month, day.day, int(self.get("day_start_hour")))
        return start.timestamp(), (start + timedelta(days=1)).timestamp()

    def day_of(self, when=None):
        """The day a time belongs to, or the current one."""
        when = time.time() if when is None else when
        day = date.fromtimestamp(when)
        return day if when >= self.day_bounds(day)[0] else day - timedelta(days=1)

    def data_version(self):
        """Changes when another connection, such as a command, writes to the file."""
        return self.con.execute("PRAGMA data_version").fetchone()[0]

    def app_id(self, exe, name=None):
        row = self.con.execute("SELECT id FROM app WHERE exe=?", (exe,)).fetchone()
        if row:
            return row[0]
        return self.con.execute(
            "INSERT INTO app (exe, name, category_id, ignore_sound)"
            " VALUES (?, ?, (SELECT id FROM category WHERE id=?), ?)",
            (exe, name or exe, app_category(exe), int(exe in LISTENERS)),
        ).lastrowid

    def set_app_flag(self, exe, flag, on):
        if flag not in APP_FLAGS:
            raise ValueError(flag)
        self.con.execute(f"UPDATE app SET {flag}=? WHERE id=?", (int(on), self.app_id(exe)))

    def apps(self):
        return self.con.execute("SELECT * FROM app ORDER BY name COLLATE NOCASE").fetchall()

    def sound_ignored(self):
        """Programs whose sound does not count. A listener that is not known yet is included, and
        one whose box was unticked is not."""
        known = dict(self.con.execute("SELECT exe, ignore_sound FROM app").fetchall())
        return {exe for exe, on in known.items() if on} | (LISTENERS - set(known))

    def flagged(self, flag):
        if flag not in APP_FLAGS:
            raise ValueError(flag)
        return {r[0] for r in self.con.execute(f"SELECT exe FROM app WHERE {flag}=1")}

    def site_id(self, host):
        row = self.con.execute("SELECT id FROM site WHERE host=?", (host,)).fetchone()
        if row:
            return row[0]
        return self.con.execute("INSERT INTO site (host) VALUES (?)", (host,)).lastrowid

    def set_site_excluded(self, host, on):
        self.con.execute("UPDATE site SET excluded=? WHERE id=?", (int(on), self.site_id(host)))

    def sites(self, also=None):
        """Sites that were visited or excluded, not those only listed with a category."""
        return self.con.execute(
            "SELECT * FROM site WHERE excluded=1 OR host=? OR id IN (SELECT site_id FROM segment)"
            " OR id IN (SELECT site_id FROM alongside) ORDER BY host", (also,)
        ).fetchall()

    def excluded_sites(self):
        return {r[0] for r in self.con.execute("SELECT host FROM site WHERE excluded=1")}

    # Categories

    def categories(self):
        return [dict(r) for r in self.con.execute(
            "SELECT * FROM category ORDER BY slot IS NULL, slot, name"
        )]

    def add_category(self, name, rating):
        """Raises sqlite3.IntegrityError if the name is taken."""
        self.con.execute("BEGIN IMMEDIATE")
        try:
            used = {r[0] for r in self.con.execute("SELECT slot FROM category")}
            slot = next((n for n in range(1, COLORS + 1) if n not in used), None)
            id = self.con.execute(
                "INSERT INTO category (name, rating, slot) VALUES (?, ?, ?)", (name, rating, slot)
            ).lastrowid
            self.con.execute("COMMIT")
        except BaseException:
            self.con.execute("ROLLBACK")
            raise
        return id

    def change_category(self, id, name, rating):
        return self.con.execute(
            "UPDATE category SET name=?, rating=? WHERE id=?", (name, rating, id)
        ).rowcount > 0

    def delete_category(self, id):
        return self.con.execute("DELETE FROM category WHERE id=?", (id,)).rowcount > 0

    def assign(self, kind, key, category):
        """Sort an app (by program name) or a site (by host). None removes its category."""
        table, column = {"app": ("app", "exe"), "site": ("site", "host")}[kind]
        return self.con.execute(
            f"UPDATE {table} SET category_id=? WHERE {column}=?", (category, key)
        ).rowcount > 0

    # Daily limits

    def limits(self):
        """Each limit with its kind ("app", "site" or "category"), key and name."""
        return self.con.execute(
            """SELECT l.id, l.minutes, l.alert_day, l.alert_level,
                      CASE WHEN a.id THEN 'app' WHEN w.id THEN 'site' ELSE 'category' END AS kind,
                      coalesce(a.exe, w.host, c.id) AS key, coalesce(a.name, w.host, c.name) AS name
               FROM daily_limit l LEFT JOIN app a ON a.id = l.app_id
               LEFT JOIN site w ON w.id = l.site_id LEFT JOIN category c ON c.id = l.category_id
               ORDER BY l.id"""
        ).fetchall()

    def set_limit(self, kind, target_id, minutes):
        """Add or change a limit. A changed limit can alert again today."""
        column = {"app": "app_id", "site": "site_id", "category": "category_id"}[kind]
        self.con.execute(
            f"""INSERT INTO daily_limit ({column}, minutes) VALUES (?, ?)
                ON CONFLICT({column}) DO UPDATE SET minutes=excluded.minutes, alert_level=0
                WHERE minutes != excluded.minutes""",
            (target_id, minutes),
        )

    def delete_limit(self, id):
        return self.con.execute("DELETE FROM daily_limit WHERE id=?", (id,)).rowcount > 0

    def mark_alert(self, id, minutes, day, level):
        """True if this alert was not sent yet and the limit is still the same."""
        return self.con.execute(
            """UPDATE daily_limit SET alert_day=:day, alert_level=:level
               WHERE id=:id AND minutes=:minutes AND (alert_day IS NOT :day OR alert_level < :level)""",
            {"id": id, "minutes": minutes, "day": day, "level": level},
        ).rowcount > 0

    # Focus sessions

    def start_focus(self, task, seconds, now):
        """Raises sqlite3.IntegrityError if a session is running."""
        self.con.execute(
            "INSERT INTO focus (task, start, planned) VALUES (?, ?, ?)", (task, now, seconds)
        )

    def stop_focus(self, now):
        return self.con.execute(
            "UPDATE focus SET end=min(max(start, ?), start + planned) WHERE end IS NULL", (now,)
        ).rowcount > 0

    def end_finished_focus(self, now):
        """End the session whose time is up, and return it."""
        return self.con.execute(
            "UPDATE focus SET end=start + planned WHERE end IS NULL AND start + planned <= ?"
            " RETURNING *", (now,),
        ).fetchall()

    def focus_sessions(self, count):
        return self.con.execute(
            "SELECT * FROM focus ORDER BY start DESC, id DESC LIMIT ?", (count,)
        ).fetchall()

    def delete_focus(self, id):
        return self.con.execute("DELETE FROM focus WHERE id=?", (id,)).rowcount > 0

    # Deleting history

    def erase(self, day=None):
        """Delete one day, or everything recorded, also from the backups.

        Settings stay. So do the names of apps and sites that have a setting or a limit.
        """
        start, end = self.day_bounds(day) if day else (float("-inf"), float("inf"))
        self.con.execute("PRAGMA secure_delete=ON")
        self.con.execute("BEGIN IMMEDIATE")
        try:
            # Keep the parts of a record before and after the day. The later part keeps the
            # row, because the running tracker may still be extending it.
            for table, columns in RECORDS.items():
                self.con.execute(
                    f"""INSERT INTO {table} (start, end, {columns})
                        SELECT start, :a, {columns} FROM {table}
                        WHERE start < :a AND end > :b""", {"a": start, "b": end},
                )
                self.con.execute(
                    f"UPDATE {table} SET start=:b WHERE start < :b AND end > :b", {"b": end}
                )
                self.con.execute(
                    f"UPDATE {table} SET end=:a WHERE start < :a AND end > :a AND end <= :b",
                    {"a": start, "b": end},
                )
                self.con.execute(f"DELETE FROM {table} WHERE start >= ? AND end <= ?", (start, end))
            self.con.execute("DELETE FROM focus WHERE start >= ? AND start < ?", (start, end))
            for table in ("quest", "plant"):
                self.con.execute(
                    f"DELETE FROM {table} WHERE :day IS NULL OR day = :day",
                    {"day": day and day.isoformat()},
                )
            self.con.execute(
                """DELETE FROM app WHERE never_idle + ignore_mic + excluded + ignore_sound = 0
                   AND id NOT IN (SELECT app_id FROM segment WHERE app_id IS NOT NULL)
                   AND id NOT IN (SELECT app_id FROM alongside)
                   AND id NOT IN (SELECT app_id FROM daily_limit WHERE app_id IS NOT NULL)"""
            )
            unused = self.con.execute(
                """SELECT id, host FROM site WHERE excluded = 0
                   AND id NOT IN (SELECT site_id FROM segment WHERE site_id IS NOT NULL)
                   AND id NOT IN (SELECT site_id FROM alongside WHERE site_id IS NOT NULL)
                   AND id NOT IN (SELECT site_id FROM daily_limit WHERE site_id IS NOT NULL)"""
            ).fetchall()
            # The sites the app came with say nothing about what was visited.
            self.con.executemany(
                "DELETE FROM site WHERE id=?", [(r["id"],) for r in unused if r["host"] not in HOSTS]
            )
            if end > float(self.get("confirmed") or 0):
                # The tracker holds some of this time in memory and must not write it back.
                self.set("erased", int(self.get("erased")) + 1)
            self.con.execute("COMMIT")
        except BaseException:
            self.con.execute("ROLLBACK")
            raise
        folder = self.folder / "backups"
        if folder.exists():
            for old in folder.iterdir():
                if old.suffix in (".db", ".partial"):
                    old.unlink()
        try:
            self.con.execute("VACUUM")
            self.con.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        except sqlite3.OperationalError as error:
            log.warning("Could not shrink the database after deleting: %s", error)
        self.daily_backup()

    # Segments

    def usage(self, start, end):
        """Seconds in use per app and site in the period. Site is NULL outside websites."""
        return self.con.execute(
            """SELECT a.exe, w.host AS site, sum(min(s.end, :b) - max(s.start, :a)) AS seconds
               FROM segment s JOIN app a ON a.id = s.app_id LEFT JOIN site w ON w.id = s.site_id
               WHERE s.end > :a AND s.start < :b GROUP BY s.app_id, s.site_id""",
            {"a": start, "b": end},
        ).fetchall()

    def save(self, changed, deleted, confirmed, name_for=lambda exe: exe, erased=None):
        """Write the engine's changes in one transaction.

        erased is the number of deletions the engine knows of. After a newer one, its
        changes are out of date and nothing is written.
        """
        self.con.execute("BEGIN IMMEDIATE")
        try:
            if erased is not None and self.get("erased") != erased:
                self.con.execute("ROLLBACK")
                return
            new_ids = []
            for seg in deleted:
                if seg.id is not None:
                    table = "alongside" if seg.state == OPEN else "segment"
                    self.con.execute(f"DELETE FROM {table} WHERE id=?", (seg.id,))
            for seg in changed:
                if seg.id is not None:
                    table = "alongside" if seg.state == OPEN else "segment"
                    self.con.execute(f"UPDATE {table} SET end=? WHERE id=?", (seg.end, seg.id))
                    continue
                app_id = site_id = None
                if seg.state in (ACTIVE, OPEN):
                    app_id = self.app_id(seg.app, name_for(seg.app))
                    site_id = self.site_id(seg.site) if seg.site else None
                table, values = "segment", (seg.state, app_id, seg.via, site_id)
                if seg.state == OPEN:
                    table, values = "alongside", (app_id, site_id, seg.place, int(seg.playing))
                cursor = self.con.execute(
                    f"INSERT INTO {table} (start, end, {RECORDS[table]}) VALUES (?, ?, ?, ?, ?, ?)",
                    (seg.start, seg.end, *values),
                )
                new_ids.append((seg, cursor.lastrowid))
            self.set("confirmed", confirmed)
            self.con.execute("COMMIT")
        except BaseException:
            if self.con.in_transaction:
                self.con.execute("ROLLBACK")
            raise
        for seg, row_id in new_ids:
            seg.id = row_id

    def drop_unconfirmed(self):
        """Cut in-use time that no activity confirmed, after a stop or crash."""
        confirmed = self.get("confirmed")
        if confirmed is None:
            return
        at = float(confirmed)
        self.con.execute("BEGIN IMMEDIATE")
        for table, which in (("segment", "state IN ('active', 'excluded')"), ("alongside", "1")):
            self.con.execute(f"DELETE FROM {table} WHERE {which} AND start >= ?", (at,))
            self.con.execute(f"UPDATE {table} SET end=? WHERE {which} AND end > ?", (at, at))
        self.con.execute("COMMIT")

    def recover(self, now=None):
        """On start, record the time since the last run as a gap."""
        now = time.time() if now is None else now
        self.drop_unconfirmed()
        last = self.con.execute("SELECT max(end) FROM segment").fetchone()[0]
        if last is not None and now > last:
            self.con.execute(
                "INSERT INTO segment (start, end, state) VALUES (?, ?, ?)",
                (last, now, NOT_RUNNING),
            )

    def segments(self, start, end):
        """Segments overlapping the period, clipped to it."""
        return self.con.execute(
            """SELECT max(s.start, :a) AS start, min(s.end, :b) AS end, s.state, s.via,
                      a.exe, a.name, w.host AS site
               FROM segment s LEFT JOIN app a ON a.id = s.app_id
               LEFT JOIN site w ON w.id = s.site_id
               WHERE s.end > :a AND s.start < :b ORDER BY s.start, s.id""",
            {"a": start, "b": end},
        ).fetchall()

    def alongside(self, start, end):
        """What was open besides the active time in the period, clipped to it."""
        return self.con.execute(
            """SELECT max(s.start, :a) AS start, min(s.end, :b) AS end, s.place, s.playing,
                      a.exe, a.name, w.host AS site
               FROM alongside s JOIN app a ON a.id = s.app_id LEFT JOIN site w ON w.id = s.site_id
               WHERE s.end > :a AND s.start < :b ORDER BY s.start, s.id""",
            {"a": start, "b": end},
        ).fetchall()
