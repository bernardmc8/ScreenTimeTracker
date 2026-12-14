import json
import sqlite3
import unittest
from datetime import date, timedelta
from unittest import mock

from screentime import db as db_module
from screentime import defaults, quests
from screentime.db import Database
from screentime.report import Sorter
from screentime.rules import Segment
from tests.test_categories import DAY, CategoryCase, at
from tests.test_rules import Simulation
from tests.test_web import Base, DashboardCase
from tests.test_windows import MoreWindows

MINUTE = 60
NEXT = DAY + timedelta(days=1)


class QuestCase(CategoryCase):
    def setUp(self):
        super().setUp()
        self.db.set("confirmed", at(DAY + timedelta(days=60), 0))

    def add(self, *segments):
        confirmed = self.db.get("confirmed")
        super().add(*segments)
        self.db.set("confirmed", confirmed)

    def beside(self, day, hour, hours, app, site=None, playing=True, place="screen"):
        self.add((at(day, hour), at(day, hour + hours), "open", app, None, site, place, playing))

    def tally(self, day=DAY):
        return quests.Tally(self.db, Sorter(self.db), *self.db.day_bounds(day))

    def view(self, day=DAY, hour=20, seen_on=None):
        return quests.day_view(self.db, day, at(seen_on or day, hour))

    def quest(self, kind, *args, **options):
        return next(q for q in self.view(*args, **options)["quests"] if q["kind"] == kind)

    def session(self, day, hour, minutes, stop=None):
        self.db.start_focus("", minutes * MINUTE, at(day, hour))
        self.db.stop_focus(at(day, hour) + (stop or minutes) * MINUTE)


class TallyTest(QuestCase):
    def minutes(self):
        tally = self.tally()
        return round(tally.productive / 60, 3), round(tally.distracting / 60, 3)

    def test_music_has_no_effect(self):
        self.use(DAY, 9, 1)
        self.beside(DAY, 9, 1, "spotify.exe")
        self.beside(DAY, 9, 1, "chrome.exe", "music.youtube.com")
        # Not even if it is sorted as distracting.
        self.db.assign("app", "spotify.exe", self.named("Video"))
        self.assertEqual(self.minutes(), (60, 0))

    def test_a_video_beside_work_takes_a_quarter_of_the_minutes_it_plays(self):
        self.use(DAY, 9, 1)
        # A browser has a row of its own and one for the site, which are the same video.
        self.beside(DAY, 9.5, 1, "chrome.exe")
        self.beside(DAY, 9.5, 1, "chrome.exe", "m.youtube.com")
        self.beside(DAY, 9.5, 0.25, "vlc.exe")  # a second video takes nothing more
        self.assertEqual(self.minutes(), (30 + 30 * 0.75, 0))

    def test_a_silent_or_hidden_video_has_no_effect(self):
        self.use(DAY, 9, 1)
        self.beside(DAY, 9, 0.5, "chrome.exe", "youtube.com", playing=False)
        self.beside(DAY, 9.5, 0.5, "chrome.exe", "youtube.com", place="hidden")
        self.assertEqual(self.minutes(), (60, 0))

    def watch(self, via, site="youtube.com"):
        self.add((at(DAY, 9), at(DAY, 10), "active", "chrome.exe", via, site))

    def test_a_video_that_took_over_from_work_is_shared(self):
        self.watch("video")
        self.beside(DAY, 9, 0.5, "code.exe", playing=False)
        self.assertEqual(self.minutes(), (15, 45))
        self.assertEqual(self.tally().total, 3600)

    def test_a_video_with_an_unknown_site_is_shared_too(self):
        self.watch("video", None)
        self.beside(DAY, 9, 1, "code.exe", playing=False)
        self.assertEqual(self.minutes(), (30, 0))

    def test_a_video_you_use_yourself_counts_in_full(self):
        self.watch("input")
        self.beside(DAY, 9, 1, "code.exe", playing=False)
        self.assertEqual(self.minutes(), (0, 60))

    def test_the_other_pages_keep_the_real_times(self):
        self.watch("video")
        self.beside(DAY, 9, 1, "code.exe", playing=False)
        self.assertEqual(self.day(), {"Video": 1})

    def test_overlaps(self):
        spans = quests._spans([{"start": a, "end": b} for a, b in ((0, 5), (3, 8), (8, 9), (20, 30))])
        self.assertEqual(spans, [[0, 9], [20, 30]])
        for period, expected in (((2, 25), 12), ((9, 20), 0), ((30, 40), 0), ((4, 6), 2)):
            self.assertEqual(quests._overlap(spans, *period), expected)


class VideoMarkTest(MoreWindows):
    def test_time_a_video_gets_for_lack_of_input_is_marked(self):
        self.sites, self.audible = {2: "youtube.com"}, {("chrome.exe", "youtube.com")}
        video = {"shown": [1, 2], "playing": {"chrome.exe": 0.1}, "kept_on": True}
        self.assertFalse(self.settle(idle=10, **video).video)
        self.assertTrue(self.settle(idle=60, **video).video)

    def test_the_mark_is_stored(self):
        sim = Simulation()
        sim.run(60, "word.exe", typing=True)
        sim.run(60, "chrome.exe", sound=True, video=True)
        self.assertEqual({s.via for s in sim.stored if s.app == "chrome.exe"}, {"video"})


class FocusTest(QuestCase):
    def test_a_finished_productive_session_counts(self):
        self.use(DAY, 9, 1)
        self.assertEqual(self.quest("focus", hour=9.4)["progress"], 0)
        self.session(DAY, 9, 25)
        self.assertEqual(self.quest("focus", hour=9.5)["done"], at(DAY, 9) + 25 * MINUTE)

    def test_these_do_not_count(self):
        self.use(DAY, 9, 1, "vlc.exe")
        self.use(DAY, 10, 8)
        self.session(DAY, 9, 25)            # not productive
        self.session(DAY, 10, 20)           # too short
        self.session(DAY, 11, 25, stop=24)  # stopped early
        self.assertIsNone(self.quest("focus")["done"])

    def test_a_video_beside_the_work_does_not_spoil_it(self):
        self.use(DAY, 9, 1)
        self.beside(DAY, 9, 1, "vlc.exe")
        self.session(DAY, 9, 25)
        self.assertIsNotNone(self.quest("focus")["done"])

    def test_a_session_across_the_end_of_the_day_belongs_to_the_next(self):
        self.use(DAY, 20, 12)
        self.session(DAY, 27.9, 25)
        self.assertIsNone(self.quest("focus", DAY, seen_on=NEXT)["done"])
        self.assertIsNotNone(self.quest("focus", NEXT)["done"])

    def test_the_goal_grows_after_five_days_of_seven(self):
        for back in range(1, 6):
            self.use(DAY - timedelta(days=back), 9, 1)
            self.session(DAY - timedelta(days=back), 9, 25)
        self.use(DAY, 9, 1)
        self.assertEqual(self.quest("focus")["seconds"], 50 * MINUTE)
        self.assertEqual(self.quest("focus", DAY - timedelta(days=1), seen_on=DAY)["seconds"], 25 * MINUTE)

    def test_it_stays_done_when_the_session_is_deleted_or_apps_are_sorted_again(self):
        self.use(DAY, 9, 1)
        self.session(DAY, 9, 25)
        self.view()
        self.db.delete_focus(1)
        self.db.assign("app", "code.exe", self.named("Games"))
        self.assertIsNotNone(self.quest("focus")["done"])


class BreakTest(QuestCase):
    def test_breaks_between_use(self):
        minute = lambda m: at(DAY, 9) + m * MINUTE
        self.add(
            (minute(-120), minute(0), "locked"),  # the night
            (minute(0), minute(30), "active", "code.exe", "input"),
            (minute(30), minute(35), "away"), (minute(35), minute(41), "locked"),  # one break
            (minute(41), minute(50), "active", "code.exe", "input"),
            (minute(50), minute(58), "away"),  # too short
            (minute(58), minute(70), "active", "code.exe", "input"),
            (minute(70), minute(85), "away"),
        )
        quest = self.quest("break")  # not back from the last one yet
        self.assertEqual((quest["progress"], quest["done"]), (1, None))
        self.add((minute(85), minute(90), "active", "code.exe", "input"))
        self.assertEqual(self.quest("break")["done"], minute(85))

    def test_pausing_or_closing_the_tracker_is_not_a_break(self):
        self.use(DAY, 9, 1)
        self.add((at(DAY, 10), at(DAY, 11), "paused"), (at(DAY, 12), at(DAY, 13), "not_running"))
        self.use(DAY, 11, 1)
        self.use(DAY, 13, 1)
        self.assertEqual(self.quest("break")["progress"], 0)


class BalanceTest(QuestCase):
    def test_the_first_days_use_all_distracting_time(self):
        self.use(DAY, 9, 1.5, "vlc.exe")
        quest = self.quest("balance")
        self.assertEqual((quest["category"], quest["seconds"], quest["progress"]), (None, 7200, 5400))
        self.assertFalse(quest["swap"])
        self.assertIsNone(quest["done"])  # only once the day is over
        self.assertIsNotNone(self.quest("balance", DAY, seen_on=NEXT)["done"])

    def games(self, *hours):
        for back, length in enumerate(hours, 1):
            self.use(DAY - timedelta(days=back), 9, 1)
            self.use(DAY - timedelta(days=back), 10, length, "steam.exe")

    def test_then_it_is_the_middle_of_the_largest_category(self):
        self.games(1, 1.72, 5)
        self.use(DAY - timedelta(days=4), 9, 0.2, "steam.exe")  # hardly used, so left out
        self.use(DAY - timedelta(days=2), 15, 0.5, "vlc.exe")
        quest = self.quest("balance")
        self.assertEqual((quest["category"], quest["seconds"]), ("Games", 105 * MINUTE))

    def test_the_goal_is_never_under_half_an_hour(self):
        self.games(0.1, 0.1, 0.1)
        self.assertEqual(self.quest("balance")["seconds"], 30 * MINUTE)

    def test_the_goal_of_a_day_does_not_move(self):
        self.games(1, 1, 1)
        self.view()
        self.db.assign("app", "steam.exe", self.named("Work"))
        self.assertEqual(self.quest("balance")["seconds"], 60 * MINUTE)

    def test_over_the_goal(self):
        self.use(DAY, 9, 3, "vlc.exe")
        self.assertIsNone(self.quest("balance", DAY, seen_on=NEXT)["done"])


class PlantTest(QuestCase):
    def full_day(self, day):
        """One focus session and two breaks, with hardly any distraction."""
        for hour in (9, 10, 11):
            self.use(day, hour, 0.75)
            self.add((at(day, hour + 0.75), at(day, hour + 1), "away"))
        self.use(day, 12, 0.25)
        self.session(day, 9, 25)

    def test_grows_with_each_quest_and_flowers_when_the_day_is_over(self):
        self.use(DAY, 9, 0.4)
        self.assertIsNone(self.view(hour=9.4)["stage"])
        self.db.erase()
        self.db.set("confirmed", at(NEXT, 20))
        self.full_day(DAY)
        self.assertEqual(self.view()["stage"], 2)
        plant = self.view(DAY, seen_on=NEXT)
        self.assertEqual((plant["stage"], plant["category"]["name"]), (3, "Work"))

    def test_never_shrinks(self):
        self.full_day(DAY)
        self.view(DAY, seen_on=NEXT)
        self.db.assign("app", "code.exe", self.named("Games"))
        self.db.set("day_start_hour", 0)
        self.view(NEXT)
        self.assertEqual(self.view(DAY, seen_on=NEXT)["stage"], 3)

    def test_days_away_leave_open_ground(self):
        self.full_day(DAY)
        self.use(NEXT, 9, 0.3)
        later = DAY + timedelta(days=3)
        self.use(later, 9, 1)
        month = quests.month_view(self.db, DAY, at(later, 20))
        self.assertEqual([(p["day"], p["stage"]) for p in month["plants"]],
                         [(DAY.isoformat(), 3), (later.isoformat(), 0)])
        self.assertIsNone(self.view(NEXT, seen_on=later))

    def test_more_hours_earn_nothing(self):
        self.use(DAY, 9, 10)
        self.assertEqual(self.view(DAY, hour=23)["stage"], 0)

    def test_time_that_no_activity_confirmed_is_left_out(self):
        self.use(DAY, 9, 1)
        self.db.set("confirmed", at(DAY, 9.2))
        self.assertIsNone(self.view(hour=10)["stage"])

    def test_months(self):
        self.full_day(date(2026, 11, 30))
        self.full_day(DAY)
        for day, count in ((date(2026, 11, 5), 1), (DAY, 1), (date(2026, 10, 5), 0)):
            self.assertEqual(len(quests.month_view(self.db, day, at(NEXT, 9))["plants"]), count)

    def test_deleting_a_day_deletes_its_plant_and_it_does_not_come_back(self):
        self.full_day(DAY)
        self.full_day(NEXT)
        later = NEXT + timedelta(days=1)
        self.view(later)
        self.db.erase(DAY)
        self.assertIsNone(self.view(DAY, seen_on=later))
        self.assertIsNotNone(self.view(NEXT, seen_on=later)["stage"])
        self.db.erase()
        for table in ("quest", "plant"):
            self.assertEqual(self.db.con.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 0)

    def test_deleting_a_category_keeps_the_plant(self):
        self.full_day(DAY)
        self.view(DAY, seen_on=NEXT)
        self.db.delete_category(self.named("Work"))
        plant = self.view(DAY, seen_on=NEXT)
        self.assertEqual((plant["stage"], plant["category"]["slot"]), (3, None))


class SwapTest(QuestCase):
    def swap(self, kind):
        return quests.swap(self.db, kind, at(DAY, 20))

    def test_one_a_day(self):
        self.use(DAY, 9, 1)
        self.assertTrue(self.quest("break")["swap"])
        self.assertTrue(self.swap("focus"))
        quest = self.quest("focus")
        self.assertEqual((quest["count"], quest["seconds"]), (2, 15 * MINUTE))
        self.assertFalse(any(q["swap"] for q in self.view()["quests"]))
        self.assertFalse(self.swap("break"))

    def test_not_once_it_is_done(self):
        self.use(DAY, 9, 1)
        self.session(DAY, 9, 25)
        self.assertFalse(self.swap("focus"))

    def test_balance_changes_to_all_distracting_time(self):
        for back in (1, 2, 3):
            self.use(DAY - timedelta(days=back), 9, 2, "steam.exe")
            self.use(DAY - timedelta(days=back), 12, 1, "vlc.exe")
        self.assertTrue(self.swap("balance"))
        quest = self.quest("balance")
        self.assertEqual((quest["category"], quest["seconds"]), (None, 3 * 3600))


class MusicCategoryTest(Base):
    def categories(self, db):
        rows = db.con.execute(
            "SELECT a.exe, c.name FROM app a LEFT JOIN category c ON c.id=a.category_id"
            " UNION ALL SELECT s.host, c.name FROM site s LEFT JOIN category c ON c.id=s.category_id"
        )
        return dict(tuple(r) for r in rows)

    def test_a_new_database(self):
        for exe in ("spotify.exe", "tidal.exe", "vlc.exe"):
            self.db.app_id(exe)
        found = self.categories(self.db)
        self.assertEqual(
            [found[n] for n in ("spotify.exe", "tidal.exe", "vlc.exe", "open.spotify.com",
                                "music.youtube.com", "youtube.com", "soundcloud.com")],
            ["Music", "Music", "Video", "Music", "Music", "Video", "Creative"],
        )
        music = next(c for c in self.db.categories() if c["name"] == "Music")
        self.assertEqual((music["rating"], music["slot"]), ("neutral", 8))

    def upgrade(self, *statements):
        folder = self.folder + "/old"
        with mock.patch.object(db_module, "MIGRATIONS", db_module.MIGRATIONS[:5]), \
                mock.patch.object(defaults, "MUSIC", set()):
            Database(folder).close()
        con = sqlite3.connect(folder + "/screentime.db")
        for statement in statements:
            con.execute(statement)
        con.commit()
        con.close()
        db = Database(folder)
        self.addCleanup(db.close)
        return db

    def test_an_upgrade_moves_only_what_was_not_sorted_by_hand(self):
        db = self.upgrade(
            "INSERT INTO app (exe, name, category_id) VALUES ('spotify.exe', 'Spotify', 6)",
            "INSERT INTO app (exe, name, category_id) VALUES ('tidal.exe', 'Tidal', 1)",
            "INSERT INTO category (name, rating, slot) VALUES ('Mine', 'neutral', 8)",
            "UPDATE site SET category_id=1 WHERE host='open.spotify.com'",
        )
        found = self.categories(db)
        self.assertEqual([found[n] for n in ("spotify.exe", "tidal.exe", "open.spotify.com", "music.youtube.com")],
                         ["Music", "Work", "Work", "Music"])
        self.assertIsNone(next(c for c in db.categories() if c["name"] == "Music")["slot"])

    def test_an_upgrade_with_a_music_category_changes_nothing(self):
        db = self.upgrade(
            "INSERT INTO category (name, rating) VALUES ('music', 'productive')",
            "INSERT INTO app (exe, name, category_id) VALUES ('spotify.exe', 'Spotify', 6)",
        )
        self.assertEqual(self.categories(db)["spotify.exe"], "Video & music")
        self.assertIsNone(self.categories(db).get("deezer.exe"))


class QuestApiTest(DashboardCase):
    def post(self, path, **body):
        return self.ask("POST", path, json.dumps(body), origin=self.origin)[:2]

    def setUp(self):
        super().setUp()
        start, _ = self.db.day_bounds(self.db.day_of())
        self.db.save([Segment(start - 7200, start, "active", "code.exe", "input")], [], start)

    def test_views(self):
        day = self.ask("GET", "/api/day")[1]
        self.assertEqual([q["kind"] for q in day["garden"]["quests"]], ["focus", "break", "balance"])
        yesterday = date.fromisoformat(day["today"]) - timedelta(days=1)
        garden = self.ask("GET", f"/api/garden?date={yesterday}")[1]
        self.assertEqual([p["day"] for p in garden["plants"]], [yesterday.isoformat()])

    def test_turning_it_off_keeps_the_garden(self):
        self.ask("GET", "/api/garden")
        self.assertFalse(self.post("/api/quests", on=False)[1]["quests"])
        self.assertIsNone(self.ask("GET", "/api/day")[1]["garden"])
        self.assertFalse(self.ask("GET", "/api/garden")[1]["on"])
        self.assertEqual(self.post("/api/quests/swap", kind="focus")[0], 400)
        self.assertEqual(self.db.con.execute("SELECT count(*) FROM plant").fetchone()[0], 1)

    def test_swap(self):
        self.assertEqual(self.post("/api/quests/swap", kind="focus")[0], 200)
        self.assertEqual(self.post("/api/quests/swap", kind="break")[0], 400)

    def test_bad_requests(self):
        for path, body in (("/api/quests", {}), ("/api/quests", {"on": 1}), ("/api/quests/swap", {}),
                           ("/api/quests/swap", {"kind": ["focus"]}), ("/api/quests/swap", {"kind": "x"})):
            self.assertEqual(self.post(path, **body)[0], 400, (path, body))
            other = self.ask("POST", path, json.dumps(body), origin="https://evil.example")
            self.assertEqual(other[0], 403)


if __name__ == "__main__":
    unittest.main()
