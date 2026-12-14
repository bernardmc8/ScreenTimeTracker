"""The tray icon and its menu."""

import ctypes as C
import logging
import queue
import struct
import winsound
from ctypes import wintypes as W

from . import winapi

log = logging.getLogger(__name__)

user32 = C.WinDLL("user32", use_last_error=True)
shell32 = C.WinDLL("shell32", use_last_error=True)
kernel32 = C.WinDLL("kernel32", use_last_error=True)

LRESULT = C.c_ssize_t
WNDPROC = C.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)

WM_DESTROY, WM_CLOSE, WM_ENDSESSION = 0x02, 0x10, 0x16
WM_COMMAND, WM_TIMER = 0x111, 0x113
WM_LBUTTONUP, WM_RBUTTONUP = 0x202, 0x205
WM_TRAY = 0x8001
NOTIFICATION_CLICKED = 0x405
OPEN, PAUSE_15, PAUSE, RESUME, STARTUP, QUIT = range(1, 7)
WINDOW_CLASS = "ScreenTimeTrackerTray"


class WNDCLASSW(C.Structure):
    _fields_ = [
        ("style", W.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", C.c_int),
        ("cbWndExtra", C.c_int), ("hInstance", W.HINSTANCE), ("hIcon", W.HICON),
        ("hCursor", W.HANDLE), ("hbrBackground", W.HBRUSH), ("lpszMenuName", W.LPCWSTR),
        ("lpszClassName", W.LPCWSTR),
    ]


class NOTIFYICONDATAW(C.Structure):
    _fields_ = [
        ("cbSize", W.DWORD), ("hWnd", W.HWND), ("uID", W.UINT), ("uFlags", W.UINT),
        ("uCallbackMessage", W.UINT), ("hIcon", W.HICON), ("szTip", W.WCHAR * 128),
        ("dwState", W.DWORD), ("dwStateMask", W.DWORD), ("szInfo", W.WCHAR * 256),
        ("uVersion", W.UINT), ("szInfoTitle", W.WCHAR * 64), ("dwInfoFlags", W.DWORD),
        ("guidItem", C.c_byte * 16), ("hBalloonIcon", W.HICON),
    ]


def _declare(function, restype, *argtypes):
    function.restype, function.argtypes = restype, argtypes


_declare(kernel32.GetModuleHandleW, W.HMODULE, W.LPCWSTR)
_declare(user32.RegisterClassW, W.ATOM, C.POINTER(WNDCLASSW))
_declare(
    user32.CreateWindowExW, W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, C.c_int, C.c_int,
    C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, C.c_void_p,
)
_declare(user32.DefWindowProcW, LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
_declare(user32.DestroyWindow, W.BOOL, W.HWND)
_declare(user32.GetMessageW, C.c_int, C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT)
_declare(user32.DispatchMessageW, LRESULT, C.POINTER(W.MSG))
_declare(user32.PostMessageW, W.BOOL, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
_declare(user32.SetTimer, C.c_size_t, W.HWND, C.c_size_t, W.UINT, C.c_void_p)
_declare(user32.RegisterWindowMessageW, W.UINT, W.LPCWSTR)
_declare(user32.CreatePopupMenu, W.HMENU)
_declare(user32.AppendMenuW, W.BOOL, W.HMENU, W.UINT, C.c_size_t, W.LPCWSTR)
_declare(user32.SetMenuDefaultItem, W.BOOL, W.HMENU, W.UINT, W.UINT)
_declare(user32.DestroyMenu, W.BOOL, W.HMENU)
_declare(user32.GetCursorPos, W.BOOL, C.POINTER(W.POINT))
_declare(user32.SetForegroundWindow, W.BOOL, W.HWND)
_declare(
    user32.TrackPopupMenu, C.c_int, W.HMENU, W.UINT, C.c_int, C.c_int, C.c_int, W.HWND, C.c_void_p
)
_declare(
    user32.CreateIconFromResourceEx,
    W.HICON, C.c_char_p, W.DWORD, W.BOOL, W.DWORD, C.c_int, C.c_int, W.UINT,
)
_declare(shell32.Shell_NotifyIconW, W.BOOL, W.DWORD, C.POINTER(NOTIFYICONDATAW))
_declare(user32.MessageBoxW, C.c_int, W.HWND, W.LPCWSTR, W.LPCWSTR, W.UINT)


def show_message(text):
    user32.MessageBoxW(None, text, "Screen Time Tracker", 0x40)


def play_sound():
    winsound.PlaySound("SystemNotification", winsound.SND_ALIAS | winsound.SND_ASYNC)


# Icons are drawn here: a clock while tracking, pause bars, or an exclamation mark.


def _clock(x, y):
    return (abs(x) < 0.1 and -0.62 < y < 0.1) or (abs(y) < 0.1 and 0 < x < 0.5)


def _bars(x, y):
    return 0.15 < abs(x) < 0.42 and abs(y) < 0.45


def _exclamation(x, y):
    return abs(x) < 0.12 and (-0.6 < y < 0.2 or 0.38 < y < 0.62)


SYMBOLS = {
    "tracking": ((0x25, 0x7D, 0xE0), _clock),
    "paused": ((0x75, 0x75, 0x75), _bars),
    "error": ((0xDC, 0x3C, 0x3D), _exclamation),
}


def icon_bits(state, size=32):
    """A 32-bit icon image in the layout Windows uses inside .ico files."""
    (red, green, blue), symbol = SYMBOLS[state]
    offsets = [(i + 0.5) / 4 for i in range(4)]
    pixels = bytearray()
    for row in reversed(range(size)):  # stored bottom row first
        for column in range(size):
            disc = mark = 0
            for a in offsets:
                for b in offsets:
                    x, y = (column + a) / size * 2 - 1, (row + b) / size * 2 - 1
                    if x * x + y * y <= 0.94:
                        disc += 1
                        mark += symbol(x, y)
            white = mark / disc if disc else 0
            pixels += bytes(round(c + (255 - c) * white) for c in (blue, green, red))
            pixels.append(round(255 * disc / 16))
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, len(pixels), 0, 0, 0, 0)
    return header + bytes(pixels) + bytes(size * size // 8)


class Tray:
    """Shows app.status() and app.tooltip(), and calls app's methods from the menu."""

    def __init__(self, app):
        self.app = app
        self._icons = {
            state: user32.CreateIconFromResourceEx(bits, len(bits), True, 0x30000, 32, 32, 0)
            for state, bits in ((s, icon_bits(s)) for s in SYMBOLS)
        }
        self._taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
        self._proc = WNDPROC(self._handle)  # kept so it is not freed while in use
        instance = kernel32.GetModuleHandleW(None)
        window_class = WNDCLASSW(
            lpfnWndProc=self._proc, hInstance=instance, lpszClassName=WINDOW_CLASS
        )
        user32.RegisterClassW(C.byref(window_class))
        self.window = user32.CreateWindowExW(
            0, WINDOW_CLASS, "Screen Time Tracker", 0, 0, 0, 0, 0, None, None, instance, None
        )
        if not self.window:
            raise C.WinError(C.get_last_error())
        self._data = NOTIFYICONDATAW(
            cbSize=C.sizeof(NOTIFYICONDATAW), hWnd=self.window, uID=1, uCallbackMessage=WM_TRAY
        )
        self.visible = False
        self._shown = None
        self._messages = []
        self.refresh()
        user32.SetTimer(self.window, 1, 1000, None)

    def run(self):
        message = W.MSG()
        while user32.GetMessageW(C.byref(message), None, 0, 0) > 0:
            user32.DispatchMessageW(C.byref(message))

    def notify(self, text, title="Screen Time Tracker", flags=2):
        """Show a Windows notification, now or once the icon exists. Flags 2 is a warning."""
        self._messages.append((title, text, flags))
        self.refresh()

    def refresh(self):
        shown = (self.app.status(), self.app.tooltip())
        # Windows would drop a notification during a full-screen game, so it waits.
        ready = self._messages and not winapi.notifications_hidden()
        if self.visible and shown == self._shown and not ready:
            return
        self._data.uFlags = 0x1 | 0x2 | 0x4  # message, icon, tooltip
        self._data.hIcon = self._icons[shown[0]]
        self._data.szTip = shown[1][:127]
        # At login the taskbar may not be ready, so the timer keeps trying to add it.
        if not self.visible:
            self.visible = bool(shell32.Shell_NotifyIconW(0, C.byref(self._data)))
        else:
            self.visible = bool(shell32.Shell_NotifyIconW(1, C.byref(self._data)))
        if self.visible:
            self._shown = shown
            if ready:  # one each time, so that none replaces another
                title, text, flags = self._messages.pop(0)
                self._data.uFlags = 0x10
                self._data.szInfoTitle = title if len(title) < 64 else title[:62] + "…"
                self._data.szInfo = text if len(text) < 256 else text[:254] + "…"
                self._data.dwInfoFlags = flags
                shell32.Shell_NotifyIconW(1, C.byref(self._data))

    def _collect(self):
        """Take new alerts. One that has to wait for a full-screen app plays a sound now."""
        waiting = len(self._messages)
        self._take()
        if len(self._messages) > waiting and winapi.notifications_hidden() == "full screen":
            try:
                play_sound()
            except RuntimeError as error:
                log.warning("Could not play the alert sound: %s", error)

    def _take(self):
        while True:
            try:
                title, text = self.app.messages.get_nowait()
            except queue.Empty:
                return
            self._messages.append((title, text, 1))  # 1 = information
    def _handle(self, window, message, wparam, lparam):
        try:
            if message == WM_TRAY:
                event = lparam & 0xFFFF
                if event in (WM_LBUTTONUP, NOTIFICATION_CLICKED):
                    self._do(OPEN)
                elif event == WM_RBUTTONUP:
                    self._do(self._ask())
                return 0
            if message == WM_COMMAND:
                self._do(wparam & 0xFFFF)
                return 0
            if message == WM_TIMER:
                self._collect()
                self.refresh()
                return 0
            if message == self._taskbar_created:  # Explorer restarted
                self.visible = False
                self.refresh()
                return 0
            if message == WM_ENDSESSION:
                if wparam:
                    self.app.stop()  # Windows ends the process after this returns
                return 0
            if message == WM_CLOSE:
                user32.DestroyWindow(window)
                return 0
            if message == WM_DESTROY:
                shell32.Shell_NotifyIconW(2, C.byref(self._data))
                user32.PostQuitMessage(0)
                return 0
        except Exception:
            log.exception("The tray icon could not handle an action")
            return 0
        return user32.DefWindowProcW(window, message, wparam, lparam)

    def menu_items(self):
        """(id, text, ticked) for each line; None is a divider."""
        if self.app.status() == "paused":
            pausing = [(RESUME, "Resume", False)]
        else:
            pausing = [(PAUSE_15, "Pause for 15 minutes", False),
                       (PAUSE, "Pause until resumed", False)]
        return [
            (OPEN, "Open dashboard", False), None, *pausing, None,
            (STARTUP, "Start at login", self.app.starts_at_login()), None, (QUIT, "Quit", False),
        ]

    def _ask(self):
        menu = user32.CreatePopupMenu()
        try:
            for item in self.menu_items():
                if item is None:
                    user32.AppendMenuW(menu, 0x800, 0, None)
                else:
                    number, text, ticked = item
                    user32.AppendMenuW(menu, 0x8 if ticked else 0, number, text)
            user32.SetMenuDefaultItem(menu, OPEN, 0)
            point = W.POINT()
            user32.GetCursorPos(C.byref(point))
            user32.SetForegroundWindow(self.window)  # so a click elsewhere closes the menu
            flags = 0x100 | 0x2 | 0x20  # return the choice, right button, above the cursor
            choice = user32.TrackPopupMenu(menu, flags, point.x, point.y, 0, self.window, None)
            user32.PostMessageW(self.window, 0, 0, 0)
            return choice
        finally:
            user32.DestroyMenu(menu)

    def _do(self, choice):
        if choice == OPEN:
            self.app.open_dashboard()
        elif choice == PAUSE_15:
            self.app.pause(15)
        elif choice == PAUSE:
            self.app.pause(None)
        elif choice == RESUME:
            self.app.resume()
        elif choice == STARTUP:
            self.app.toggle_start_at_login()
        elif choice == QUIT:
            user32.DestroyWindow(self.window)
