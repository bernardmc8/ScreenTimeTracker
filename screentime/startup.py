"""Start at login: one shortcut in the user's Startup folder, nothing in the registry."""

import os
import sys
from ctypes import byref, wintypes as W
from pathlib import Path

from . import winapi

ROOT = Path(__file__).resolve().parent.parent
STARTUP = Path(os.environ["APPDATA"]) / r"Microsoft\Windows\Start Menu\Programs\Startup"
NAME = "Screen Time Tracker.lnk"

_SHELL_LINK_CLASS = winapi.GUID("{00021401-0000-0000-C000-000000000046}")
_SHELL_LINK = winapi.GUID("{000214F9-0000-0000-C000-000000000046}")
_PERSIST_FILE = winapi.GUID("{0000010B-0000-0000-C000-000000000046}")


def create_shortcut(path):
    """Save a shortcut that starts the tray app without a console window."""
    text = W.LPCWSTR
    with winapi._Com() as link:
        winapi.ole32.CoCreateInstance(
            byref(_SHELL_LINK_CLASS), None, 1, byref(_SHELL_LINK), byref(link.pointer)
        )
        link.call(20, (text, str(Path(sys.executable).with_name("pythonw.exe"))))  # SetPath
        link.call(11, (text, "-m screentime tray"))  # SetArguments
        link.call(9, (text, str(ROOT)))  # SetWorkingDirectory
        link.call(7, (text, "Screen Time Tracker"))  # SetDescription
        with link.query(_PERSIST_FILE) as file:
            file.call(6, (text, str(path)), (W.BOOL, True))  # Save


def is_enabled():
    return (STARTUP / NAME).exists()


def set_enabled(on):
    if on:
        create_shortcut(STARTUP / NAME)
    else:
        (STARTUP / NAME).unlink(missing_ok=True)
