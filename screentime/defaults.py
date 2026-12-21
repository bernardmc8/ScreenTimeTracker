"""The categories and sorting that a new database starts with. All of it can be changed."""

from fnmatch import fnmatchcase

PRODUCTIVE, NEUTRAL, DISTRACTING = RATINGS = ("productive", "neutral", "distracting")
COLORS = 8  # colour slots in the charts; categories without one are gray

# CATEGORIES, APPS and SITES are part of migration 3, so they stay as they are. Migration 6
# renames "Video & music" to "Video" and moves what is in MUSIC to a category of its own.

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

# Added by migration 8, so migration 3 above stays as it was. The same ids as CATEGORIES.
# Migration 8 only sorts what has no category yet, so nothing sorted by hand ever changes.
ADDED_APPS = {
    1: """studio64.exe|clion64.exe|rider64.exe|goland64.exe|phpstorm64.exe|rubymine64.exe
        |datagrip64.exe|eclipse.exe|zed.exe|windsurf.exe|code - insiders.exe|vscodium.exe
        |docker desktop.exe|sourcetree.exe|gitkraken.exe|dbeaver.exe|mysqlworkbench.exe|ssms.exe
        |alacritty.exe|wezterm-gui.exe|putty.exe|mobaxterm.exe|winscp.exe|filezilla.exe
        |insomnia.exe|msaccess.exe|mspub.exe|visio.exe|soffice.exe|typora.exe
        |chatgpt.exe""",
    3: """lightroom.exe|indesign.exe|capcut.exe|bitwig studio.exe|studio one.exe|cubase*.exe
        |serato dj pro.exe|rekordbox.exe|traktor.exe|musescore4.exe|inkscape.exe
        |clipstudiopaint.exe|aseprite.exe|maya.exe|3dsmax.exe|zbrush.exe|shotcut.exe
        |kdenlive.exe|streamlabs desktop.exe""",
    4: """kotatogram.exe|skype.exe|webex.exe|viber.exe|element.exe|mumble.exe|ts3client_win64.exe
        |line.exe|wechat.exe|mailspring.exe""",
    6: "potplayermini64.exe|potplayer64.exe|netflix.exe|plex.exe|kodi.exe|stremio.exe|mpc-be64.exe|video.ui.exe",
    7: """hearthstone.exe|gmod.exe|r5apex_dx12.exe|r5apex.exe|riot client.exe
        |eaanticheat.gameservicelauncher.exe|eadesktop.exe|origin.exe|upc.exe|ubisoftgamelauncher.exe
        |galaxyclient.exe|xboxpcapp.exe|playnite.desktopapp.exe|heroic.exe|rdr2.exe
        |cyberpunk2077.exe|witcher3.exe|bg3.exe|bg3_dx11.exe|helldivers2.exe
        |palworld-win64-shipping.exe|destiny2.exe|rainbowsix.exe|rainbowsix_vulkan.exe
        |hogwartslegacy.exe|terraria.exe|stardewvalley.exe|among us.exe|factorio.exe|rustclient.exe
        |tslgame.exe|csgo.exe|left4dead2.exe|wow.exe|diablo iv.exe|starcraft ii.exe
        |genshinimpact.exe|starrail.exe|zenlesszonezero.exe|osu!.exe|balatro.exe|vrchat.exe""",
    8: """applicationframehost.exe|openwith.exe|pickerhost.exe|widgetboard.exe|widgets.exe
        |textinputhost.exe|searchapp.exe|shellhost.exe|razer central.exe|razer synapse 3.exe
        |lightshot.exe|sharex.exe|everything.exe|regedit.exe|mmc.exe|control.exe|bitwarden.exe
        |keepassxc.exe|1password.exe|dropbox.exe|qbittorrent.exe""",
}

ADDED_SITES = {
    1: """gemini.google.com perplexity.ai copilot.microsoft.com dropbox.com overleaf.com replit.com
        codepen.io huggingface.co npmjs.com pypi.org readthedocs.io stackexchange.com superuser.com
        serverfault.com bitbucket.org aws.amazon.com console.cloud.google.com portal.azure.com
        asana.com clickup.com monday.com airtable.com miro.com sharepoint.com onedrive.live.com
        chat.openai.com openai.com poe.com""",
    2: """britannica.com brilliant.org codecademy.com freecodecamp.org leetcode.com w3schools.com
        geeksforgeeks.org kaggle.com jstor.org pubmed.ncbi.nlm.nih.gov researchgate.net
        sciencedirect.com blackboard.com masterclass.com skillshare.com pluralsight.com""",
    3: "suno.com udio.com",
    4: """teams.live.com skype.com chat.google.com mail.yahoo.com proton.me mail.proton.me
        outlook.office365.com hey.com whereby.com webex.com""",
    5: "mastodon.social snapchat.com quora.com 9gag.com vk.com weibo.com lemmy.world imgur.com",
    6: "paramountplus.com peacocktv.com tubi.tv pluto.tv dailymotion.com bilibili.com rumble.com plex.tv hbomax.com",
    7: """store.epicgames.com epicgames.com gog.com ign.com gamespot.com pcgamer.com steamdb.info
        apexlegendsstatus.com tracker.gg op.gg u.gg mobalytics.gg speedrun.com curseforge.com
        nexusmods.com modrinth.com leagueoflegends.com minecraft.net wowhead.com""",
}

# These open a sound channel only to listen, for a visualiser or an overlay.
LISTENERS = {
    "rainmeter.exe", "wallpaper32.exe", "wallpaper64.exe", "nvidia overlay.exe", "nvcontainer.exe",
    "overwolf.exe", "obs64.exe", "voicemod.exe", "audiodg.exe",
}
# These report the sound of the whole PC as their own, so it only counts during a call.
CALL_ONLY = {"discord.exe", "discordptb.exe", "discordcanary.exe"}
# Playing music in a window does not show that anyone is there, unlike a video. It never counts
# against a quest either. Part of migration 6.
MUSIC_CATEGORY = 100  # out of the way of categories that were added before it
MUSIC = {
    "spotify.exe", "applemusic.exe", "itunes.exe", "tidal.exe", "deezer.exe", "foobar2000.exe",
    "musicbee.exe", "winamp.exe", "amazon music.exe", "youtube music.exe",
    "open.spotify.com", "music.youtube.com", "soundcloud.com", "music.apple.com",
    "music.amazon.com", "listen.tidal.com", "tidal.com", "deezer.com", "pandora.com",
}

HOSTS = {host for text in SITES.values() for host in text.split()}
HOSTS |= {host for text in ADDED_SITES.values() for host in text.split()}
HOSTS |= {name for name in MUSIC if not name.endswith(".exe")}
_PATTERNS = [(p.strip(), id) for id, text in APPS.items() for p in text.split("|")]
_ADDED_PATTERNS = [(p.strip(), id) for id, text in ADDED_APPS.items() for p in text.split("|")]


def app_category(exe):
    """The starting category id for a program, or None."""
    if exe in MUSIC:
        return MUSIC_CATEGORY
    both = _PATTERNS + _ADDED_PATTERNS
    return next((id for pattern, id in both if fnmatchcase(exe, pattern)), None)


def quote(value):
    return "NULL" if value is None else "'" + str(value).replace("'", "''") + "'"


def starting_sql():
    """Adds the categories and sorts what is already stored. Part of migration 3."""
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


def music_sql():
    """Splits music from video. Apps and sites that were sorted differently stay where they are.

    Nothing changes if there already is a category called Music.
    """
    apps = ", ".join(quote(n) for n in sorted(MUSIC) if n.endswith(".exe"))
    hosts = sorted(n for n in MUSIC if not n.endswith(".exe"))
    made = f"EXISTS (SELECT 1 FROM category WHERE id={MUSIC_CATEGORY})"
    lines = [
        f"""INSERT INTO category (id, name, rating, slot)
            SELECT {MUSIC_CATEGORY}, 'Music', 'neutral',
                   CASE WHEN EXISTS (SELECT 1 FROM category WHERE slot=8) THEN NULL ELSE 8 END
            WHERE NOT EXISTS (SELECT 1 FROM category WHERE name='Music');""",
        f"""UPDATE category SET name='Video' WHERE id=6 AND name='Video & music' AND {made}
            AND NOT EXISTS (SELECT 1 FROM category WHERE name='Video');""",
        f"""UPDATE app SET category_id={MUSIC_CATEGORY}
            WHERE exe IN ({apps}) AND ifnull(category_id, 6)=6 AND {made};""",
    ]
    lines += [
        f"""INSERT INTO site (host, category_id) SELECT {quote(host)}, {MUSIC_CATEGORY} WHERE {made}
            ON CONFLICT(host) DO UPDATE SET category_id=excluded.category_id
            WHERE ifnull(category_id, 6)=6;"""
        for host in hosts
    ]
    return "\n".join(lines)


def listeners_sql():
    """Ticks Ignore sound for the programs in LISTENERS that are already known. Part of migration 9."""
    names = ", ".join(quote(n) for n in sorted(LISTENERS))
    return (
        "ALTER TABLE app ADD COLUMN ignore_sound INTEGER NOT NULL DEFAULT 0;\n"
        f"UPDATE app SET ignore_sound=1 WHERE exe IN ({names});"
    )


def added_sql():
    """Sorts the apps and sites in ADDED_APPS and ADDED_SITES. Part of migration 8.

    Only what has no category yet is sorted, so nothing that was sorted by hand changes, and
    nothing is done for a category that was deleted.
    """
    lines = []
    for pattern, id in _ADDED_PATTERNS:
        lines.append(
            f"UPDATE app SET category_id=(SELECT id FROM category WHERE id={id})"
            f" WHERE exe GLOB {quote(pattern)} AND category_id IS NULL;"
        )
    for id, text in ADDED_SITES.items():
        for host in text.split():
            lines.append(
                f"INSERT INTO site (host, category_id) SELECT {quote(host)}, id FROM category"
                f" WHERE id={id} ON CONFLICT(host) DO UPDATE SET category_id=excluded.category_id"
                " WHERE category_id IS NULL;"
            )
    return "\n".join(lines)
