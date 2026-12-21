"""Totals for days, weeks, months, limits and focus sessions, for the dashboard and commands.

Every view adds up the same segments. A website is part of its browser's time, so each
second belongs to one app and one category. Only open_windows() also counts what was open at
the same time, so its times can add up to more than the total.
"""

import time
from collections import defaultdict
from datetime import datetime, timedelta

from .defaults import NEUTRAL, RATINGS
from .rules import ACTIVE, AWAY, FRONT, LOCKED

HOUR = 3600
UNCATEGORIZED = {"id": None, "name": "Uncategorized", "rating": NEUTRAL, "slot": None}


def nearest(host, rules):
    """The host itself or the closest domain above it that is in rules, or None."""
    while host and host not in rules:
        host = host.partition(".")[2]
    return host or None


class Sorter:
    """Finds categories as they are set now, so a change also applies to past days."""

    def __init__(self, db):
        self.categories = {c["id"]: c for c in db.categories()} | {None: UNCATEGORIZED}
        self._apps = dict(db.con.execute("SELECT exe, category_id FROM app").fetchall())
        self._sites = dict(db.con.execute(
            "SELECT host, category_id FROM site WHERE category_id IS NOT NULL"
        ).fetchall())

    def site_rule(self, host):
        """The nearest site with a category: the host itself or a domain above it."""
        return nearest(host, self._sites)

    def category(self, exe, site=None):
        """A site's own category if it has one, otherwise the app's."""
        rule = self.site_rule(site)
        return self.categories[self._sites[rule] if rule else self._apps[exe]]

    def listed(self, seconds):
        """Categories with their time, longest first, from {id: seconds}."""
        return [
            self.categories[id] | {"seconds": s}
            for id, s in sorted(seconds.items(), key=lambda c: -c[1])
        ]


def first_day(db):
    first = db.con.execute("SELECT min(start) FROM segment").fetchone()[0]
    return db.day_of(first)


def day_summary(db, day):
    start, end = db.day_bounds(day)
    sorter = Sorter(db)
    apps, sites, gaps = {}, defaultdict(float), defaultdict(float)
    categories, ratings = defaultdict(float), dict.fromkeys(RATINGS, 0.0)
    # Real hours since the day began, so a day with a clock change has 23 or 25.
    hours = [0.0] * round((end - start) / HOUR)
    for row in db.segments(start, end):
        length = row["end"] - row["start"]
        if row["state"] != ACTIVE:
            gaps[row["state"]] += length
            continue
        app = apps.setdefault(row["exe"], {"exe": row["exe"], "name": row["name"], "seconds": 0.0})
        app["seconds"] += length
        if row["site"]:
            sites[row["site"]] += length
        category = sorter.category(row["exe"], row["site"])
        categories[category["id"]] += length
        ratings[category["rating"]] += length
        at = row["start"]
        while at < row["end"]:
            index = min(int((at - start) // HOUR), len(hours) - 1)
            # The last hour takes the rest, so this always ends.
            until = row["end"] if index == len(hours) - 1 else min(
                row["end"], start + (index + 1) * HOUR
            )
            hours[index] += until - at
            at = until
    return {
        "day": day.isoformat(),
        "first_day": first_day(db).isoformat(),
        "total": sum(a["seconds"] for a in apps.values()),
        "apps": sorted(apps.values(), key=lambda a: -a["seconds"]),
        # Part of the browser's time above, not extra time.
        "sites": [
            {"host": host, "seconds": seconds}
            for host, seconds in sorted(sites.items(), key=lambda s: -s[1])
        ],
        "categories": sorter.listed(categories),
        "ratings": ratings,
        "gaps": dict(sorted(gaps.items(), key=lambda g: -g[1])),
        "hours": [{"start": start + i * HOUR, "seconds": s} for i, s in enumerate(hours)],
    }


def open_windows(db, day):
    """Each app and website with its active time, and the time it was open in all.

    "seconds" is active time, plus time on another part of the screen or playing sound.
    "playing" lists how long each thing played sound, wherever it was.
    """
    start, end = db.day_bounds(day)
    names, apps, sites = {}, {}, {}
    playing, in_tabs = defaultdict(float), defaultdict(float)

    def add(found, key, active, seconds):
        item = found.setdefault(key, {"active": 0.0, "seconds": 0.0})
        item["active"] += active
        item["seconds"] += seconds

    for row in db.segments(start, end):
        if row["state"] == ACTIVE:
            names[row["exe"]] = row["name"]
            length = row["end"] - row["start"]
            add(apps, row["exe"], length, length)
            if row["site"]:
                # The same site can be active in one browser and on screen in another.
                add(sites, (row["site"], row["exe"]), length, length)
    for row in db.alongside(start, end):
        names[row["exe"]] = row["name"]
        length = row["end"] - row["start"]
        key = (row["site"], row["exe"])
        if row["place"] != FRONT:
            add(sites if row["site"] else apps, key if row["site"] else row["exe"], 0.0, length)
        if row["playing"]:
            playing[key] += length
            if row["site"]:
                in_tabs[row["exe"]] += length
    by_host = {}
    for (host, _), item in sites.items():
        add(by_host, host, item["active"], item["seconds"])
    sounds = defaultdict(float)
    for (host, exe), seconds in playing.items():
        if not host:
            # What is left of a browser's sound after its websites.
            seconds -= in_tabs[exe]
            if in_tabs[exe] and seconds < 60:
                continue
        sounds[host or names[exe]] += seconds

    def listed(items):
        return sorted(items, key=lambda i: -i["seconds"])

    return {
        "apps": listed({"exe": exe, "name": names[exe]} | item for exe, item in apps.items()),
        "sites": listed({"host": host} | item for host, item in by_host.items()),
        "playing": listed({"name": n, "seconds": s} for n, s in sounds.items() if s > 0),
    }


def timeline(db, day):
    """The day in order. Neighbours with the same app and site are one block."""
    start, end = db.day_bounds(day)
    sorter = Sorter(db)
    blocks = []
    for row in db.segments(start, end):
        last = blocks[-1] if blocks else None
        key = (row["state"], row["exe"], row["site"])
        if last and key == (last["state"], last["exe"], last["site"]) \
                and abs(row["start"] - last["end"]) < 1:
            last["end"] = row["end"]
            last["seconds"] += row["end"] - row["start"]
            continue
        block = {k: row[k] for k in ("start", "end", "state", "exe", "name", "site")}
        block["seconds"] = row["end"] - row["start"]
        if row["state"] == ACTIVE:
            category = sorter.category(row["exe"], row["site"])
            block |= {"category": category["name"], "rating": category["rating"]}
        blocks.append(block)
    used = [b for b in blocks if b["state"] == ACTIVE]
    return {
        "day": day.isoformat(),
        "first_day": first_day(db).isoformat(),
        "start": start,
        "hours": round((end - start) / HOUR),
        "total": sum(b["seconds"] for b in used),
        "switches": sum(
            (a["exe"], a["site"]) != (b["exe"], b["site"]) for a, b in zip(used, used[1:])
        ),
        "longest": max((b["seconds"] for b in used), default=0),
        "blocks": blocks,
    }


def period_bounds(period, day):
    """First day of the week (from Monday) or month that day is in, and of the next one."""
    if period == "week":
        first = day - timedelta(days=day.weekday())
        return first, first + timedelta(days=7)
    first = day.replace(day=1)
    return first, (first + timedelta(days=31)).replace(day=1)


def trends(db, period, day, now=None):
    now = time.time() if now is None else now
    today = db.day_of(now)
    first, after = period_bounds(period, day)
    sorter = Sorter(db)

    def usage(start, end):
        seconds = defaultdict(float)
        for row in db.usage(start, end):
            seconds[sorter.category(row["exe"], row["site"])["id"]] += row["seconds"]
        return seconds

    days, totals = [], defaultdict(float)
    for number in range((after - first).days):
        date_ = first + timedelta(days=number)
        seconds = usage(*db.day_bounds(date_))
        for id, s in seconds.items():
            totals[id] += s
        days.append({
            "day": date_.isoformat(),
            "total": sum(seconds.values()),
            "categories": sorter.listed(seconds),
        })

    # A period still under way is compared with the one before it up to the same point.
    began = first_day(db)
    before, _ = period_bounds(period, first - timedelta(days=1))
    previous = None
    if began <= before and first <= today:
        until = db.day_bounds(first)[0]
        if today < after:
            same_day = before + (today - first)
            if same_day < first:
                into_day = now - db.day_bounds(today)[0]
                until = min(db.day_bounds(same_day)[0] + into_day, until)
        previous = usage(db.day_bounds(before)[0], until)
        for id in previous:
            totals.setdefault(id, 0.0)
    used = [d["total"] for d in days if d["total"]]
    categories = sorter.listed(totals)
    for category in categories:
        category["previous"] = None if previous is None else previous.get(category["id"], 0.0)
    return {
        "period": period,
        "first": first.isoformat(),
        "last": (after - timedelta(days=1)).isoformat(),
        "first_day": began.isoformat(),
        "under_way": first <= today < after,
        "total": sum(d["total"] for d in days),
        "previous": None if previous is None else sum(previous.values()),
        "average": sum(used) / len(used) if used else 0.0,
        "days_used": len(used),
        "categories": categories,
        "days": days,
    }


def sorting(db):
    """Every category, and every app and site that was used, longest first."""
    sorter = Sorter(db)
    apps, sites = defaultdict(float), defaultdict(float)
    for row in db.usage(0, 1e12):
        apps[row["exe"]] += row["seconds"]
        if row["site"]:
            sites[row["site"]] += row["seconds"]
    listed_sites = []
    for row in db.sites():
        parent = sorter.site_rule(row["host"].partition(".")[2])
        listed_sites.append({
            "key": row["host"],
            "name": row["host"],
            "category": row["category_id"],
            # Where its category comes from when it has none of its own.
            "parent": parent,
            "parent_category": sorter.category(None, parent)["name"] if parent else None,
            "seconds": sites[row["host"]],
        })
    return {
        "categories": list(db.categories()),
        "apps": sorted(
            ({"key": a["exe"], "name": a["name"], "category": a["category_id"],
              "seconds": apps[a["exe"]]} for a in db.apps()),
            key=lambda a: -a["seconds"],
        ),
        "sites": sorted(listed_sites, key=lambda s: -s["seconds"]),
    }


def limits(db, now=None):
    """Today's time towards each limit, up to the last activity.

    Later time is dropped if you turn out to be away, so it must not trigger an alert.
    """
    now = time.time() if now is None else now
    rows = db.limits()
    start = db.day_bounds(db.day_of(now))[0]
    end = min(now, float(db.get("confirmed") or 0))
    totals = defaultdict(float)
    if rows and end > start:
        sorter = Sorter(db)
        hosts = {r["key"] for r in rows if r["kind"] == "site"}
        for row in db.usage(start, end):
            totals["app", row["exe"]] += row["seconds"]
            totals["category", sorter.category(row["exe"], row["site"])["id"]] += row["seconds"]
            totals["site", nearest(row["site"], hosts)] += row["seconds"]
    return [
        {k: r[k] for k in ("id", "kind", "key", "name", "minutes")}
        | {"seconds": totals[r["kind"], r["key"]]}
        for r in rows
    ]


def focus(db, now=None, count=50):
    """The running session, if any, and the latest finished ones with their split."""
    now = time.time() if now is None else now
    sorter = Sorter(db)
    last = db.con.execute("SELECT max(end) FROM segment").fetchone()[0] or 0
    # The newest seconds are not saved yet, which does not make them untracked.
    recorded = last if 0 <= now - last < 30 else now
    running, finished = None, []
    for row in db.focus_sessions(count):
        planned_end = row["start"] + row["planned"]
        end = row["end"] if row["end"] is not None else min(now, planned_end)
        split = dict.fromkeys((*RATINGS, "away", "untracked"), 0.0)
        until = max(row["start"], min(end, recorded))
        if until > row["start"]:
            for segment in db.segments(row["start"], until):
                length = segment["end"] - segment["start"]
                if segment["state"] == ACTIVE:
                    split[sorter.category(segment["exe"], segment["site"])["rating"]] += length
                elif segment["state"] in (AWAY, LOCKED):
                    split["away"] += length
        split["untracked"] = max(0.0, until - row["start"] - sum(split.values()))
        session = {
            "id": row["id"], "task": row["task"], "start": row["start"], "end": end,
            "planned": row["planned"], "split": split,
            "today": db.day_of(row["start"]) == db.day_of(now),
        }
        if row["end"] is None and now < planned_end:
            running = session
        else:
            finished.append(session)
    return {"now": now, "running": running, "sessions": finished}


def settings(db):
    data = sorting(db)
    flags = {a["exe"]: a for a in db.apps()}
    sites = {s["key"] for s in data["sites"]} | {s["parent"] for s in data["sites"] if s["parent"]}
    return {
        "idle_minutes": float(db.get("idle_seconds")) / 60,
        "cap_hours": float(db.get("cap_seconds")) / 3600,
        "quests": db.get("quests") == "1",
        "day_start_hour": int(db.get("day_start_hour")),
        "today": db.day_of().isoformat(),
        "limits": limits(db),
        "categories": data["categories"],
        "apps": [
            {k: a[k] for k in ("key", "name", "seconds")}
            | {k: bool(flags[a["key"]][k]) for k in ("never_idle", "ignore_mic", "excluded", "ignore_sound")}
            for a in data["apps"]
        ],
        "sites": sorted(sites),
        "excluded_sites": sorted(db.excluded_sites()),
        "first_day": first_day(db).isoformat(),
    }


def export(db):
    """Every record as rows for a CSV file, oldest first."""
    def safe(text):
        # A spreadsheet would run a name that starts like a formula.
        return "'" + text if text and text[0] in "=+-@" else text or ""

    sorter = Sorter(db)
    yield ("start", "end", "seconds", "state", "app", "program", "website", "category", "rating",
           "counted through", "playing sound")
    # These overlap the active time. A browser's own rows have no website.
    places = {"front": "also: in front", "screen": "also: on screen", "hidden": "also: in background"}
    rows = [dict(r) | {"playing": 0} for r in db.segments(0, 1e12)]
    rows += [dict(r) | {"state": places[r["place"]], "via": None} for r in db.alongside(0, 1e12)]
    for row in sorted(rows, key=lambda r: r["start"]):
        category = {"name": "", "rating": ""}
        if row["exe"]:
            category = sorter.category(row["exe"], row["site"])
        yield (
            *(datetime.fromtimestamp(row[k]).astimezone().isoformat(" ", "seconds")
              for k in ("start", "end")),
            round(row["end"] - row["start"], 1), row["state"], safe(row["name"]), safe(row["exe"]),
            safe(row["site"]), safe(category["name"]), category["rating"], row["via"] or "",
            "yes" if row["playing"] else "",
        )
