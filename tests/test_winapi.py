"""How Windows' answers are interpreted. Sound is covered by tests.live_check."""

import ctypes as C
import os
import sys
import unittest
import uuid
from unittest import mock

from screentime import winapi

NOW = 1_800_000_000.0
BOOTED = NOW - 3600


def filetime(t):
    return int((t + 11644473600) * 1e7)


class FakeRegistry:
    """Just enough of winreg to list keys; a key is a dict of subkeys and values."""

    HKEY_CURRENT_USER = None

    class Key(dict):
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

    def __init__(self, tree):
        self.tree = tree

    def OpenKey(self, parent, name):
        source = self.tree if parent is None else parent
        if name not in source:
            raise FileNotFoundError(name)
        return self.Key(source[name])

    def QueryInfoKey(self, key):
        return (len(key), 0, 0)

    def EnumKey(self, key, index):
        return list(key)[index]

    def QueryValueEx(self, key, name):
        if name not in key:
            raise FileNotFoundError(name)
        return (key[name], 11)


class MicrophoneTest(unittest.TestCase):
    def users(self, desktop=None, store=None, running=("zoom.exe", "voicemod.exe")):
        def entries(apps):
            return {
                name: {"LastUsedTimeStart": filetime(start), "LastUsedTimeStop": stop}
                for name, (start, stop) in (apps or {}).items()
            }

        registry = FakeRegistry({
            winapi._MIC_KEY: {"NonPackaged": {}, **entries(store)},
            winapi._MIC_KEY + r"\NonPackaged": entries(desktop),
        })
        with mock.patch.object(winapi, "winreg", registry), \
                mock.patch.object(winapi, "running_processes",
                                  lambda: dict(enumerate(running))), \
                mock.patch.object(winapi, "uptime", lambda: NOW - BOOTED), \
                mock.patch.object(winapi.time, "time", lambda: NOW):
            return winapi.microphone_users()

    def test_desktop_and_store_apps_in_use(self):
        self.assertEqual(
            self.users(
                desktop={"C:#Apps#Zoom.exe": (NOW - 60, 0)},
                store={"Microsoft.Recorder_8wek": (NOW - 60, 0)},
            ),
            {"zoom.exe", "microsoft.recorder_8wek"},
        )

    def test_finished_use_is_ignored(self):
        self.assertEqual(self.users({"C:#Zoom.exe": (NOW - 60, filetime(NOW - 5))}), set())

    def test_entries_left_open_before_the_last_boot_are_ignored(self):
        self.assertEqual(self.users({"C:#Zoom.exe": (BOOTED - 60, 0)}), set())

    def test_entries_left_open_by_a_crashed_app_are_ignored(self):
        self.assertEqual(self.users({"C:#Crashed.exe": (NOW - 60, 0)}), set())

    def test_missing_registry_keys_mean_no_microphone_use(self):
        with mock.patch.object(winapi, "winreg", FakeRegistry({})):
            self.assertEqual(winapi.microphone_users(), set())


class InputAndLockTest(unittest.TestCase):
    def idle(self, now, last):
        def last_input(pointer):
            pointer._obj.dwTime = last
            return True

        with mock.patch.object(winapi, "_GetLastInputInfo", last_input), \
                mock.patch.object(winapi, "_GetTickCount", lambda: now):
            return winapi.idle_seconds()

    def test_idle_seconds(self):
        self.assertEqual(self.idle(now=90_000, last=30_000), 60)

    def test_idle_seconds_when_the_counter_wraps_after_49_days(self):
        self.assertEqual(self.idle(now=4_000, last=2**32 - 6_000), 10)

    def test_input_newer_than_the_counter_is_not_49_days_idle(self):
        self.assertEqual(self.idle(now=1_000, last=1_016), 0)

    def locked(self, state, flags, level=1):
        info = (C.c_long * 5)(level, 0, 1, state, flags)

        def query(_server, _session, _kind, data, _size):
            data._obj.value = C.addressof(info)
            return True

        with mock.patch.object(winapi, "_WtsQuery", query), \
                mock.patch.object(winapi, "_WtsFree", lambda _: None):
            return winapi.is_locked()

    def test_lock_states(self):
        self.assertFalse(self.locked(state=0, flags=1))
        self.assertTrue(self.locked(state=0, flags=0))
        self.assertTrue(self.locked(state=4, flags=1), "switched to another user")

    def test_unknown_lock_state_counts_as_unlocked(self):
        with mock.patch.object(winapi, "_WtsQuery", lambda *_: False):
            self.assertFalse(winapi.is_locked())


class FrontAppTest(unittest.TestCase):
    def front(self, window, pids, names, children=()):
        def window_pid(hwnd, pointer):
            pointer._obj.value = pids[hwnd]

        def enum(_window, callback, _):
            for child in children:
                if not callback(child, 0):
                    break

        with mock.patch.object(winapi, "_GetWindowPid", window_pid), \
                mock.patch.object(winapi, "_EnumChildWindows", enum), \
                mock.patch.object(winapi, "process_exe", lambda pid: (names[pid], None)):
            return winapi.front_app(window)[0]

    def test_no_window(self):
        self.assertIsNone(self.front(None, {}, {}))

    def test_desktop_app(self):
        self.assertEqual(self.front(1, {1: 10}, {10: "word.exe"}), "word.exe")

    def test_store_app_is_found_inside_its_frame(self):
        names = {10: "applicationframehost.exe", 20: "calculatorapp.exe"}
        self.assertEqual(
            self.front(1, {1: 10, 2: 10, 3: 20}, names, children=(2, 3)), "calculatorapp.exe"
        )

    def test_empty_frame_keeps_the_frame_name(self):
        names = {10: "applicationframehost.exe"}
        self.assertEqual(self.front(1, {1: 10}, names), "applicationframehost.exe")


class RealProcessTest(unittest.TestCase):
    """These ask the real Windows, about this test process only."""

    def test_own_process(self):
        exe, path = winapi.process_exe(os.getpid())
        self.assertTrue(os.path.samefile(path, getattr(sys, "_base_executable", sys.executable)))
        self.assertEqual(winapi.running_processes()[os.getpid()], exe)

    def test_process_that_cannot_be_opened_still_has_a_name(self):
        with mock.patch.object(winapi, "process_path", lambda pid: None):
            exe, path = winapi.process_exe(os.getpid())
        self.assertTrue(exe.startswith("python"))
        self.assertIsNone(path)

    def test_display_name(self):
        self.assertEqual(winapi.display_name(winapi.process_path(os.getpid())), "Python")
        self.assertIsNone(winapi.display_name(__file__))
        self.assertIsNone(winapi.display_name(None))

    def test_single_instance(self):
        name = f"ScreenTimeTest-{uuid.uuid4()}"
        first = winapi.claim_single_instance(name)
        self.assertTrue(first)
        self.assertIsNone(winapi.claim_single_instance(name))
        winapi._CloseHandle(first)
        again = winapi.claim_single_instance(name)
        self.assertTrue(again)
        winapi._CloseHandle(again)


if __name__ == "__main__":
    unittest.main()
