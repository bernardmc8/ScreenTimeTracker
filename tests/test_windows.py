"""Windows that are open next to the active one, and sound from any program."""

import random
import tempfile
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

from screentime import sites as sites_module
from screentime.db import Database
from screentime.report import export, open_windows
from screentime.rules import Hearing, Open, Segment
from screentime.sites import SiteReports, Tab
from screentime.winapi import uncovered, visible_windows
from tests.test_rules import Simulation
from tests.test_tracker import TrackerCase

DAY = date(2026, 12, 13)
NINE = datetime(2026, 12, 13, 9).timestamp()


def screen(app, site=None, playing=False):
    return Open(app, site, "screen", playing)


class VisibleTest(unittest.TestCase):
    ONE, TWO = (0, 0, 1000, 1000), (1000, -200, 3000, 1000)

    def visible(self, *rects):
        return uncovered(list(enumerate(rects)), [self.ONE, self.TWO])

    def test_a_window_on_each_display(self):
        self.assertEqual(self.visible(self.ONE, self.TWO), [0, 1])

    def test_a_covered_window_is_not_visible(self):
        self.assertEqual(self.visible(self.ONE, (100, 100, 900, 900)), [0])

    def test_a_third_must_be_visible(self):
        self.assertEqual(self.visible((0, 0, 600, 1000), self.ONE), [0, 1])
        self.assertEqual(self.visible((0, 0, 700, 1000), self.ONE), [0])

    def test_several_windows_can_cover_one_together(self):
        halves = (0, 0, 500, 1000), (500, 0, 1000, 1000)
        self.assertEqual(self.visible(*halves, self.ONE), [0, 1])

    def test_overlapping_covers_are_not_counted_twice(self):
        # Together they cover 60%, although their sizes add up to 100%.
        self.assertEqual(self.visible((0, 0, 500, 1000), (100, 0, 600, 1000), self.ONE), [0, 2])

    def test_a_window_off_the_displays_is_not_visible(self):
        self.assertEqual(self.visible((20000, 20000, 20014, 20014), (-900, 0, 100, 1000)), [])

    def test_a_window_across_both_displays(self):
        self.assertEqual(self.visible((500, 0, 1500, 1000)), [0])

    def test_matches_counting_the_pixels(self):
        rng = random.Random(1)
        for _ in range(200):
            rects = []
            for _ in range(rng.randint(1, 5)):
                x, y = rng.randint(-5, 20), rng.randint(-5, 10)
                rects.append((x, y, x + rng.randint(1, 15), y + rng.randint(1, 12)))
            screens = [(0, 0, 12, 10), (12, -3, 25, 10)]
            expected, taken = [], set()
            for index, (a, b, c, d) in enumerate(rects):
                pixels = {(x, y) for x in range(a, c) for y in range(b, d)}
                seen = {
                    (x, y) for x, y in pixels - taken
                    if any(s[0] <= x < s[2] and s[1] <= y < s[3] for s in screens)
                }
                if seen and len(seen) >= len(pixels) / 3:
                    expected.append(index)
                taken |= pixels
            self.assertEqual(uncovered(list(enumerate(rects)), screens), expected, rects)

    def test_the_real_windows_can_be_read(self):
        self.assertIsInstance(visible_windows(), list)


class HearingTest(unittest.TestCase):
    def heard(self, *seconds_and_sound):
        hearing, t, result = Hearing(), 1000, []
        for seconds, sound in seconds_and_sound:
            for _ in range(seconds):
                t += 1
                result.append("x" in hearing.update(t, {"x"} if sound else set()))
        return result

    def test_chimes_do_not_count(self):
        self.assertFalse(any(self.heard((5, True), (30, False), (5, True), (30, False))))

    def test_music_counts_through_a_short_silence(self):
        result = self.heard((60, True), (8, False), (60, True))
        self.assertTrue(all(result[12:]))

    def test_it_ends_after_a_longer_silence(self):
        result = self.heard((60, True), (30, False), (5, True))
        self.assertFalse(any(result[75:]))


class OthersTest(unittest.TestCase):
    def open_time(self, sim, app, **fields):
        return sum(
            s.end - s.start for s in sim.stored
            if s.state == "open" and s.app == app and all(getattr(s, k) == v for k, v in fields.items())
        )

    def test_a_window_on_the_other_display_is_recorded_next_to_the_active_one(self):
        sim = Simulation()
        sim.run(60, "word.exe", typing=True, others=frozenset({screen("chrome.exe")}))
        self.assertAlmostEqual(sim.total(app="word.exe"), 60, delta=2)
        self.assertAlmostEqual(self.open_time(sim, "chrome.exe"), 60, delta=2)

    def test_changing_one_window_does_not_split_the_others(self):
        sim = Simulation()
        music = Open("spotify.exe", None, "hidden", True)
        for app in ("a.exe", "b.exe", "a.exe"):
            sim.run(30, app, typing=True, others=frozenset({music, screen(app + "2")}))
        self.assertEqual(sum(s.app == "spotify.exe" for s in sim.stored), 1)
        self.assertAlmostEqual(self.open_time(sim, "spotify.exe"), 90, delta=2)

    def test_nothing_is_recorded_while_away_locked_paused_or_excluded(self):
        others = frozenset({screen("chrome.exe")})
        sim = Simulation()
        sim.run(60, typing=True, others=others)
        sim.run(1000, others=others)
        self.assertAlmostEqual(self.open_time(sim, "chrome.exe"), 60, delta=2)
        for signal in ("locked", "paused", "excluded"):
            sim.run(60, typing=True, others=others, **{signal: True})
        self.assertAlmostEqual(self.open_time(sim, "chrome.exe"), 60, delta=2)

    def test_open_time_never_lies_outside_active_time(self):
        rng = random.Random(7)
        choices = [screen("x.exe"), screen("y.exe"), Open("m.exe", None, "hidden", True)]
        for _ in range(30):
            sim = Simulation()
            for _ in range(40):
                signals = {rng.choice(("locked", "paused", "excluded")): True} if rng.random() < .2 else {}
                sim.run(
                    rng.choice((5, 40, 200, 500)), rng.choice("abc"), typing=rng.random() < .5,
                    others=frozenset(rng.sample(choices, rng.randint(0, 3))), **signals,
                )
                if rng.random() < .2:
                    sleep = rng.choice((30, 500))
                    sim.t += sleep
                    sim.feed(app="a", slept=rng.choice((0, sleep)), others=frozenset(choices))
            active = [(s.start, s.end) for s in sim.stored if s.state == "active"]
            for s in (s for s in sim.stored if s.state == "open"):
                inside = sum(max(0, min(s.end, b) - max(s.start, a)) for a, b in active)
                self.assertAlmostEqual(inside, s.end - s.start, places=3)
            self.assertLess(len(sim.engine._tail), 600)


class MoreWindows(TrackerCase):
    """Windows by number: 1 is in front, and shown lists the visible ones."""

    def setUp(self):
        super().setUp()
        self.windows.apps = {1: "word.exe", 2: "chrome.exe", 3: "spotify.exe"}
        self.windows.shown = [1]
        self.windows.kept_on = False
        self.windows.front_app = lambda w: (self.windows.apps[w], rf"C:\apps\{self.windows.apps[w]}")
        self.sites, self.audible = {}, set()

    def make(self):
        tracker = super().make()
        tracker._sites = mock.Mock(
            current=lambda w, exe: self.sites.get(w), at=lambda w, exe: self.sites.get(w),
            audible=lambda: set(self.audible),
        )
        return tracker

    def settle(self, seconds=12, **signals):
        """The sample after the given signals have lasted for a while."""
        result = self.sample(**signals)
        for _ in range(seconds):
            self.windows.t += 1
            result = self.tracker.sample()
        return result


class TrackerWindowsTest(MoreWindows):
    def test_windows_on_screen(self):
        self.sites = {2: "a.com"}
        self.assertEqual(
            self.sample(shown=[1, 2]).others, {screen("chrome.exe"), screen("chrome.exe", "a.com")}
        )

    def test_two_windows_of_the_active_app(self):
        self.windows.apps[2] = "word.exe"
        self.assertEqual(self.sample(shown=[1, 2]).others, set())

    def test_another_window_of_the_active_browser_only_adds_its_site(self):
        self.windows.apps[1] = "chrome.exe"
        self.sites = {1: "a.com", 2: "b.com"}
        self.assertEqual(self.sample(shown=[1, 2]).others, {screen("chrome.exe", "b.com")})

    def test_minimized_music_player(self):
        others = self.settle(playing={"spotify.exe": 0.1}).others
        self.assertEqual(others, {Open("spotify.exe", None, "hidden", True)})

    def test_music_in_the_active_app(self):
        others = self.settle(window=3, shown=[3], playing={"spotify.exe": 0.1}).others
        self.assertEqual(others, {Open("spotify.exe", None, "front", True)})

    def test_music_in_a_background_tab(self):
        self.audible = {("chrome.exe", "open.spotify.com")}
        others = self.settle(playing={"chrome.exe": 0.1}).others
        self.assertEqual(others, {
            Open("chrome.exe", None, "hidden", True),
            Open("chrome.exe", "open.spotify.com", "hidden", True),
        })

    def test_visualisers_do_not_play_sound(self):
        self.assertEqual(self.settle(playing={"rainmeter.exe": 0.1}).others, set())

    def test_discord_only_plays_sound_during_a_call(self):
        self.windows.apps[2] = "discord.exe"
        music = {"shown": [1, 2], "playing": {"spotify.exe": 0.1, "discord.exe": 0.1}, "kept_on": True}
        sample = self.settle(idle=60, **music)
        self.assertEqual(sample.app, "word.exe")
        self.assertEqual(sample.others, {screen("discord.exe"), Open("spotify.exe", None, "hidden", True)})
        sample = self.settle(idle=0, mic={"discord.exe"}, **music)
        self.assertIn(screen("discord.exe", playing=True), sample.others)
        self.assertFalse(self.settle(idle=60, mic=set(), window=2, **music).sound)

    def test_excluded_apps_and_sites_leave_no_trace(self):
        self.db.set_app_flag("spotify.exe", "excluded", True)
        self.db.set_site_excluded("secret.com", True)
        self.sites = {2: "www2.secret.com"}
        self.audible = {("chrome.exe", "www2.secret.com")}
        sample = self.settle(
            shown=[1, 2, 3], playing={"spotify.exe": 0.1, "chrome.exe": 0.1}, kept_on=True, idle=100
        )
        self.assertEqual((sample.app, sample.others), ("word.exe", set()))

    def test_nothing_is_read_while_locked_or_paused(self):
        self.windows.visible_windows = mock.Mock(side_effect=AssertionError)
        self.assertEqual(self.sample(locked=True).others, set())
        self.db.set("paused_until", -1)
        self.assertEqual(self.sample(locked=False).others, set())

    def test_stored_in_full(self):
        typing = {"idle": 0}
        self.windows.shown = [1, 2]
        self.run_steps(*[typing] * 10, {"idle": 0, "shown": [1]}, *[typing] * 5)
        row, = self.db.alongside(0, 1e12)
        self.assertEqual(
            (row["name"], row["place"], row["playing"], round(row["end"] - row["start"])),
            ("CHROME", "screen", 0, 11),
        )


class VideoTest(MoreWindows):
    """Watching a video on one display while the window on the other is still in front."""

    def setUp(self):
        super().setUp()
        self.sites, self.audible = {2: "youtube.com"}, {("chrome.exe", "youtube.com")}
        self.video = {"shown": [1, 2], "playing": {"chrome.exe": 0.1}, "kept_on": True}

    def test_gets_the_time_once_input_stops(self):
        sample = self.settle(idle=10, **self.video)
        self.assertEqual((sample.app, sample.sound), ("word.exe", False))
        sample = self.settle(idle=60, **self.video)
        self.assertEqual((sample.app, sample.site, sample.sound), ("chrome.exe", "youtube.com", True))
        self.assertIn(screen("word.exe"), sample.others)
        self.assertNotIn("chrome.exe", {o.app for o in sample.others if o.place == "screen"})

    def test_counts_when_the_browser_does_not_say_which_tab_plays(self):
        self.audible = set()
        self.assertEqual(self.settle(idle=60, **self.video).site, "youtube.com")

    def test_a_silent_page_does_not_get_the_time_of_a_background_tab(self):
        self.sites, self.audible = {2: "a.com"}, {("chrome.exe", "open.spotify.com")}
        self.assertEqual(self.settle(idle=60, **self.video).app, "word.exe")

    def test_works_between_two_windows_of_one_browser(self):
        self.windows.apps[1] = "chrome.exe"
        self.sites[1] = "docs.google.com"
        self.assertEqual(self.settle(idle=60, **self.video).site, "youtube.com")

    def test_does_not_count_unless_it_is_a_video_on_screen(self):
        for change in ({"shown": [1]}, {"playing": {}}, {"kept_on": False}):
            self.assertEqual(self.settle(idle=60, **self.video | change).app, "word.exe", change)

    def test_music_does_not_keep_you_at_the_pc(self):
        self.sites, self.audible = {2: "music.youtube.com"}, {("chrome.exe", "music.youtube.com")}
        playing = {"chrome.exe": 0.1, "spotify.exe": 0.1}
        sample = self.settle(idle=60, shown=[1, 2, 3], playing=playing, kept_on=True)
        self.assertEqual((sample.app, sample.sound), ("word.exe", False))

    def test_the_active_app_keeps_the_time_if_it_is_in_use_without_input(self):
        game = {"playing": {"chrome.exe": 0.1, "word.exe": 0.1}}
        self.assertEqual(self.settle(idle=60, **self.video | game).app, "word.exe")
        self.assertEqual(self.settle(idle=60, mic={"zoom.exe"}, **self.video).app, "word.exe")
        self.windows.mic = set()
        self.db.set_app_flag("word.exe", "never_idle", True)
        self.assertEqual(self.settle(idle=60, **self.video).app, "word.exe")

    def test_twenty_minutes_of_video_are_kept(self):
        vars(self.windows).update(self.video)
        self.run_steps({"idle": 0}, *[{}] * 1200)
        seconds = {}
        for row in self.db.segments(0, 1e12):
            key = row["site"] or row["exe"] or row["state"]
            seconds[key] = seconds.get(key, 0) + row["end"] - row["start"]
        self.assertAlmostEqual(seconds["word.exe"], 60, delta=3)
        self.assertAlmostEqual(seconds["youtube.com"], 1140, delta=5)
        self.assertNotIn("away", seconds)


class TabsTest(unittest.TestCase):
    def setUp(self):
        self.now, self.front = 0, 1
        self.exes = {1: "chrome.exe", 2: "chrome.exe", 3: "chrome.exe", 4: "word.exe"}
        fake = mock.Mock(
            front_window=lambda: self.front, front_app=lambda window: (self.exes[window], None)
        )
        patch = mock.patch.object(sites_module, "winapi", fake)
        patch.start()
        self.addCleanup(patch.stop)
        self.reports = SiteReports(clock=lambda: self.now)
        self.tabs = [Tab(11, "a.com", True, False), Tab(12, "b.com", True, True),
                     Tab(12, "c.com", False, True)]

    def at(self, window):
        return self.reports.at(window, "chrome.exe")

    def test_a_window_is_known_after_it_was_in_front_once(self):
        self.reports.record("p", "chrome", "a.com", 11, self.tabs)
        self.assertEqual((self.at(1), self.at(2)), ("a.com", None))
        self.front = 2
        self.reports.record("p", "chrome", "b.com", 12, self.tabs)
        self.front = 4
        self.reports.record("p", "chrome", None, None, self.tabs)
        self.assertEqual((self.at(1), self.at(2)), ("a.com", "b.com"))

    def test_a_private_window_never_gets_a_site(self):
        self.reports.record("p", "chrome", "a.com", 11, self.tabs)
        self.front = 3
        self.reports.record("p", "chrome", None, None, self.tabs)
        self.assertIsNone(self.at(3))

    def test_a_report_that_arrives_too_late_teaches_nothing(self):
        self.front = 4
        self.reports.record("p", "chrome", "a.com", 11, self.tabs)
        self.assertEqual(self.reports._windows, {})

    def test_a_reused_window_belongs_to_the_newest_one(self):
        self.reports.record("p", "chrome", "a.com", 11, self.tabs)
        self.reports.record("p", "chrome", "b.com", 12, self.tabs)
        self.assertEqual(self.at(1), "b.com")

    def test_sound_comes_from_any_tab(self):
        self.reports.record("p", "chrome", None, None, self.tabs)
        self.assertEqual(self.reports.audible(), {("chrome.exe", "b.com"), ("chrome.exe", "c.com")})

    def test_old_reports_expire_but_windows_stay_known(self):
        self.reports.record("p", "chrome", "a.com", 11, self.tabs)
        self.now = 61
        self.assertEqual((self.at(1), self.reports.audible()), (None, set()))
        self.front = 4
        self.reports.record("p", "chrome", None, None, self.tabs)
        self.assertEqual(self.at(1), "a.com")


class OpenReportTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Database(folder.name)
        self.addCleanup(self.db.close)

    def save(self, *rows):
        """Rows: start and end in minutes, app, site, then place and playing if not active."""
        self.db.save([
            Segment(NINE + a * 60, NINE + b * 60, "open" if rest else "active", app,
                    None if rest else "input", site, *rest)
            for a, b, app, site, *rest in rows
        ], [], NINE + 1e6)

    def minutes(self, items, name="exe"):
        return {i[name]: (i.get("active", 0) / 60, i["seconds"] / 60) for i in items}

    def test_active_and_open_time(self):
        self.save(
            (0, 40, "word.exe", None), (40, 60, "chrome.exe", "a.com"),
            (0, 40, "chrome.exe", None, "screen", False), (0, 40, "chrome.exe", "a.com", "screen", False),
            (40, 60, "word.exe", None, "screen", False),
            (0, 60, "spotify.exe", None, "hidden", True),
        )
        data = open_windows(self.db, DAY)
        self.assertEqual(self.minutes(data["apps"]), {
            "word.exe": (40, 60), "chrome.exe": (20, 60), "spotify.exe": (0, 60),
        })
        self.assertEqual(self.minutes(data["sites"], "host"), {"a.com": (20, 60)})
        self.assertEqual(self.minutes(data["playing"], "name"), {"spotify.exe": (0, 60)})

    def test_sound_in_front_adds_no_open_time(self):
        self.save((0, 30, "game.exe", None), (0, 30, "game.exe", None, "front", True))
        data = open_windows(self.db, DAY)
        self.assertEqual(self.minutes(data["apps"]), {"game.exe": (30, 30)})
        self.assertEqual(self.minutes(data["playing"], "name"), {"game.exe": (0, 30)})

    def test_a_browsers_sound_goes_to_its_sites(self):
        self.save(
            (0, 30, "chrome.exe", None, "hidden", True), (0, 20, "chrome.exe", "a.com", "hidden", True),
            (0, 20, "msedge.exe", None, "hidden", True), (0, 20, "msedge.exe", "a.com", "hidden", True),
        )
        self.assertEqual(
            self.minutes(open_windows(self.db, DAY)["playing"], "name"),
            {"a.com": (0, 40), "chrome.exe": (0, 10)},
        )

    def test_export_marks_open_rows(self):
        self.save((0, 30, "word.exe", None), (5, 10, "spotify.exe", None, "hidden", True))
        head, *rows = export(self.db)
        rows = [dict(zip(head, row)) for row in rows]
        self.assertEqual([r["state"] for r in rows], ["active", "also: in background"])
        self.assertEqual([r["playing sound"] for r in rows], ["", "yes"])
        self.assertEqual({len(r) for r in export(self.db)}, {len(head)})

    def test_deleting_a_day_cuts_open_time_where_the_day_starts(self):
        self.save((-600, 1200, "word.exe", None), (-600, 1200, "spotify.exe", None, "hidden", True),
                  (0, 5, "chrome.exe", "only-seen.com", "screen", False))
        self.db.erase(DAY)
        start = datetime(2026, 12, 13, 4).timestamp()
        self.assertEqual(
            [(r["exe"], r["start"], r["end"]) for r in self.db.alongside(0, 1e12)],
            [("spotify.exe", NINE - 36000, start),
             ("spotify.exe", start + 86400, NINE + 72000)],
        )
        self.assertNotIn("only-seen.com", [s["host"] for s in self.db.con.execute("SELECT host FROM site")])
        self.assertEqual(open_windows(self.db, DAY), {"apps": [], "sites": [], "playing": []})
        self.assertTrue(open_windows(self.db, DAY - timedelta(days=1))["apps"])
        self.db.erase()
        self.assertEqual(self.db.alongside(0, 1e12), [])

    def test_a_crash_drops_open_time_that_was_not_confirmed(self):
        self.save((0, 30, "word.exe", None), (0, 30, "spotify.exe", None, "hidden", True),
                  (25, 30, "chrome.exe", None, "screen", False))
        self.db.set("confirmed", NINE + 20 * 60)
        self.db.drop_unconfirmed()
        row, = self.db.alongside(0, 1e12)
        self.assertEqual((row["exe"], row["end"]), ("spotify.exe", NINE + 20 * 60))


if __name__ == "__main__":
    unittest.main()
