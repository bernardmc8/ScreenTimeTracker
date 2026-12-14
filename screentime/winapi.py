"""Reads what Windows knows: front app, windows on screen, last input, lock, sleep, sound, microphone.

Uses ctypes only. Window titles, typed text and audio content are never read; sound
is a loudness number per program.
"""

import ctypes as C
import os
import time
import winreg
from ctypes import wintypes as W

user32 = C.WinDLL("user32", use_last_error=True)
dwmapi = C.WinDLL("dwmapi")
powrprof = C.WinDLL("powrprof")
kernel32 = C.WinDLL("kernel32", use_last_error=True)
wtsapi32 = C.WinDLL("wtsapi32", use_last_error=True)
version = C.WinDLL("version", use_last_error=True)
ole32 = C.OleDLL("ole32")


def _declare(function, restype, *argtypes):
    function.restype, function.argtypes = restype, argtypes
    return function


class LASTINPUTINFO(C.Structure):
    _fields_ = [("cbSize", W.UINT), ("dwTime", W.DWORD)]


class PROCESSENTRY32W(C.Structure):
    _fields_ = [
        ("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ProcessID", W.DWORD),
        ("th32DefaultHeapID", C.c_size_t), ("th32ModuleID", W.DWORD),
        ("cntThreads", W.DWORD), ("th32ParentProcessID", W.DWORD),
        ("pcPriClassBase", W.LONG), ("dwFlags", W.DWORD), ("szExeFile", W.WCHAR * 260),
    ]


ENUMPROC = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
_GetForegroundWindow = _declare(user32.GetForegroundWindow, W.HWND)
_GetWindowPid = _declare(user32.GetWindowThreadProcessId, W.DWORD, W.HWND, C.POINTER(W.DWORD))
_EnumChildWindows = _declare(user32.EnumChildWindows, W.BOOL, W.HWND, ENUMPROC, W.LPARAM)
_EnumWindows = _declare(user32.EnumWindows, W.BOOL, ENUMPROC, W.LPARAM)
_IsWindowVisible = _declare(user32.IsWindowVisible, W.BOOL, W.HWND)
_IsIconic = _declare(user32.IsIconic, W.BOOL, W.HWND)
_GetWindowLong = _declare(user32.GetWindowLongW, W.LONG, W.HWND, C.c_int)
_GetClassName = _declare(user32.GetClassNameW, C.c_int, W.HWND, W.LPWSTR, C.c_int)
MONITORPROC = C.WINFUNCTYPE(W.BOOL, W.HANDLE, W.HDC, C.POINTER(W.RECT), W.LPARAM)
_EnumDisplayMonitors = _declare(
    user32.EnumDisplayMonitors, W.BOOL, W.HDC, C.c_void_p, MONITORPROC, W.LPARAM
)
_SetDpiContext = _declare(user32.SetThreadDpiAwarenessContext, C.c_void_p, C.c_void_p)
_WindowAttribute = _declare(
    dwmapi.DwmGetWindowAttribute, C.c_long, W.HWND, W.DWORD, C.c_void_p, W.DWORD
)
_PowerInformation = _declare(
    powrprof.CallNtPowerInformation, C.c_long, C.c_int, C.c_void_p, W.ULONG, C.c_void_p, W.ULONG
)
_GetLastInputInfo = _declare(user32.GetLastInputInfo, W.BOOL, C.POINTER(LASTINPUTINFO))
_GetTickCount = _declare(kernel32.GetTickCount, W.DWORD)
_GetTickCount64 = _declare(kernel32.GetTickCount64, C.c_ulonglong)
_Unbiased = _declare(kernel32.QueryUnbiasedInterruptTime, W.BOOL, C.POINTER(C.c_ulonglong))
_OpenProcess = _declare(kernel32.OpenProcess, W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
_CloseHandle = _declare(kernel32.CloseHandle, W.BOOL, W.HANDLE)
_ImageName = _declare(
    kernel32.QueryFullProcessImageNameW, W.BOOL, W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)
)
_Snapshot = _declare(kernel32.CreateToolhelp32Snapshot, W.HANDLE, W.DWORD, W.DWORD)
_First = _declare(kernel32.Process32FirstW, W.BOOL, W.HANDLE, C.POINTER(PROCESSENTRY32W))
_Next = _declare(kernel32.Process32NextW, W.BOOL, W.HANDLE, C.POINTER(PROCESSENTRY32W))
_CreateMutex = _declare(kernel32.CreateMutexW, W.HANDLE, C.c_void_p, W.BOOL, W.LPCWSTR)
_WtsQuery = _declare(
    wtsapi32.WTSQuerySessionInformationW,
    W.BOOL, W.HANDLE, W.DWORD, C.c_int, C.POINTER(C.c_void_p), C.POINTER(W.DWORD),
)
_WtsFree = _declare(wtsapi32.WTSFreeMemory, None, C.c_void_p)
_VerSize = _declare(version.GetFileVersionInfoSizeW, W.DWORD, W.LPCWSTR, C.POINTER(W.DWORD))
_VerInfo = _declare(
    version.GetFileVersionInfoW, W.BOOL, W.LPCWSTR, W.DWORD, W.DWORD, C.c_void_p
)
_VerValue = _declare(
    version.VerQueryValueW,
    W.BOOL, C.c_void_p, W.LPCWSTR, C.POINTER(C.c_void_p), C.POINTER(W.UINT),
)

# Time


def uptime():
    """Seconds since boot, including sleep."""
    return _GetTickCount64() / 1000


def awake_time():
    """Seconds since boot, not counting sleep."""
    value = C.c_ulonglong()
    _Unbiased(C.byref(value))
    return value.value / 1e7


def idle_seconds():
    info = LASTINPUTINFO(C.sizeof(LASTINPUTINFO))
    if not _GetLastInputInfo(C.byref(info)):
        return 0.0
    elapsed = (_GetTickCount() - info.dwTime) & 0xFFFFFFFF
    return 0.0 if elapsed > 0x7FFFFFFF else elapsed / 1000


def is_locked():
    """True when this user's session is locked or switched away from."""
    data, size = C.c_void_p(), W.DWORD()
    session_info_ex, current_session = 25, 0xFFFFFFFF
    if not _WtsQuery(None, current_session, session_info_ex, C.byref(data), C.byref(size)):
        return False
    try:
        # WTSINFOEXW: Level, padding, SessionId, SessionState, SessionFlags
        values = C.cast(data, C.POINTER(C.c_long))
        level, state, flags = values[0], values[3], values[4]
        return level == 1 and (state != 0 or flags == 0)
    finally:
        _WtsFree(data)


# Processes


def process_path(pid):
    handle = _OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        size = W.DWORD(32768)
        buffer = C.create_unicode_buffer(size.value)
        return buffer.value if _ImageName(handle, 0, buffer, C.byref(size)) else None
    finally:
        _CloseHandle(handle)


def running_processes():
    """{pid: lower-case exe name}; works for processes that refuse to be opened."""
    snapshot = _Snapshot(2, 0)
    if snapshot == C.c_void_p(-1).value:
        return {}
    result = {}
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = C.sizeof(entry)
        more = _First(snapshot, C.byref(entry))
        while more:
            result[entry.th32ProcessID] = entry.szExeFile.lower()
            more = _Next(snapshot, C.byref(entry))
    finally:
        _CloseHandle(snapshot)
    return result


def process_exe(pid):
    path = process_path(pid)
    if path:
        return os.path.basename(path).lower(), path
    return running_processes().get(pid), None


def front_window():
    return _GetForegroundWindow()


def front_app(window):
    """(exe name, full path) of the program that owns a window; (None, None) if unknown."""
    if not window:
        return None, None
    pid = W.DWORD()
    _GetWindowPid(window, C.byref(pid))
    exe, path = process_exe(pid.value)
    if exe == "applicationframehost.exe":  # the frame around Store apps
        inner = []

        def visit(child, _):
            child_pid = W.DWORD()
            _GetWindowPid(child, C.byref(child_pid))
            if child_pid.value != pid.value:
                inner.append(child_pid.value)
                return False
            return True

        _EnumChildWindows(window, ENUMPROC(visit), 0)
        if inner:
            exe, path = process_exe(inner[0])
    return exe, path


# Windows on screen

_DESKTOP = ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd")
_CLICK_THROUGH, _TOOL, _TASKBAR, _NO_FOCUS = 0x20, 0x80, 0x40000, 0x08000000
VISIBLE_SHARE = 1 / 3


def _minus(rect, hole):
    """The parts of a (left, top, right, bottom) rectangle outside another."""
    left, top, right, bottom = rect
    a, b, c, d = max(left, hole[0]), max(top, hole[1]), min(right, hole[2]), min(bottom, hole[3])
    if a >= c or b >= d:
        return [rect]
    parts = (left, top, right, b), (left, d, right, bottom), (left, b, a, d), (c, b, right, d)
    return [p for p in parts if p[0] < p[2] and p[1] < p[3]]


def uncovered(windows, screens):
    """The windows that are visible for at least a third. Both are from front to back."""
    result, above = [], []
    for window, rect in windows:
        parts = [
            (max(rect[0], s[0]), max(rect[1], s[1]), min(rect[2], s[2]), min(rect[3], s[3]))
            for s in screens
        ]
        parts = [p for p in parts if p[0] < p[2] and p[1] < p[3]]
        for hole in above:
            parts = [piece for part in parts for piece in _minus(part, hole)]
        seen = sum((p[2] - p[0]) * (p[3] - p[1]) for p in parts)
        if seen and seen >= VISIBLE_SHARE * (rect[2] - rect[0]) * (rect[3] - rect[1]):
            result.append(window)
        above.append(rect)
    return result


def visible_windows():
    """Ordinary windows that can be seen on any display, from front to back."""
    windows, screens = [], []

    def screen(_monitor, _dc, rect, _):
        screens.append((rect[0].left, rect[0].top, rect[0].right, rect[0].bottom))
        return True

    def visit(window, _):
        if not _IsWindowVisible(window) or _IsIconic(window):
            return True
        style = _GetWindowLong(window, -20)  # GWL_EXSTYLE
        # Leaves out overlays, desktop widgets and tooltips.
        if style & (_CLICK_THROUGH | _NO_FOCUS) or style & _TOOL and not style & _TASKBAR:
            return True
        cloaked, rect, name = W.DWORD(), W.RECT(), C.create_unicode_buffer(64)
        _WindowAttribute(window, 14, C.byref(cloaked), 4)  # on another desktop, or suspended
        if cloaked.value or _WindowAttribute(window, 9, C.byref(rect), C.sizeof(rect)):
            return True
        _GetClassName(window, name, 64)
        if name.value not in _DESKTOP and min(rect.right - rect.left, rect.bottom - rect.top) >= 100:
            windows.append((window, (rect.left, rect.top, rect.right, rect.bottom)))
        return True

    # Real pixels everywhere, also when the displays have different scaling.
    before = _SetDpiContext(C.c_void_p(-4))
    try:
        _EnumDisplayMonitors(None, None, MONITORPROC(screen), 0)
        _EnumWindows(ENUMPROC(visit), 0)
    finally:
        if before:
            _SetDpiContext(before)
    return uncovered(windows, screens)


def display_kept_on():
    """True if a program, such as a video player, asks Windows to keep the display on."""
    state = W.ULONG()
    if _PowerInformation(16, None, 0, C.byref(state), 4):  # SystemExecutionState
        return False
    return bool(state.value & 2)  # ES_DISPLAY_REQUIRED


def display_name(path):
    """The program's own description, such as "Google Chrome"."""
    if not path:
        return None
    size = _VerSize(path, None)
    if not size:
        return None
    data = C.create_string_buffer(size)
    if not _VerInfo(path, 0, size, data):
        return None
    pointer, length = C.c_void_p(), W.UINT()
    if not _VerValue(data, r"\VarFileInfo\Translation", C.byref(pointer), C.byref(length)):
        return None
    if length.value < 4:
        return None
    language, codepage = C.cast(pointer, C.POINTER(W.WORD))[0:2]
    key = rf"\StringFileInfo\{language:04x}{codepage:04x}\FileDescription"
    if not _VerValue(data, key, C.byref(pointer), C.byref(length)) or not length.value:
        return None
    return C.wstring_at(pointer.value).strip() or None


def claim_single_instance(name):
    """A handle to keep while running, or None if another copy holds it."""
    C.set_last_error(0)
    handle = _CreateMutex(None, False, "Local\\" + name)
    if C.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        _CloseHandle(handle)
        return None
    return handle


# Microphone

_MIC_KEY = (
    r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager"
    r"\ConsentStore\microphone"
)


def microphone_users():
    """Programs using the microphone now, from the record behind Windows' mic icon.

    Desktop programs are lower-case exe names; Store apps are package names.
    """
    booted = time.time() - uptime()
    users = set()
    for subkey, desktop in ((_MIC_KEY, False), (_MIC_KEY + r"\NonPackaged", True)):
        try:
            parent = winreg.OpenKey(winreg.HKEY_CURRENT_USER, subkey)
        except OSError:
            continue
        with parent:
            for index in range(winreg.QueryInfoKey(parent)[0]):
                try:
                    name = winreg.EnumKey(parent, index)
                    with winreg.OpenKey(parent, name) as key:
                        started = winreg.QueryValueEx(key, "LastUsedTimeStart")[0]
                        stopped = winreg.QueryValueEx(key, "LastUsedTimeStop")[0]
                except OSError:
                    continue
                # A crash or power cut can leave an entry open, so ignore older boots.
                if stopped == 0 and started / 1e7 - 11644473600 > booted - 5:
                    users.add(name.split("#")[-1].lower() if desktop else name.lower())
    desktop_users = {u for u in users if u.endswith(".exe")}
    if desktop_users:
        users -= desktop_users - set(running_processes().values())
    return users


# Sound: Windows Core Audio, called through its COM function tables


class GUID(C.Structure):
    _fields_ = [("a", W.DWORD), ("b", W.WORD), ("c", W.WORD), ("d", C.c_ubyte * 8)]

    def __init__(self, text):
        super().__init__()
        ole32.CLSIDFromString(C.c_wchar_p(text), C.byref(self))


_ENUMERATOR_CLASS = GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
_ENUMERATOR = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
_SESSION_MANAGER2 = GUID("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")
_SESSION_CONTROL2 = GUID("{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}")
_METER = GUID("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
_CLSCTX_ALL = 23


class _Com:
    """A COM pointer that is released at the end of a with block."""

    def __init__(self):
        self.pointer = C.c_void_p()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.pointer:
            table = C.cast(self.pointer, C.POINTER(C.POINTER(C.c_void_p))).contents
            C.WINFUNCTYPE(C.c_ulong, C.c_void_p)(table[2])(self.pointer)
            self.pointer = C.c_void_p()

    def call(self, index, *args):
        """Call a method by its position; arguments are (type, value) pairs."""
        table = C.cast(self.pointer, C.POINTER(C.POINTER(C.c_void_p))).contents
        prototype = C.WINFUNCTYPE(C.HRESULT, C.c_void_p, *(kind for kind, _ in args))
        prototype(table[index])(self.pointer, *(value for _, value in args))

    def out(self, index, *args):
        """Call a method whose last argument returns another COM pointer."""
        result = _Com()
        self.call(index, *args, (C.c_void_p, C.byref(result.pointer)))
        return result

    def number(self, index, kind):
        value = kind()
        self.call(index, (C.c_void_p, C.byref(value)))
        return value.value

    def query(self, iid):
        return self.out(0, (C.c_void_p, C.byref(iid)))


def init_com():
    """Call once on each thread that uses playing_apps."""
    ole32.CoInitializeEx(None, 0)


def playing_apps(threshold=1e-4):
    """{exe name: loudness 0..1} for programs playing sound on any output device."""
    loudness = {}
    with _Com() as devices_api:
        ole32.CoCreateInstance(
            C.byref(_ENUMERATOR_CLASS), None, _CLSCTX_ALL,
            C.byref(_ENUMERATOR), C.byref(devices_api.pointer),
        )
        with devices_api.out(3, (C.c_int, 0), (W.DWORD, 1)) as devices:  # active outputs
            for index in range(devices.number(3, W.UINT)):
                try:
                    with devices.out(4, (W.UINT, index)) as device:
                        _read_device(device, loudness, threshold)
                except OSError:
                    continue  # the device was unplugged, or its driver has no sessions
    result = {}
    for pid, peak in loudness.items():
        exe, _ = process_exe(pid)
        if exe:
            result[exe] = max(peak, result.get(exe, 0))
    return result


def _read_device(device, loudness, threshold):
    with device.out(
        3, (C.c_void_p, C.byref(_SESSION_MANAGER2)), (W.DWORD, _CLSCTX_ALL), (C.c_void_p, None)
    ) as manager, manager.out(5) as sessions:
        for index in range(sessions.number(3, C.c_int)):
            try:
                with sessions.out(4, (C.c_int, index)) as session:
                    if session.number(3, C.c_int) != 1:  # not playing
                        continue
                    with session.query(_METER) as meter:
                        peak = meter.number(3, C.c_float)
                    if peak < threshold:
                        continue
                    with session.query(_SESSION_CONTROL2) as control:
                        pid = control.number(14, W.DWORD)
                    if pid:
                        loudness[pid] = max(peak, loudness.get(pid, 0))
            except OSError:
                continue  # the program closed its sound while we looked


def notifications_hidden():
    """Why Windows would not show a notification now: "full screen", "away" or None."""
    state = C.c_int()
    if C.windll.shell32.SHQueryUserNotificationState(C.byref(state)):
        return None
    # 1: locked or screen saver. 2 to 4: full-screen app, full-screen game, presentation.
    return {1: "away", 2: "full screen", 3: "full screen", 4: "full screen"}.get(state.value)
