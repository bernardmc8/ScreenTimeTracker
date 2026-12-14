"""Runs the real tracker for about a minute on a temporary database.

Checks pause, a second copy, a forced crash, recovery and sound detection. It does
not take over the screen. Run with: python -m tests.live_check
"""

import math
import struct
import subprocess
import sys
import tempfile
import time
import wave
import winsound
from pathlib import Path

from screentime import winapi
from screentime.db import Database

ROOT = Path(__file__).resolve().parent.parent
failures = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)
    if not ok:
        failures.append(name)


def command(folder, *args):
    return [sys.executable, "-m", "screentime", "--data", folder, *args]


def start(folder):
    process = subprocess.Popen(command(folder, "run"), cwd=ROOT, stdout=subprocess.PIPE, text=True)
    process.stdout.readline()
    return process


def quiet_tone(path, seconds=4, amplitude=0.004):
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(44100)
        samples = (int(32767 * amplitude * math.sin(i / 16)) for i in range(44100 * seconds))
        f.writeframes(b"".join(struct.pack("<h", s) for s in samples))


def main():
    winapi.init_com()
    with tempfile.TemporaryDirectory() as folder:
        tone = Path(folder) / "tone.wav"
        quiet_tone(tone)
        me = Path(winapi.process_path(subprocess.os.getpid())).name.lower()
        before = me in winapi.playing_apps()
        winsound.PlaySound(str(tone), winsound.SND_FILENAME | winsound.SND_ASYNC)
        time.sleep(1.5)
        during = me in winapi.playing_apps()
        winsound.PlaySound(None, 0)
        check("sound is matched to the program playing it", during and not before)

        data = str(Path(folder) / "data")
        first = start(data)
        time.sleep(12)
        second = subprocess.run(command(data, "run"), cwd=ROOT, capture_output=True, text=True)
        check("a second copy refuses to start", second.returncode != 0, second.stderr.strip())
        subprocess.run(command(data, "pause"), cwd=ROOT, stdout=subprocess.DEVNULL)
        paused_at = time.time()
        time.sleep(12)
        subprocess.run(command(data, "resume"), cwd=ROOT, stdout=subprocess.DEVNULL)
        paused_for = time.time() - paused_at
        time.sleep(12)
        first.kill()
        first.wait()
        crashed_at = time.time()
        time.sleep(8)
        third = start(data)
        restarted_at = time.time()
        time.sleep(4)
        third.kill()
        third.wait()

        db = Database(data)
        rows = db.segments(0, 1e12)
        for r in rows:
            print(f"      {r['end'] - r['start']:6.1f}s  {r['state']:<12} {r['name'] or ''}")
        paused = sum(r["end"] - r["start"] for r in rows if r["state"] == "paused")
        check("pause is recorded", abs(paused - paused_for) < 3, f"{paused:.1f}s of {paused_for:.1f}s")
        down = [r for r in rows if r["state"] == "not_running"]
        check("the crash leaves one gap", len(down) == 1)
        if down:
            idle_allowance = winapi.idle_seconds()
            check("the gap starts within 11s of the last activity before the crash",
                  -11 - idle_allowance <= down[0]["start"] - crashed_at <= 1,
                  f"{down[0]['start'] - crashed_at:.1f}s")
            check("the gap ends at the restart", abs(down[0]["end"] - restarted_at) < 2)
        holes = [b["start"] - a["end"] for a, b in zip(rows, rows[1:])]
        check("no holes or overlaps", all(abs(h) < 1.5 for h in holes),
              f"largest {max(map(abs, holes), default=0):.2f}s")
        check("a daily backup was made", any((Path(data) / "backups").glob("day-*.db")))
        problems = (Path(data) / "tracker.log").read_text(encoding="utf-8")
        check("nothing was logged as a problem", not problems, problems[:500])
        db.close()
    sys.exit(bool(failures))


if __name__ == "__main__":
    main()
