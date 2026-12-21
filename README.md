# Screen Time Tracker

[![Tests](https://github.com/bernardmc8/ScreenTimeTracker/actions/workflows/tests.yml/badge.svg)](https://github.com/bernardmc8/ScreenTimeTracker/actions/workflows/tests.yml)

Records which app or website you use on this PC, what else is open on your displays, and what
plays sound. It shows where the time went.
Everything stays on this PC. It needs Windows and Python 3.11 or newer, and nothing else.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/today-dark.png">
  <img alt="Today: total, categories, limits, quests and the apps and websites used" src="docs/screenshots/today-light.png">
</picture>

## Screenshots

These show made-up demo data, not a real person's activity. The dashboard follows your system's light or dark setting, and these pictures follow your GitHub theme.

**Trends** shows a week or a month by category.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/trends-dark.png">
  <img alt="Trends: hours per day for a month, split by category" src="docs/screenshots/trends-light.png">
</picture>

**Timeline** shows the day hour by hour.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/timeline-dark.png">
  <img alt="Timeline: the day hour by hour, coloured by how each app or site is rated" src="docs/screenshots/timeline-light.png">
</picture>

**Focus** times a work session and shows how much of it was productive.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/focus-dark.png">
  <img alt="Focus: past sessions, each with the share of the time that was productive" src="docs/screenshots/focus-light.png">
</picture>

**Garden** grows one plant a day from the quests you finish.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/garden-dark.png">
  <img alt="Garden: a month of plants, one a day" src="docs/screenshots/garden-light.png">
</picture>

## Set up on a new PC

Needs Windows and Python 3.11 or newer. There is nothing to install: the app uses only Python's own
libraries, so there is no `.venv` and no `requirements.txt`.

1. Clone the repo, or download the zip from the [latest release](https://github.com/bernardmc8/ScreenTimeTracker/releases/latest)
   and unzip it where you want to keep it.
2. Double-click **`setup.bat`**. It looks for Python, makes the **Screen Time Tracker** shortcut for
   this PC and starts the tracker. The shortcut is not in git, because it holds paths that are only
   right on one PC. Running `setup.bat` again is safe. If it says Python was not found, install
   Python 3.11 or newer from python.org and tick "Add python.exe to PATH".

   To do it by hand, make the shortcut in PowerShell in this folder (or just run
   `pythonw -m screentime tray`):

   ```powershell
   $s = (New-Object -ComObject WScript.Shell).CreateShortcut("$PWD\Screen Time Tracker.lnk")
   $s.TargetPath = (Get-Command python).Source -replace 'python\.exe$', 'pythonw.exe'
   $s.Arguments = '-m screentime tray'
   $s.WorkingDirectory = $PWD.Path
   $s.Save()
   ```
3. Follow Start below. Load the browser extension on this PC too, in Chrome and Edge.
4. Check it with `python -m unittest discover -s tests -t .` (about 40 seconds).

Your recorded history stays on the PC that recorded it: the `data` folder is not in git, because it
is a private log of what you did on that PC. A second PC starts with its own empty history. To bring
the old history over, copy `data\screentime.db` by hand while the app is quit (see Your data).

## Working from two PCs

Git doesn't sync by itself, so follow this each time you switch PCs:

1. **Before you start:** `git pull`.
2. **When you finish:** `git add -A`, `git commit -m "what you did"`, then `git push`.
3. Don't edit on both PCs without pushing from the first one (your `data` folder isn't affected either way). If you do, `git pull` may ask you to
   merge; ask for help rather than guessing.

## Start

1. Double-click **Screen Time Tracker** in this folder. A clock icon appears in the system tray.
2. Click the icon to open the dashboard.
3. Right-click the icon and turn on **Start at login** if you want it to run every day.

To record websites, load the browser extension once in Chrome and Edge. The steps are on the
Today page under Websites. Without it, websites count as plain browser time. Private windows
never report a site.

Keep this folder where it is. If you move it, turn Start at login off and on again, make a new
shortcut, and load the extension again.

If Windows warns about `setup.bat` after a download, choose **More info**, then **Run anyway**. The
file is plain text, so you can open it in Notepad first.

## Uninstall

1. Right-click the tray icon and turn off **Start at login**, then choose **Quit**.
2. Remove the browser extension in Chrome and Edge (`chrome://extensions`, `edge://extensions`).
3. Delete the folder. If you want to keep your history, copy `data\screentime.db` somewhere first.

Nothing else was installed: the app writes nothing to the registry and keeps no files outside its
folder.

## What counts

- Your total, categories, ratings, limits, Trends and Timeline use active time: the window in
  front, and only while you are active.
- Activity is keyboard or mouse input, at least 10 seconds of sound from the app in front, or
  microphone use.
- After 5 minutes without activity, counting ends at the last activity. You can change the
  5 minutes in Settings.
- A day runs from 4 AM to 4 AM, so a late evening belongs to the day it began on. You can change
  the hour in Settings, and past days change with it.
- Counting always stops after 3 hours without keyboard or mouse input, even for sound, the microphone
  and Never idle apps. You can change the 3 hours in Settings.
- A website is part of its browser's time, so no minute of active time counts twice.
- If a video plays on screen and you do not touch the keyboard or mouse for a minute, the video
  gets the time, even if another window is in front. Music does not do this.

### All windows

Most screen-time trackers count only the window in front. This one also records what else was open
at the same time, so a video on your second display or music in the background is not lost. The Apps
and Websites lists on Today show it next to the active time. These times overlap, so they can add up
to more than your total. **Active only** hides them.

- A window is open when at least a third of it can be seen on any display.
- Anything that plays sound for at least 10 seconds counts too, also when it is minimized or in
  another tab. **Playing sound** lists it by itself, which shows how long you listened to music.
- Discord reports the whole PC's sound as its own, so its sound only counts during a call.
- Some programs open an audio channel without being heard, such as overlays and visualisers. The
  common ones (Rainmeter, Wallpaper Engine, NVIDIA Overlay, Overwolf, OBS and a few more) start with
  **Ignore sound** ticked. If another program shows up as playing when you hear nothing, tick
  **Ignore sound** for it in Settings. You can untick the ones that start ticked.
- This stops when you are away, so music in an empty room does not count.
- A browser window's website is known once that window has been in front with the extension on.

If a controller game or music software is undercounted, turn on **Never idle** for it in Settings.

### Quests and the garden

Today shows three small quests: a focus session, breaks, and keeping a distracting category under your
usual time. Each one you finish makes that day's plant grow, and the garden shows a month of plants.

- A plant never shrinks. A day with under 30 minutes of screen time leaves open ground.
- A break counts once you are back. The night does not count.
- The balance quest is decided when the day ends, so a plant can only flower the next day.
- You can swap one quest a day, until it is done.
- Music has no effect on quests. While something distracting plays on another display, a productive
  minute counts as 45 seconds. If a video gets the time because you stopped typing, half of it still
  counts as productive while work is on screen. All other pages and limits show the real times.

You can turn quests off in Settings, which keeps the garden.

## Your data

Everything is in the `data` folder:

| File | Contents |
| --- | --- |
| `screentime.db` | The database |
| `backups` | One copy a day for the last seven days, and one from before each upgrade |
| `tracker.log` | Problems, if there were any |

Window titles, page titles, full addresses and typed text are never stored. The database is not
encrypted. Settings has a CSV download and can delete one day or all history, including from the
backups.

To restore a backup, quit the app from the tray icon. In `data`, delete `screentime.db-wal` and
`screentime.db-shm` if they exist, then replace `screentime.db` with the backup.

## Commands

Run these in this folder. They are optional, because the dashboard covers most of them.

| Command | Does |
| --- | --- |
| `python -m screentime today` | Shows totals for today, or for a date such as `2026-12-14` |
| `python -m screentime gaps` | Lists uncounted time and the reason |
| `python -m screentime probe` | Shows live activity signals for a minute and stores nothing |
| `python -m screentime --help` | Lists every command |

`probe` is the quickest way to see why an app is counted or not.

## Tests

| Command | Does |
| --- | --- |
| `python -m unittest discover -s tests -t .` | Unit tests, about 40 seconds |
| `python -m tests.live_check` | Runs the real tracker for about a minute on temporary data |
| `python -m tests.timed_test` | Compares the tracker with a stopwatch for 10 minutes. It takes over the screen and locks the PC. |

## Code

| File in `screentime` | Does |
| --- | --- |
| `rules.py` | Decides what counts. It never touches Windows or the database. |
| `tracker.py` | Reads Windows once a second and saves what the rules decide |
| `winapi.py` | Calls to Windows |
| `sites.py` | Matches extension reports to the browser windows |
| `db.py` | Database, upgrades, backups and deletion |
| `defaults.py` | Starting categories and how common apps and sites are sorted |
| `report.py` | Totals for every page and command |
| `quests.py` | Daily quests, the softer times they use, and the garden |
| `alerts.py` | Decides which notifications are due |
| `web.py`, `static` | Dashboard server and pages |
| `app.py`, `tray.py`, `startup.py` | Background app, tray icon and start at login |

The browser extension is in `extension`.

## Releases

To publish a new version (maintainers): make sure the tests pass on `main`, then build the zip from the
committed files and attach it to a tagged release.

```
git archive --format=zip --prefix=ScreenTimeTracker/ -o ScreenTimeTracker-vX.Y.Z.zip HEAD
gh release create vX.Y.Z ScreenTimeTracker-vX.Y.Z.zip --title "Screen Time Tracker X.Y.Z" --generate-notes
```

`git archive` leaves out anything git ignores, so the zip never holds your data, database or logs.

## License

MIT. See `LICENSE`.
