# Screen Time Tracker

Records which app or website is in front of you on this PC and shows where the time went.
Everything stays on this PC. It needs Windows and Python 3.11 or newer, and nothing else.

## Start

1. Double-click **Screen Time Tracker** in this folder. A clock icon appears in the system tray.
2. Click the icon to open the dashboard.
3. Right-click the icon and turn on **Start at login** if you want it to run every day.

To record websites, load the browser extension once in Chrome and Edge. The steps are on the
Today page under Websites. Without it, websites count as plain browser time. Private windows
never report a site.

Keep this folder where it is. If you move it, turn Start at login off and on again, make a new
shortcut, and load the extension again.

## What counts

- Time goes to the window in front, and only while you are active.
- Activity is keyboard or mouse input, at least 10 seconds of sound from the app in front, or
  microphone use.
- After 5 minutes without activity, counting ends at the last activity. You can change the
  5 minutes in Settings.
- Counting always stops after 3 hours without keyboard or mouse input.
- A website is part of its browser's time, so no minute counts twice.

If a controller game or music software is undercounted, turn on **Never idle** for it in Settings.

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
| `python -m unittest discover -s tests -t .` | Unit tests, about 35 seconds |
| `python -m tests.live_check` | Runs the real tracker for about a minute on temporary data |
| `python -m tests.timed_test` | Compares the tracker with a stopwatch for 10 minutes. It takes over the screen and locks the PC. |

## Code

| File in `screentime` | Does |
| --- | --- |
| `rules.py` | Decides what counts. It never touches Windows or the database. |
| `tracker.py` | Reads Windows once a second and saves what the rules decide |
| `winapi.py` | Calls to Windows |
| `sites.py` | Matches extension reports to the window in front |
| `db.py` | Database, upgrades, backups and deletion |
| `defaults.py` | Starting categories and how common apps and sites are sorted |
| `report.py` | Totals for every page and command |
| `alerts.py` | Decides which notifications are due |
| `web.py`, `static` | Dashboard server and pages |
| `app.py`, `tray.py`, `startup.py` | Background app, tray icon and start at login |

The browser extension is in `extension`.
