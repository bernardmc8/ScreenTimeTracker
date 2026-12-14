"""The categories and sorting that a new database starts with. All of it can be changed."""

from fnmatch import fnmatchcase

PRODUCTIVE, NEUTRAL, DISTRACTING = RATINGS = ("productive", "neutral", "distracting")
COLORS = 8  # colour slots in the charts; categories without one are gray

# id, name, rating, colour slot
CATEGORIES = [
    (1, "Work", PRODUCTIVE, 1),
    (2, "Study", PRODUCTIVE, 2),
    (3, "Creative", PRODUCTIVE, 3),
    (4, "Communication", NEUTRAL, 4),
    (5, "Social", DISTRACTING, 5),
    (6, "Video & music", DISTRACTING, 6),
    (7, "Games", DISTRACTING, 7),
    (8, "Utilities", NEUTRAL, None),
]

# Program names by category; * matches anything.
APPS = {
    1: """code.exe|devenv.exe|pycharm64.exe|idea64.exe|webstorm64.exe|cursor.exe|sublime_text.exe
        |notepad++.exe|windowsterminal.exe|powershell.exe|pwsh.exe|cmd.exe|winword.exe|excel.exe
        |powerpnt.exe|notion.exe|claude.exe|figma.exe|postman.exe|githubdesktop.exe""",
    2: "onenote.exe|anki.exe|zotero.exe|obsidian.exe|acrobat.exe|acrord32.exe|sumatrapdf.exe",
    3: """ableton live*|fl.exe|fl64.exe|reaper.exe|audacity.exe|photoshop.exe|illustrator.exe
        |afterfx.exe|adobe premiere pro.exe|resolve.exe|blender.exe|krita.exe|gimp*.exe|obs64.exe
        |unity.exe|unrealeditor.exe|godot*.exe""",
    4: """outlook.exe|olk.exe|thunderbird.exe|ms-teams.exe|teams.exe|slack.exe|zoom.exe
        |whatsapp.exe|whatsapp.root.exe|telegram.exe|signal.exe|discord.exe""",
    6: "spotify.exe|vlc.exe|mpc-hc64.exe|mpv.exe|microsoft.media.player.exe|applemusic.exe",
    7: """steam.exe|steamwebhelper.exe|epicgameslauncher.exe|battle.net.exe|riotclientux.exe
        |leagueclientux.exe|league of legends.exe|valorant-win64-shipping.exe|cs2.exe|dota2.exe
        |deadlock.exe|project8.exe|javaw.exe|minecraft*.exe|robloxplayerbeta.exe
        |fortniteclient-win64-shipping.exe|gta5.exe|eldenring.exe|overwatch.exe|rocketleague.exe""",
    8: """explorer.exe|searchhost.exe|startmenuexperiencehost.exe|shellexperiencehost.exe
        |systemsettings.exe|taskmgr.exe|snippingtool.exe|calculatorapp.exe|notepad.exe
        |rainmeter.exe|7zfm.exe|winrar.exe""",
}

# A site covers its subdomains unless they are sorted on their own.
SITES = {
    1: """github.com gitlab.com stackoverflow.com docs.google.com drive.google.com
        sheets.google.com notion.so figma.com atlassian.net linear.app trello.com claude.ai
        chatgpt.com learn.microsoft.com developer.mozilla.org office.com""",
    2: """wikipedia.org coursera.org edx.org khanacademy.org udemy.com quizlet.com
        instructure.com scholar.google.com arxiv.org duolingo.com""",
    3: "canva.com soundcloud.com splice.com behance.net dribbble.com",
    4: """mail.google.com outlook.com outlook.live.com outlook.office.com calendar.google.com
        meet.google.com teams.microsoft.com slack.com zoom.us discord.com web.whatsapp.com
        web.telegram.org messenger.com""",
    5: """facebook.com instagram.com x.com twitter.com reddit.com tiktok.com linkedin.com
        pinterest.com tumblr.com threads.net threads.com bsky.app 4chan.org""",
    6: """youtube.com netflix.com twitch.tv disneyplus.com hulu.com primevideo.com max.com
        open.spotify.com music.youtube.com crunchyroll.com vimeo.com kick.com""",
    7: "store.steampowered.com steamcommunity.com roblox.com chess.com lichess.org itch.io",
}

# These open a sound channel only to listen, for a visualiser or an overlay.
LISTENERS = {
    "rainmeter.exe", "wallpaper32.exe", "wallpaper64.exe", "nvidia overlay.exe", "nvcontainer.exe",
    "overwolf.exe", "obs64.exe", "voicemod.exe", "audiodg.exe",
}
# These report the sound of the whole PC as their own, so it only counts during a call.
CALL_ONLY = {"discord.exe", "discordptb.exe", "discordcanary.exe"}
# Playing music in a window does not show that anyone is there, unlike a video.
MUSIC = {
    "spotify.exe", "applemusic.exe", "itunes.exe", "tidal.exe", "deezer.exe", "foobar2000.exe",
    "musicbee.exe", "winamp.exe", "amazon music.exe", "youtube music.exe",
    "open.spotify.com", "music.youtube.com", "soundcloud.com", "music.apple.com",
    "music.amazon.com", "listen.tidal.com", "tidal.com", "deezer.com", "pandora.com",
}

HOSTS = {host for text in SITES.values() for host in text.split()}
_PATTERNS = [(p.strip(), id) for id, text in APPS.items() for p in text.split("|")]


def app_category(exe):
    """The starting category id for a program, or None."""
    return next((id for pattern, id in _PATTERNS if fnmatchcase(exe, pattern)), None)


def starting_sql():
    """Adds the categories and sorts what is already stored. Part of migration 3."""
    quote = lambda v: "NULL" if v is None else "'" + str(v).replace("'", "''") + "'"
    lines = [
        f"INSERT INTO category VALUES ({id}, {quote(name)}, {quote(rating)}, {quote(slot)});"
        for id, name, rating, slot in CATEGORIES
    ]
    lines += [f"UPDATE app SET category_id={id} WHERE exe GLOB {quote(p)};" for p, id in _PATTERNS]
    lines += [
        f"INSERT INTO site (host, category_id) VALUES ({quote(host)}, {id})"
        " ON CONFLICT(host) DO UPDATE SET category_id=excluded.category_id;"
        for id, text in SITES.items() for host in text.split()
    ]
    return "\n".join(lines)
