"""Decides which Windows notifications are due."""

import time
from datetime import date

from .report import limits

LATE_SECONDS = 300  # a session that ended longer ago, such as while the PC was off, is old news


def length(minutes):
    hours, minutes = divmod(round(minutes), 60)
    parts = [f"{hours} h"] * bool(hours) + [f"{minutes} min"] * bool(minutes or not hours)
    return " ".join(parts)


def due(db, now=None):
    """(title, text) for each new alert. Each is returned once only."""
    now = time.time() if now is None else now
    today = date.fromtimestamp(now).isoformat()
    messages = []
    for limit in limits(db, now):
        used = limit["seconds"] / 60
        share = used / limit["minutes"]
        level = 100 if share >= 1 else 80 if share >= 0.8 else 0
        if not level or not db.mark_alert(limit["id"], limit["minutes"], today, level):
            continue
        if level == 100:
            messages.append((f"{limit['name']}: daily limit reached",
                             f"You have used {length(int(used))} today. "
                             f"Your limit is {length(limit['minutes'])}."))
        else:
            messages.append((f"{limit['name']}: 80% of your daily limit",
                             f"About {length(max(1, limit['minutes'] - int(used)))} left "
                             f"of {length(limit['minutes'])}."))
    for session in db.end_finished_focus(now):
        if now - session["end"] <= LATE_SECONDS:
            messages.append(("Focus session finished",
                             f"{session['task'] or 'Your session'}: "
                             f"{length(session['planned'] / 60)} done. "
                             "The Focus page shows how it went."))
    return messages
