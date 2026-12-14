"""Three small quests a day, and the plant that grows from them.

Goals are set when a day's quests are first needed and then stay. A day is settled once, after
it ends: its plant is stored and never shrinks, however apps are sorted later.

Quest minutes are softer than the times on the other pages. Something distracting that plays on
another display only takes a little from the work in front of it, and music takes nothing.
"""

import time
from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta
from statistics import median

from .defaults import DISTRACTING, MUSIC, PRODUCTIVE
from .report import Sorter, first_day, period_bounds
from .rules import ACTIVE, AWAY, IN_USE, LOCKED, SCREEN, VIDEO
from .sites import covered

KINDS = ("focus", "break", "balance")
MINUTE = 60
HOUR = 3600
USED = 30 * MINUTE  # with less screen time than this, a day has no plant and counts for nothing
BESIDE = 1 / 4  # the part of a productive minute that something distracting beside it takes
WATCHED = 1 / 2  # the part of a video that counts as work, if work is on screen and input stopped
RECENT = 14  # days in use that make a usual day
LOOK_BACK = 60  # calendar days to find them in


def _spans(rows):
    """Merge rows, sorted by start, into periods that do not overlap."""
    spans = []
    for row in rows:
        if spans and row["start"] <= spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], row["end"])
        else:
            spans.append([row["start"], row["end"]])
    return spans


def _overlap(spans, start, end):
    total, index = 0.0, bisect_right(spans, start, key=lambda span: span[1])
    while index < len(spans) and spans[index][0] < end:
        total += min(end, spans[index][1]) - max(start, spans[index][0])
        index += 1
    return total


class Tally:
    """The time in a period, as quests count it."""

    def __init__(self, db, sorter, start, end):
        self.total = self.productive = self.distracting = 0.0
        self.categories = defaultdict(float)  # as quests count it
        self.used = defaultdict(float)  # as the other pages count it
        shown = [r for r in db.alongside(start, end) if r["place"] == SCREEN] if end > start else []
        # A browser has rows of its own next to those of its websites.
        browsers = {r["exe"] for r in shown if r["site"]}
        shown = [r for r in shown if r["site"] or r["exe"] not in browsers]

        def rated(rows, rating):
            return _spans(r for r in rows if sorter.category(r["exe"], r["site"])["rating"] == rating)

        work = rated(shown, PRODUCTIVE)
        videos = rated((r for r in shown if r["playing"] and r["exe"] not in MUSIC
                        and not covered(r["site"], MUSIC)), DISTRACTING)
        for row in db.segments(start, end) if end > start else ():
            if row["state"] != ACTIVE:
                continue
            length = row["end"] - row["start"]
            category = sorter.category(row["exe"], row["site"])
            self.total += length
            self.used[category["id"]] += length
            if category["rating"] == PRODUCTIVE:
                self.productive += length - BESIDE * _overlap(videos, row["start"], row["end"])
            elif row["via"] == VIDEO:
                worked = WATCHED * _overlap(work, row["start"], row["end"])
                self.productive += worked
                length -= worked
            self.categories[category["id"]] += length
            if category["rating"] == DISTRACTING:
                self.distracting += length


class _Garden:
    def __init__(self, db, now):
        self.db, self.now = db, now
        self.sorter = Sorter(db)
        self.today = db.day_of(now)
        # Later time is dropped if you turn out to be away.
        self.recorded = min(now, float(db.get("confirmed") or 0))
        self._tallies = {}

    def tally(self, day):
        if day not in self._tallies:
            start, end = self.db.day_bounds(day)
            self._tallies[day] = Tally(self.db, self.sorter, start, min(end, self.recorded))
        return self._tallies[day]

    def rows(self, day):
        rows = self.db.con.execute("SELECT * FROM quest WHERE day=?", (day.isoformat(),)).fetchall()
        return sorted(rows, key=lambda r: KINDS.index(r["kind"]))

    # Goals: how many, how long, and the category for balance (None is everything distracting)

    def _recent(self, day):
        """Tallies of the last days in use before this one."""
        first, found = first_day(self.db), []
        for back in range(1, LOOK_BACK + 1):
            before = day - timedelta(days=back)
            if before < first or len(found) == RECENT:
                break
            if self.tally(before).total >= USED:
                found.append(self.tally(before))
        return found

    def _focus_goal(self, day):
        managed = self.db.con.execute(
            "SELECT count(*) FROM quest WHERE kind='focus' AND done IS NOT NULL AND day>=? AND day<?",
            ((day - timedelta(days=7)).isoformat(), day.isoformat()),
        ).fetchone()[0]
        return 1, (50 if managed >= 5 else 25) * MINUTE, None

    def _balance_goal(self, day):
        recent = self._recent(day)
        totals = defaultdict(float)
        for tally in recent:
            for id, seconds in tally.categories.items():
                if self.sorter.categories[id]["rating"] == DISTRACTING:
                    totals[id] += seconds
        if len(recent) < 3 or not totals:
            return 1, 2 * HOUR, None
        largest = max(totals, key=totals.get)
        return 1, self._usual(t.categories.get(largest, 0.0) for t in recent), largest

    @staticmethod
    def _usual(times):
        """The middle value, to five minutes and never under half an hour."""
        return max(30 * MINUTE, round(median(times) / (5 * MINUTE)) * 5 * MINUTE)

    def _other_goal(self, day, quest):
        """What a quest can be swapped for, or None."""
        if quest["kind"] == "focus":
            return 2, 15 * MINUTE, None
        if quest["kind"] == "break":
            return 1, 30 * MINUTE, None
        if quest["category_id"] is None:
            return None
        usual = self._usual([t.distracting for t in self._recent(day)] or [0.0])
        return 1, max(usual, quest["seconds"]), None

    def plan(self, day):
        """Set the day's quests, unless they are there already."""
        present = {r["kind"] for r in self.rows(day)}
        if len(present) == len(KINDS):
            return
        goals = {"focus": self._focus_goal, "break": lambda day: (2, 10 * MINUTE, None),
                 "balance": self._balance_goal}
        for kind in KINDS:
            if kind not in present:
                self.db.con.execute(
                    "INSERT INTO quest (day, kind, count, seconds, category_id) VALUES (?, ?, ?, ?, ?)",
                    (day.isoformat(), kind, *goals[kind](day)),
                )

    def swap(self, kind):
        """False if today's quest of this kind cannot be changed, or one was already."""
        rows = self.rows(self.today)
        quest = next((r for r in rows if r["kind"] == kind), None)
        if not quest or quest["done"] is not None or any(r["swapped"] for r in rows):
            return False
        goal = self._other_goal(self.today, quest)
        if not goal:
            return False
        self.db.con.execute(
            "UPDATE quest SET count=?, seconds=?, category_id=?, swapped=1 WHERE day=? AND kind=?",
            (*goal, quest["day"], kind),
        )
        return True

    # Progress: (how far, when it was finished or None)

    def progress(self, day, quest):
        if quest["kind"] == "balance":
            return self._balance(day, quest)
        ends = self._sessions(day, quest) if quest["kind"] == "focus" else self._breaks(day, quest)
        return len(ends), ends[quest["count"] - 1] if len(ends) >= quest["count"] else None

    def _sessions(self, day, quest):
        """When each session that counts ended. It belongs to the day it ends on."""
        start, end = self.db.day_bounds(day)
        rows = self.db.con.execute(
            """SELECT start, start + planned AS finish FROM focus
               WHERE finish >= ? AND finish < ? AND finish <= ? AND planned >= ?
               AND (end IS NULL OR end >= finish) ORDER BY finish""",
            (start, end, self.now, quest["seconds"]),
        )
        return [
            r["finish"] for r in rows
            if Tally(self.db, self.sorter, r["start"], r["finish"]).productive
            >= (r["finish"] - r["start"]) / 2
        ]

    def _breaks(self, day, quest):
        """When you came back from each break. Before the first use and after the last is not one."""
        ends, left = [], None
        started = False
        start, end = self.db.day_bounds(day)
        for row in self.db.segments(start, end):
            if row["state"] in IN_USE:
                if left is not None and row["start"] - left >= quest["seconds"]:
                    ends.append(row["start"])
                started, left = True, None
            elif row["state"] in (AWAY, LOCKED):
                if started and left is None:
                    left = row["start"]
            else:
                started, left = False, None
        return ends

    def _balance(self, day, quest):
        tally = self.tally(day)
        used = tally.distracting
        if quest["category_id"] is not None:
            used = tally.categories.get(quest["category_id"], 0.0)
        end = self.db.day_bounds(day)[1]
        return used, end if day < self.today and used < quest["seconds"] else None

    def note(self, day):
        """Store what was finished on the day. It stays finished."""
        for quest in self.rows(day):
            if quest["done"] is None:
                done = self.progress(day, quest)[1]
                if done is not None:
                    self.db.con.execute(
                        "UPDATE quest SET done=? WHERE day=? AND kind=?",
                        (done, quest["day"], quest["kind"]),
                    )

    # Plants

    def plant(self, day):
        """(stage from 0 to 3, category used most), or None with too little screen time."""
        tally = self.tally(day)
        if tally.total < USED:
            return None
        stage = sum(q["done"] is not None for q in self.rows(day))
        return stage, max(tally.used, key=tally.used.get)

    def settle(self, day):
        if self.tally(day).total < USED:
            self.db.con.execute(
                "DELETE FROM quest WHERE day=:day AND :day NOT IN (SELECT day FROM plant)",
                {"day": day.isoformat()},
            )
            return
        self.plan(day)
        self.note(day)
        self.db.con.execute(
            """INSERT INTO plant (day, stage, category_id) VALUES (?, ?, ?)
               ON CONFLICT(day) DO UPDATE SET stage=max(stage, excluded.stage)""",
            (day.isoformat(), *self.plant(day)),
        )

    def update(self):
        until = self.db.get("garden_until")
        day = first_day(self.db)
        if until:
            day = max(day, date.fromisoformat(until))
        # The hour a day starts at can be moved, which can make yesterday today again.
        day = min(day, self.today)
        while day < self.today:
            self.settle(day)
            day += timedelta(days=1)
        if until != day.isoformat():
            self.db.set("garden_until", day.isoformat())
        self.plan(day)
        self.note(day)

    # For the pages

    def _category(self, id):
        return {k: self.sorter.categories[id][k] for k in ("name", "slot")}

    def show(self, day):
        """The day's quests and plant, or None if it has none."""
        rows = self.rows(day)
        if not rows:
            return None
        today = day == self.today
        can_swap = today and not any(r["swapped"] for r in rows)
        quests = []
        for row in rows:
            category = row["category_id"]
            quests.append({
                "kind": row["kind"], "count": row["count"], "seconds": row["seconds"],
                "category": None if category is None else self.sorter.categories[category]["name"],
                "done": row["done"],
                "progress": self.progress(day, row)[0] if today else None,
                "swap": can_swap and row["done"] is None
                        and (row["kind"] != "balance" or category is not None),
            })
        if today:
            plant = self.plant(day)
        else:
            plant = self.db.con.execute(
                "SELECT stage, category_id FROM plant WHERE day=?", (day.isoformat(),)
            ).fetchone()
        return {
            "day": day.isoformat(),
            "quests": quests,
            "stage": plant[0] if plant else None,
            "category": self._category(plant[1]) if plant else None,
        }


def is_on(db):
    return db.get("quests") == "1"


def update(db, now=None):
    """Settle the days that ended and note what was finished today."""
    with db.transaction():
        _Garden(db, time.time() if now is None else now).update()


def day_view(db, day, now=None):
    """The quests and plant of a day, or None if it has none or they are turned off."""
    if not is_on(db):
        return None
    now = time.time() if now is None else now
    update(db, now)
    return _Garden(db, now).show(day)


def month_view(db, day, now=None):
    """The garden of the month that the day is in."""
    now = time.time() if now is None else now
    first, after = period_bounds("month", day)
    days, on = [], is_on(db)
    if on:
        update(db, now)
        garden = _Garden(db, now)
        shown = (garden.show(first + timedelta(days=n)) for n in range((after - first).days))
        days = [d for d in shown if d and d["stage"] is not None]
    return {
        "on": on,
        "first": first.isoformat(),
        "last": (after - timedelta(days=1)).isoformat(),
        "first_day": first_day(db).isoformat(),
        "plants": days,
    }


def swap(db, kind, now=None):
    """Change one of today's quests for another of its kind. False if that is not possible."""
    now = time.time() if now is None else now
    update(db, now)
    with db.transaction():
        return _Garden(db, now).swap(kind)
