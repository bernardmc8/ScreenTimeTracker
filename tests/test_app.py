"""The tray menu, start at login, and how the parts run together.

No real tray icon, browser window or startup entry is created.
"""

import ctypes as C
import queue
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from screentime import app as app_module, startup, tray as tray_module, winapi
from screentime.app import App, find_running, start
from screentime.db import Database
from screentime.tracker import AlreadyRunning


class StartupTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.object(startup, "STARTUP", Path(folder.name))
        patch.start()
        self.addCleanup(patch.stop)
        winapi.init_com()

    def test_on_and_off(self):
        self.assertFalse(startup.is_enabled())
        startup.set_enabled(True)
        self.assertTrue(startup.is_enabled())
        startup.set_enabled(False)
        self.assertFalse(startup.is_enabled())
        self.assertEqual(list(startup.STARTUP.iterdir()), [])
        startup.set_enabled(False)

    def test_shortcut_contents(self):
        startup.set_enabled(True)
        with winapi._Com() as link:
            winapi.ole32.CoCreateInstance(
                C.byref(startup._SHELL_LINK_CLASS), None, 1,
                C.byref(startup._SHELL_LINK), C.byref(link.pointer),
            )
            with link.query(startup._PERSIST_FILE) as file:
                file.call(5, (C.c_wchar_p, str(startup.STARTUP / startup.NAME)), (C.c_ulong, 0))

            def read(index, *extra):
                buffer = C.create_unicode_buffer(1024)
                link.call(index, (C.c_wchar_p, buffer), (C.c_int, 1024), *extra)
                return buffer.value

            target = read(3, (C.c_void_p, None), (C.c_ulong, 0))
            self.assertEqual(Path(target).name.lower(), "pythonw.exe")
            self.assertTrue(Path(target).exists())
            self.assertEqual(read(10), "-m screentime tray")
            self.assertTrue((Path(read(8)) / "screentime" / "__main__.py").exists())


class TrayTest(unittest.TestCase):
    def setUp(self):
        self.app = mock.Mock()
        self.app.status.return_value = "tracking"
        self.app.tooltip.return_value = "Screen time: tracking"
        self.app.starts_at_login.return_value = False
        self.app.messages = queue.SimpleQueue()
        self.notified = []
        self.accept = True

        def notify_icon(action, data):
            self.notified.append((action, data._obj.szTip, data._obj.szInfo))
            return self.accept

        shell = mock.Mock(Shell_NotifyIconW=notify_icon)
        patch = mock.patch.object(tray_module, "shell32", shell)
        patch.start()
        self.addCleanup(patch.stop)
        self.hidden = None
        self.sounds = []
        for target, name, value in (
            (winapi, "notifications_hidden", lambda: self.hidden),
            (tray_module, "play_sound", lambda: self.sounds.append(1)),
        ):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.tray = tray_module.Tray(self.app)
        self.addCleanup(lambda: tray_module.user32.DestroyWindow(self.tray.window))

    def send(self, message, wparam=0, lparam=0):
        return self.tray._handle(self.tray.window, message, wparam, lparam)

    def labels(self):
        return [item[1] for item in self.tray.menu_items() if item]

    def test_icons_are_valid(self):
        for state, icon in self.tray._icons.items():
            self.assertTrue(icon, state)

    def test_menu_offers_pause_or_resume(self):
        self.assertIn("Pause for 15 minutes", self.labels())
        self.assertNotIn("Resume", self.labels())
        self.app.status.return_value = "paused"
        self.assertIn("Resume", self.labels())
        self.assertNotIn("Pause until resumed", self.labels())

    def test_start_at_login_is_ticked_when_on(self):
        self.app.starts_at_login.return_value = True
        ticked = [item[1] for item in self.tray.menu_items() if item and item[2]]
        self.assertEqual(ticked, ["Start at login"])

    def test_choices(self):
        for choice, method, args in (
            (tray_module.OPEN, "open_dashboard", ()),
            (tray_module.PAUSE_15, "pause", (15,)),
            (tray_module.PAUSE, "pause", (None,)),
            (tray_module.RESUME, "resume", ()),
            (tray_module.STARTUP, "toggle_start_at_login", ()),
        ):
            self.app.reset_mock()
            self.send(tray_module.WM_COMMAND, choice)
            getattr(self.app, method).assert_called_once_with(*args)

    def test_left_click_opens_the_dashboard(self):
        self.send(tray_module.WM_TRAY, 1, tray_module.WM_LBUTTONUP)
        self.app.open_dashboard.assert_called_once_with()

    def test_closing_the_menu_without_choosing_does_nothing(self):
        with mock.patch.object(self.tray, "_ask", return_value=0):
            self.send(tray_module.WM_TRAY, 1, tray_module.WM_RBUTTONUP)
        self.app.pause.assert_not_called()
        self.app.toggle_start_at_login.assert_not_called()

    def test_icon_changes_only_when_the_status_does(self):
        before = len(self.notified)
        self.send(tray_module.WM_TIMER)
        self.assertEqual(len(self.notified), before)
        self.app.status.return_value = "paused"
        self.app.tooltip.return_value = "Screen time: paused"
        self.send(tray_module.WM_TIMER)
        self.assertEqual(self.notified[-1][:2], (1, "Screen time: paused"))

    def test_icon_and_warning_wait_for_the_taskbar_at_login(self):
        self.accept = False
        self.send(self.tray._taskbar_created)
        self.tray.notify("Ports in use")
        self.assertFalse(self.tray.visible)
        self.accept = True
        self.send(tray_module.WM_TIMER)
        self.assertTrue(self.tray.visible)
        self.assertEqual(self.notified[-1][2], "Ports in use")

    def test_alerts_are_shown_one_at_a_time_and_open_the_dashboard(self):
        self.app.messages.put(("One", "First"))
        self.app.messages.put(("x" * 100, "Second " + "y" * 300))
        shown = []
        for _ in range(3):
            before = len(self.notified)
            self.send(tray_module.WM_TIMER)
            shown.append([info for _, _, info in self.notified[before:]][-1:])
        self.assertEqual(shown[0], ["First"])
        self.assertTrue(shown[1][0].startswith("Second"))
        self.assertEqual(shown[2], [])
        self.send(tray_module.WM_TRAY, 1, tray_module.NOTIFICATION_CLICKED)
        self.app.open_dashboard.assert_called_once_with()

    def test_alerts_during_a_full_screen_game_play_one_sound_and_wait(self):
        self.hidden = "full screen"
        self.app.messages.put(("One", "First"))
        before = len(self.notified)
        for _ in range(3):
            self.send(tray_module.WM_TIMER)
        self.assertEqual((len(self.notified), self.sounds), (before, [1]))
        self.app.status.return_value = "paused"  # the icon itself still updates
        self.send(tray_module.WM_TIMER)
        self.assertEqual(len(self.notified), before + 1)
        self.assertNotIn("First", [info for _, _, info in self.notified])
        self.hidden = None
        self.send(tray_module.WM_TIMER)
        self.assertEqual((self.notified[-1][2], self.sounds), ("First", [1]))
        count = len(self.notified)
        self.send(tray_module.WM_TIMER)
        self.assertEqual(len(self.notified), count)

    def test_alerts_while_locked_wait_silently(self):
        self.hidden = "away"
        self.app.messages.put(("One", "First"))
        self.send(tray_module.WM_TIMER)
        self.assertEqual(self.sounds, [])
        self.assertNotIn("First", [info for _, _, info in self.notified])

    def test_normal_alerts_leave_the_sound_to_windows(self):
        self.app.messages.put(("One", "First"))
        self.send(tray_module.WM_TIMER)
        self.assertEqual((self.notified[-1][2], self.sounds), ("First", []))

    def test_alerts_wait_for_the_taskbar(self):
        self.accept = False
        self.send(self.tray._taskbar_created)
        self.app.messages.put(("One", "First"))
        self.send(tray_module.WM_TIMER)
        self.accept = True
        self.send(tray_module.WM_TIMER)
        self.assertEqual(self.notified[-1][2], "First")

    def test_shutdown_saves(self):
        self.send(tray_module.WM_ENDSESSION, 0)
        self.app.stop.assert_not_called()
        self.send(tray_module.WM_ENDSESSION, 1)
        self.app.stop.assert_called_once_with()

    def test_a_failing_action_does_not_end_the_app(self):
        self.app.pause.side_effect = OSError("disk full")
        with self.assertLogs("screentime.tray", "ERROR"):
            self.assertEqual(self.send(tray_module.WM_COMMAND, tray_module.PAUSE), 0)


class AppTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        for target in ("screentime.app.webbrowser.open", "screentime.app.show_message"):
            patch = mock.patch(target)
            setattr(self, target.split(".")[-1], patch.start())
            self.addCleanup(patch.stop)

    def make(self, **options):
        app = App(self.folder, **{"ports": (0,), **options})
        self.addCleanup(app.stop)
        self.addCleanup(lambda: winapi._CloseHandle(app.tracker._instance))
        return app

    def wait_for(self, condition):
        deadline = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), deadline, "timed out")
            time.sleep(0.05)

    def test_pause_reaches_the_tracker_and_back(self):
        app = self.make()
        self.assertEqual(app.status(), "tracking")
        app.pause(15)
        self.wait_for(lambda: app.status() == "paused")
        app.resume()
        self.wait_for(lambda: app.status() == "tracking")

    def test_a_finished_session_reaches_the_tray(self):
        with mock.patch.object(app_module, "ALERT_EVERY", 0.05):
            app = self.make()
            with Database(self.folder) as db:
                db.start_focus("Essay", 1, time.time() - 1)
            self.assertEqual(app.messages.get(timeout=10)[0], "Focus session finished")
            app.stop()
        self.assertFalse(app._alerts.is_alive())

    def test_second_launch_opens_the_running_dashboard(self):
        app = self.make()
        start(self.folder)
        self.open.assert_called_once_with(app.dashboard.url)
        self.show_message.assert_not_called()

    def test_second_launch_explains_a_copy_without_a_dashboard(self):
        self.make(ports=())
        with mock.patch.object(app_module, "find_running", lambda folder: None):
            start(self.folder)
        self.open.assert_not_called()
        self.show_message.assert_called_once()

    def test_another_program_on_the_old_port_is_not_mistaken_for_us(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer

        class Other(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"app": "something else"}')

            def log_message(self, *_):
                pass

        with HTTPServer(("127.0.0.1", 0), Other) as other:
            threading.Thread(target=other.serve_forever, daemon=True).start()
            with Database(self.folder) as db:
                db.set("port", other.server_address[1])
            self.assertIsNone(find_running(self.folder, wait=0))
            other.shutdown()

    def test_no_free_port_still_tracks(self):
        app = self.make(ports=())
        self.assertIsNone(app.dashboard)
        self.assertEqual(app.status(), "tracking")
        self.assertIn("dashboard unavailable", app.tooltip())
        app.open_dashboard()
        self.show_message.assert_called_once()

    def test_a_dead_or_stuck_tracker_shows_as_an_error(self):
        app = self.make()
        app.tracker.last_check -= 1000
        with mock.patch.object(app.tracker, "last_check", time.monotonic() - 61):
            self.assertEqual(app.status(), "error")
        app.stop()
        self.assertEqual(app.status(), "error")

    def test_stopping_twice_is_safe_and_frees_the_database(self):
        app = self.make()
        app.stop()
        app.stop()
        self.assertFalse(app._thread.is_alive())

    def test_only_one_app_per_data_folder(self):
        self.make()
        with self.assertRaises(AlreadyRunning):
            App(self.folder, ports=(0,))


if __name__ == "__main__":
    unittest.main()
