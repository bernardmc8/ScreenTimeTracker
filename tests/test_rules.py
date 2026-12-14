import random
import unittest

from screentime.rules import Engine, Sample

HOUR = 3600


class Simulation:
    """Feeds the engine one sample a second and keeps what it would have stored."""

    def __init__(self, **options):
        self.engine = Engine(**options)
        self.t = 1_000_000.0
        self.origin = self.t
        self.last_input = self.t
        self.stored = []

    def run(self, seconds, app="a.exe", typing=False, step=1, **signals):
        for _ in range(int(seconds / step)):
            self.t += step
            if typing:
                self.last_input = self.t
            self.feed(app=app, **signals)

    def feed(self, **fields):
        self.engine.step(Sample(t=self.t, idle=self.t - self.last_input, **fields))
        changed, deleted = self.engine.take_changes()
        for seg in deleted:
            if seg in self.stored:
                self.stored.remove(seg)
        for seg in changed:
            if seg not in self.stored:
                self.stored.append(seg)

    def total(self, state="active", app=None):
        return sum(
            s.end - s.start for s in self.stored
            if s.state == state and (app is None or s.app == app)
        )

    def states(self):
        return [s.state for s in sorted(self.stored, key=lambda s: (s.start, s.end))]


class RulesTest(unittest.TestCase):
    def near(self, value, expected, within=2):
        self.assertAlmostEqual(value, expected, delta=within)

    def test_time_goes_to_the_front_app(self):
        sim = Simulation()
        sim.run(60, "a.exe", typing=True)
        sim.run(120, "b.exe", typing=True)
        self.near(sim.total(app="a.exe"), 60)
        self.near(sim.total(app="b.exe"), 120)

    def test_reading_for_less_than_the_idle_time_counts(self):
        sim = Simulation()
        sim.run(60, typing=True)
        sim.run(290)
        sim.run(10, typing=True)
        self.near(sim.total(), 360)
        self.assertEqual(sim.total("away"), 0)

    def test_idle_time_is_removed_back_to_the_last_input(self):
        sim = Simulation()
        sim.run(60, typing=True)
        sim.run(600)
        sim.run(60, typing=True)
        self.near(sim.total(), 120)
        self.near(sim.total("away"), 600)

    def test_app_changes_while_away_are_removed(self):
        sim = Simulation()
        sim.run(60, "a.exe", typing=True)
        sim.run(100, "a.exe")
        sim.run(100, "popup.exe")
        sim.run(400, "a.exe")
        self.near(sim.total(), 60)
        self.assertEqual(sim.total(app="popup.exe"), 0)
        self.near(sim.total("away"), 600)

    def test_film_counts_until_the_sound_ends(self):
        sim = Simulation()
        sim.run(60, typing=True)
        sim.run(2 * HOUR, sound=True)
        sim.run(1200)
        self.near(sim.total(), 60 + 2 * HOUR)
        self.near(sim.total("away"), 1200)

    def test_quiet_scenes_do_not_interrupt_a_film(self):
        sim = Simulation()
        sim.run(60, typing=True)
        for _ in range(6):
            sim.run(400, sound=True)
            sim.run(200)
        self.assertEqual(sim.total("away"), 0)

    def test_chimes_do_not_count_as_activity(self):
        sim = Simulation()
        sim.run(60, typing=True)
        for _ in range(10):
            sim.run(5, sound=True)
            sim.run(100)
        self.near(sim.total(), 60)

    def test_gaps_between_words_still_count_as_sound(self):
        sim = Simulation()
        sim.run(60, typing=True)
        for _ in range(300):
            sim.run(2, sound=True)
            sim.run(2)
        self.near(sim.total(), 60 + 1200, within=5)

    def test_call_counts_until_the_microphone_is_released(self):
        sim = Simulation()
        sim.run(60, typing=True)
        sim.run(HOUR, mic=True)
        sim.run(900)
        self.near(sim.total(), 60 + HOUR)
        self.assertIn("microphone", {s.via for s in sim.stored})

    def test_three_hour_cap(self):
        for signal in ("sound", "mic", "never_idle"):
            with self.subTest(signal):
                sim = Simulation()
                sim.run(60, typing=True)
                sim.run(5 * HOUR, **{signal: True})
                self.near(sim.total(), 60 + 3 * HOUR)
                self.near(sim.total("away"), 2 * HOUR)

    def test_never_idle_counts_without_any_signal(self):
        sim = Simulation()
        sim.run(60, typing=True)
        sim.run(2 * HOUR, never_idle=True)
        self.near(sim.total(), 60 + 2 * HOUR)

    def test_lock_is_a_gap_even_during_sound(self):
        sim = Simulation()
        sim.run(60, typing=True)
        sim.run(600, locked=True, sound=True, never_idle=True)
        sim.run(60, typing=True)
        self.near(sim.total(), 120)
        self.near(sim.total("locked"), 600)

    def test_automatic_lock_removes_the_wait_before_it(self):
        sim = Simulation()
        sim.run(60, typing=True)
        sim.run(180)
        sim.run(600, locked=True)
        self.near(sim.total(), 60)
        self.near(sim.total("locked"), 780)

    def test_sleep_is_a_gap(self):
        sim = Simulation()
        sim.run(60, typing=True)
        sim.t += 8 * HOUR
        sim.last_input = sim.t
        sim.feed(app="a.exe", slept=8 * HOUR)
        sim.run(60, typing=True)
        self.near(sim.total(), 120)
        self.near(sim.total("locked"), 8 * HOUR)

    def test_sleep_after_being_away_keeps_both_gaps(self):
        sim = Simulation()
        sim.run(60, typing=True)
        sim.run(900)
        sim.t += HOUR
        sim.last_input = sim.t
        sim.feed(app="a.exe", slept=HOUR)
        self.near(sim.total("away"), 900)
        self.near(sim.total("locked"), HOUR)

    def test_short_stall_counts_and_long_stall_does_not(self):
        sim = Simulation()
        sim.run(60, typing=True)
        sim.t += 30
        sim.last_input = sim.t
        sim.feed(app="a.exe")
        self.near(sim.total(), 90)
        sim.t += 600
        sim.last_input = sim.t
        sim.feed(app="a.exe")
        self.near(sim.total(), 90)
        self.near(sim.total("not_running"), 600)

    def test_pause(self):
        sim = Simulation()
        sim.run(60, typing=True)
        sim.run(1000, typing=True, paused=True)
        sim.run(60, typing=True)
        self.near(sim.total(), 120)
        self.near(sim.total("paused"), 1000)

    def test_idle_after_a_pause_does_not_cut_into_the_pause(self):
        sim = Simulation()
        sim.run(60, typing=True)
        sim.run(100, paused=True)
        sim.run(600)
        self.near(sim.total(), 60)
        self.near(sim.total("paused"), 100)
        self.near(sim.total("away"), 600)

    def test_excluded_app_leaves_no_name(self):
        sim = Simulation()
        sim.run(60, typing=True)
        sim.run(300, "secret.exe", typing=True, excluded=True)
        self.near(sim.total("excluded"), 300)
        self.assertNotIn("secret.exe", {s.app for s in sim.stored})

    def test_clock_set_back_keeps_both_durations(self):
        sim = Simulation()
        sim.run(600, typing=True)
        sim.t -= HOUR
        sim.last_input = sim.t
        sim.feed(app="a.exe", clock_changed=True)
        sim.run(600, typing=True)
        self.near(sim.total(), 1200)

    def test_idle_limit_is_exact(self):
        sim = Simulation()
        sim.run(60, typing=True)
        sim.run(299)
        self.assertEqual(sim.total("away"), 0)
        sim.run(1)
        self.assertEqual(sim.total("away"), 300)

    def test_locking_right_after_typing_leaves_no_hole(self):
        sim = Simulation()
        sim.run(10, typing=True)
        sim.run(1, typing=True, locked=True)
        sim.run(10, locked=True)
        active, locked = sim.stored
        self.assertEqual(active.end, locked.start)

    def test_leaving_a_never_idle_app_keeps_its_time(self):
        sim = Simulation()
        sim.run(60, "game.exe", typing=True)
        sim.run(1800, "game.exe", never_idle=True)
        sim.run(600, "b.exe")
        self.near(sim.total(app="game.exe"), 1860)
        self.assertLess(sim.total(app="b.exe"), 2)
        self.near(sim.total("away"), 600)

    def test_sound_from_two_apps_is_not_added_together(self):
        sim = Simulation()
        sim.run(60, typing=True)
        for _ in range(50):
            sim.run(7, "a.exe", sound=True)
            sim.run(7, "b.exe", sound=True)
        self.near(sim.total(), 60)

    def test_input_after_the_cap_starts_counting_again(self):
        sim = Simulation()
        sim.run(60, typing=True)
        sim.run(4 * HOUR, sound=True)
        sim.run(60, typing=True)
        self.near(sim.total(), 120 + 3 * HOUR)

    def test_starting_while_away(self):
        sim = Simulation()
        sim.last_input -= HOUR
        sim.run(60)
        self.assertEqual(sim.states(), ["away"])

    def test_random_use_never_overlaps_or_leaves_holes(self):
        for seed in range(150):
            rng = random.Random(seed)
            sim = Simulation(idle_seconds=60, cap_seconds=600)
            sim.run(5, typing=True)
            start = sim.origin + 1
            for _ in range(60):
                if rng.random() < 0.1:
                    nap = rng.choice([5, 300])
                    sim.t += nap
                    sim.feed(app="a.exe", slept=rng.choice([0, nap]))
                sim.run(
                    rng.choice([1, 5, 40, 90, 700]), rng.choice(["a.exe", "b.exe", "c.exe"]),
                    typing=rng.random() < 0.4, sound=rng.random() < 0.3,
                    mic=rng.random() < 0.1, locked=rng.random() < 0.1,
                    paused=rng.random() < 0.1, excluded=rng.random() < 0.1,
                    never_idle=rng.random() < 0.1,
                )
            segments = sorted(sim.stored, key=lambda s: (s.start, s.end))
            self.assertEqual(segments[0].start, start, f"seed {seed}")
            self.assertEqual(segments[-1].end, sim.t, f"seed {seed}")
            for before, after in zip(segments, segments[1:]):
                self.assertEqual(before.end, after.start, f"seed {seed}")


if __name__ == "__main__":
    unittest.main()
