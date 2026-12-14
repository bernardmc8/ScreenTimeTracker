"""The time rules: turns once-a-second samples into segments of time.

This module never touches Windows, the clock or the database, so every rule can
be tested with made-up samples.

Segments never overlap. Each is either in use ("active", "excluded") or a gap
("away", "locked", "paused", "not_running"). Time after the last sign of activity
is provisional: it is cut off again if the user turns out to have been away.
"""

from dataclasses import dataclass

ACTIVE = "active"
EXCLUDED = "excluded"  # in use, but the app's name is not recorded
AWAY = "away"
LOCKED = "locked"  # locked or asleep
PAUSED = "paused"
NOT_RUNNING = "not_running"
IN_USE = (ACTIVE, EXCLUDED)

SOUND_MIN_SECONDS = 10  # shorter sounds are notification chimes
SOUND_DIP_SECONDS = 3  # pauses between words do not restart the 10 seconds
SLEEP_MIN_SECONDS = 2
STALL_SECONDS = 60  # no samples for this long without sleep = not running


@dataclass
class Sample:
    t: float  # UTC seconds
    app: str = ""
    site: str | None = None  # the website, when app is a browser
    idle: float = 0.0  # seconds since keyboard or mouse input
    sound: bool = False  # the front app is playing sound
    mic: bool = False  # an app that is not ignored is using the microphone
    locked: bool = False
    paused: bool = False
    excluded: bool = False
    never_idle: bool = False
    slept: float = 0.0  # seconds asleep since the previous sample
    clock_changed: bool = False


@dataclass(eq=False)
class Segment:
    start: float
    end: float
    state: str
    app: str | None = None
    via: str | None = None  # input, sound, microphone or never_idle
    site: str | None = None
    id: int | None = None  # set once stored

    @property
    def key(self):
        return (self.state, self.app, self.via, self.site)


class Engine:
    def __init__(self, idle_seconds=300, cap_seconds=3 * 3600):
        self.idle_seconds = idle_seconds
        self.cap_seconds = cap_seconds
        self.current: Segment | None = None
        self.confirmed = 0.0  # in-use time after this moment is provisional
        self.changed: list[Segment] = []
        self.deleted: list[Segment] = []
        self._tail: list[Segment] = []  # segments that may still be cut
        self._t: float | None = None
        self._floor = 0.0  # cuts never reach back past this moment
        self._reset_activity()

    def _reset_activity(self):
        self._last_input = self._last_sound = float("-inf")
        self._last_mic = self._last_never_idle = float("-inf")
        self._sound_start = self._sound_heard = float("-inf")
        self._sound_app = None

    def step(self, s: Sample):
        if self._t is None or s.clock_changed:
            self._reset_activity()
            self.current = None
            self._tail = []
            self._floor = s.t
        elif s.slept >= SLEEP_MIN_SECONDS:
            self._interrupt(LOCKED, s.t)
        elif s.t - self._t > STALL_SECONDS:
            self._interrupt(NOT_RUNNING, s.t)

        last_activity = self._last_activity(s)
        self.confirmed = max(last_activity, self._floor)

        if s.paused:
            key = (PAUSED,)
        elif s.locked:
            key = (LOCKED,)
        elif s.t - last_activity >= self.idle_seconds:
            key = (AWAY,)
        elif s.excluded:
            key = (EXCLUDED,)
        else:
            key = (ACTIVE, s.app, self._via(s), s.site)
        key += (None,) * (4 - len(key))

        cur = self.current
        if cur and cur.key == key:
            cur.end = s.t
            self._touch(cur)
        else:
            start = s.t
            if cur:
                cur.end = s.t
                self._touch(cur)
                if cur.state in IN_USE and key[0] in (AWAY, LOCKED):
                    start = min(self.confirmed, s.t)
                    self._cut(start)
                if cur.state not in IN_USE:
                    self._floor = self.confirmed = s.t
            self._open(Segment(start, s.t, *key))
        self._tail = [x for x in self._tail if x is self.current or x.end > self.confirmed]
        self._t = s.t

    def forget(self):
        """Start afresh at the next sample, because what was recorded has been deleted."""
        self._t = None
        self.changed, self.deleted = [], []

    def take_changes(self):
        """Segments to save and to delete since the last call."""
        changed, deleted = self.changed, self.deleted
        self.changed, self.deleted = [], []
        return changed, deleted

    def _last_activity(self, s):
        self._last_input = max(self._last_input, s.t - s.idle)
        if s.sound:
            if s.app != self._sound_app or s.t - self._sound_heard > SOUND_DIP_SECONDS:
                self._sound_start = s.t
            self._sound_app, self._sound_heard = s.app, s.t
            if s.t - self._sound_start >= SOUND_MIN_SECONDS:
                self._last_sound = s.t
        if s.mic:
            self._last_mic = s.t
        if s.never_idle:
            self._last_never_idle = s.t
        latest = max(
            self._last_input, self._last_sound, self._last_mic, self._last_never_idle
        )
        return min(latest, self._last_input + self.cap_seconds)

    def _via(self, s):
        if s.t - self._last_input < self.idle_seconds:
            return "input"
        if s.t - self._last_sound < self.idle_seconds:
            return "sound"
        if s.t - self._last_mic < self.idle_seconds:
            return "microphone"
        return "never_idle"

    def _interrupt(self, reason, t):
        """Record the time since the previous sample, when nothing was watching."""
        cur = self.current
        if cur.state in (reason, PAUSED):
            cur.end = t
            self._touch(cur)
        else:
            start = self._t
            if cur.state in IN_USE:
                start = min(self.confirmed, self._t)
                self._cut(start)
            self._open(Segment(start, t, reason))
        self._floor = t

    def _cut(self, at):
        for seg in self._tail:
            if seg.start >= at:
                if seg in self.changed:
                    self.changed.remove(seg)
                self.deleted.append(seg)
            elif seg.end > at:
                seg.end = at
                self._touch(seg)
        self._tail = [x for x in self._tail if x.start < at]

    def _open(self, seg):
        self.current = seg
        self._tail.append(seg)
        self._touch(seg)

    def _touch(self, seg):
        if seg not in self.changed:
            self.changed.append(seg)
